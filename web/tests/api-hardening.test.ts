/**
 * Adversarial checks of the API (PRD 14.7, 14.8, 17.4, 17.5), run on both stores: values that the
 * database would refuse must be refused with a 400 first, ids must look like the ids of the story,
 * a body can never reach another session, and no body is ever logged.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { setStoreForTests } from "@/lib/server/db";
import { POST as postEvents } from "@/app/api/events/route";
import { POST as postSession } from "@/app/api/session/route";
import { POST as postSignup } from "@/app/api/signup/route";
import { POST as postSurvey } from "@/app/api/survey/route";
import { errorOf, request, startSession, useStore } from "./helpers/api";
import { storeBackends } from "./helpers/neon-pglite";

afterEach(() => {
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

const NOW = Date.UTC(2026, 11, 20, 18, 0, 0);

function event(type: string, extra: Record<string, unknown> = {}) {
  return { t_client: NOW, type, variant: null, node: null, data: {}, ...extra };
}

const turn = (data: Record<string, unknown>) =>
  event("talk_turn", { variant: "rich", node: "bastien", data: { mode: "tap", intent: "open_question", else_applied: false, ...data } });

describe.each(storeBackends())("$name", (backend) => {
  it.each([
    ["U+0000 in a node id", { events: [event("segment_start", { variant: "rich", node: "intro\u0000" })] }],
    ["U+0000 in a data value", { events: [event("pause", { data: { note: "a\u0000b" } })] }],
    ["U+0000 in a data key", { events: [event("pause", { data: { "a\u0000": 1 } })] }],
    ["a lone surrogate in a data value", { events: [event("pause", { data: { note: "a\ud800b" } })] }],
  ])("refuses %s in events with 400 and stores nothing", async (_label, body) => {
    const store = useStore(await backend.make());
    const { headers } = await startSession();
    expect(await errorOf(await postEvents(request(body, headers)))).toMatchObject({ status: 400, error: "invalid_body" });
    expect((await store.readReportRows()).events).toHaveLength(0);
  });

  it("refuses a body nested deeper than 20 levels with 400, not a stack overflow", async () => {
    const store = useStore(await backend.make());
    const { headers } = await startSession();
    const deep = (levels: number) => `${"[".repeat(levels)}${"]".repeat(levels)}`;
    const body = (levels: number) => `{"events":[{"t_client":${NOW},"type":"pause","data":{"a":${deep(levels)}}}]}`;
    const response = await postEvents(request(body(30000), headers));
    expect(await errorOf(response)).toMatchObject({ status: 400, error: "invalid_body", message: "body is nested deeper than 20 levels" });
    expect((await postEvents(request(body(16), headers))).status).toBe(204);
    expect((await store.readReportRows()).events).toHaveLength(1);
  });

  it("refuses U+0000 or a lone surrogate in a survey answer or an email with 400", async () => {
    const store = useStore(await backend.make());
    const { headers } = await startSession();
    for (const text of ["La pluie\u0000", "La pluie \udc00"]) {
      const response = await postSurvey(request({ answers: [{ variant: null, question: "q5", answer: text }] }, headers));
      expect(await errorOf(response)).toMatchObject({ status: 400, error: "invalid_body" });
      const signup = await postSignup(request({ email: `a${text.slice(-1)}@b.fr` }, headers));
      expect(await errorOf(signup)).toMatchObject({ status: 400, error: "invalid_body" });
    }
    const rows = await store.readReportRows();
    expect([rows.surveys.length, rows.signups.length]).toEqual([0, 0]);
  });

  it.each([
    ["a node id with capitals", { events: [event("segment_start", { variant: "rich", node: "Intro" })] }],
    ["a node id with a space", { events: [event("segment_start", { variant: "rich", node: "intro scene" })] }],
    ["a node id with Markdown", { events: [event("choice_shown", { variant: "rich", node: "path\n## x" })] }],
    ["an ending that is not a node id", { events: [event("version_end", { variant: "rich", data: { ending: "fin | bravo" } })] }],
    ["a choice target that is not a node id", { events: [event("choice_made", { variant: "rich", node: "path", data: { option: 0, decision_ms: 10, to: "Bridge!" } })] }],
    ["an intent that is not an intent id", { events: [turn({ intent: "Open question" })] }],
    ["a confidence above 1", { events: [turn({ mode: "voice", confidence: 1.5 })] }],
    ["an error code with spaces", { events: [event("error", { data: { code: "decode failed" } })] }],
    ["an error code of 100 characters", { events: [event("error", { data: { code: "x".repeat(100) } })] }],
  ])("refuses %s with 400", async (_label, body) => {
    const store = useStore(await backend.make());
    const { headers } = await startSession();
    expect(await errorOf(await postEvents(request(body, headers)))).toMatchObject({ status: 400, error: "invalid_body" });
    expect((await store.readReportRows()).events).toHaveLength(0);
  });

  it("accepts the ids of the reference story", async () => {
    const store = useStore(await backend.make());
    const { headers } = await startSession();
    const body = {
      events: [
        event("segment_start", { variant: "rich", node: "end-success" }),
        event("choice_made", { variant: "rich", node: "path", data: { option: 1, decision_ms: 2500, to: "willows" } }),
        turn({ mode: "voice", intent: "fit_proposal", confidence: 1, latency_ms: 1800 }),
        turn({ intent: "not_understood", confidence: 0 }),
        event("version_end", { variant: "rich", data: { ending: "end-success" } }),
        event("error", { data: { code: "NotAllowedError", message: "play() failed: user didn't interact" } }),
      ],
    };
    expect((await postEvents(request(body, headers))).status).toBe(204);
    expect((await store.readReportRows()).events).toHaveLength(6);
  });

  it("stores an event under the session of the header, whatever the body says", async () => {
    const store = useStore(await backend.make());
    const first = await startSession("k7f3");
    const other = await startSession("p2m9");
    const body = { events: [{ ...event("pause"), session_id: other.id }], session_id: other.id };
    expect((await postEvents(request(body, first.headers))).status).toBe(204);
    const rows = await store.readReportRows();
    expect(rows.events.map((row) => row.session_id)).toEqual([first.id]);
  });

  it("never logs a body, valid or not", async () => {
    useStore(await backend.make());
    const logs = [vi.spyOn(console, "log"), vi.spyOn(console, "error"), vi.spyOn(console, "warn"), vi.spyOn(console, "info")];
    const { headers } = await startSession();
    const secret = "SECRET-BODY-TEXT";
    await postEvents(request({ events: [event("pause", { data: { note: secret } })] }, headers));
    await postEvents(request({ events: [event("dance", { data: { note: secret } })] }, headers));
    await postSurvey(request({ answers: [{ variant: null, question: "q5", answer: secret }] }, headers));
    await postSurvey(request({ answers: [{ variant: null, question: "q9", answer: secret }] }, headers));
    await postSignup(request({ email: `${secret}@example.org` }, headers));
    await postSignup(request({ email: `${secret} @example.org` }, headers));
    await postSession(request({ platform: secret }, { "x-earscape-token": "k7f3" }));
    expect(JSON.stringify(logs.map((spy) => spy.mock.calls))).not.toContain(secret);
  });
});
