/** POST /api/events (PRD 14.8): batches, validation, session checks and session updates. */

import { afterEach, describe, expect, it, vi } from "vitest";
import { setStoreForTests } from "@/lib/server/db";
import { POST } from "@/app/api/events/route";
import { errorOf, request, startSession, useMemoryStore } from "./helpers/api";

afterEach(() => {
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

const NOW = Date.UTC(2026, 11, 20, 18, 0, 0);

function event(type: string, extra: Record<string, unknown> = {}) {
  return { t_client: NOW, type, variant: null, node: null, data: {}, ...extra };
}

describe("POST /api/events", () => {
  it("stores a batch in order and answers 204", async () => {
    const store = useMemoryStore();
    const { id, headers } = await startSession();
    const response = await POST(
      request(
        {
          events: [
            event("session_start"),
            event("version_start", { variant: "plain", data: { index: 1 } }),
            event("segment_start", { variant: "plain", node: "intro" }),
            event("choice_made", { variant: "plain", node: "path", data: { option: 1, decision_ms: 4200, to: "willows" } }),
            event("talk_turn", {
              variant: "plain",
              node: "bastien",
              data: { mode: "tap", intent: "open_question", confidence: null, latency_ms: null, else_applied: false },
            }),
            event("talk_outcome", { variant: "plain", node: "bastien", data: { outcome: "success" } }),
            event("version_end", { variant: "plain", data: { ending: "end-success" } }),
            event("error", { data: { code: "decode_failed", message: "EncodingError" } }),
          ],
        },
        headers,
      ),
    );
    expect(response.status).toBe(204);
    expect(await response.text()).toBe("");
    const rows = await store.readReportRows();
    expect(rows.events.map((row) => row.type)).toEqual([
      "session_start",
      "version_start",
      "segment_start",
      "choice_made",
      "talk_turn",
      "talk_outcome",
      "version_end",
      "error",
    ]);
    expect(rows.events.every((row) => row.session_id === id)).toBe(true);
    expect(rows.events[3]?.data).toEqual({ option: 1, decision_ms: 4200, to: "willows" });
  });

  it("updates the session from headphone_check and consent events", async () => {
    const store = useMemoryStore();
    const { id, headers } = await startSession();
    await POST(request({ events: [event("headphone_check", { data: { result: "fail" } })] }, headers));
    await POST(
      request(
        { events: [event("headphone_check", { data: { result: "retry_pass" } }), event("consent", { data: { transcripts: true } })] },
        headers,
      ),
    );
    const session = await store.getSession(id);
    expect(session?.headphone_check).toBe("retry_pass");
    expect(session?.consent_transcripts).toBe(true);
    expect(session?.consent_at).toBeInstanceOf(Date);
  });

  it("checks the token first, then the session and its owner", async () => {
    useMemoryStore();
    const { id } = await startSession("k7f3");
    const body = { events: [event("pause")] };
    expect((await errorOf(await POST(request(body, { "x-earscape-session": id })))).status).toBe(401);
    const cases: Record<string, string>[] = [
      { "x-earscape-token": "k7f3" },
      { "x-earscape-token": "k7f3", "x-earscape-session": "not-a-uuid" },
      { "x-earscape-token": "k7f3", "x-earscape-session": "00000000-0000-4000-8000-000000000000" },
      { "x-earscape-token": "p2m9", "x-earscape-session": id },
    ];
    for (const headers of cases) {
      expect(await errorOf(await POST(request(body, headers)))).toMatchObject({ status: 403, error: "invalid_session" });
    }
    expect((await POST(request(body, { "x-earscape-token": "k7f3", "x-earscape-session": id.toUpperCase() }))).status).toBe(204);
  });

  it.each([
    ["no events key", { batch: [] }],
    ["an empty batch", { events: [] }],
    ["more than 100 events", { events: Array.from({ length: 101 }, () => event("pause")) }],
    ["an unknown type", { events: [event("dance")] }],
    ["the server-only talk_call", { events: [event("talk_call")] }],
    ["a time in seconds", { events: [event("pause", { t_client: NOW / 1000 })] }],
    ["a time as text", { events: [event("pause", { t_client: "2026-12-20" })] }],
    ["an unknown variant", { events: [event("pause", { variant: "loud" })] }],
    ["a segment without node", { events: [event("segment_start", { variant: "rich" })] }],
    ["a segment without variant", { events: [event("segment_start", { node: "intro" })] }],
    ["data that is not an object", { events: [event("pause", { data: [1, 2] })] }],
    ["data that is too long", { events: [event("pause", { data: { text: "x".repeat(2100) } })] }],
    ["a bad headphone result", { events: [event("headphone_check", { data: { result: "left" } })] }],
    ["consent without the opt-in flag", { events: [event("consent", { data: {} })] }],
    ["a choice without decision time", { events: [event("choice_made", { variant: "rich", node: "path", data: { option: 0 } })] }],
    ["a talk turn with an unknown mode", { events: [event("talk_turn", { variant: "rich", node: "bastien", data: { mode: "mime", intent: "x", else_applied: false } })] }],
    ["a talk outcome that is not one of the three", { events: [event("talk_outcome", { variant: "rich", node: "bastien", data: { outcome: "draw" } })] }],
    ["a version end without its ending", { events: [event("version_end", { variant: "rich" })] }],
    ["an error without code", { events: [event("error", { data: { message: "x" } })] }],
  ])("rejects the whole batch with 400 for %s", async (_label, body) => {
    const store = useMemoryStore();
    const { headers } = await startSession();
    const response = await POST(request(body, headers));
    expect(await errorOf(response)).toMatchObject({ status: 400, error: "invalid_body" });
    expect((await store.readReportRows()).events).toHaveLength(0);
  });

  it("accepts 100 events, and refuses a body over 64 KB with 413", async () => {
    useMemoryStore();
    const { headers } = await startSession();
    const full = { events: Array.from({ length: 100 }, () => event("pause", { data: { x: "y".repeat(100) } })) };
    expect((await POST(request(full, headers))).status).toBe(204);
    const huge = { events: Array.from({ length: 100 }, () => event("pause", { data: { x: "y".repeat(1000) } })) };
    expect(await errorOf(await POST(request(huge, headers)))).toMatchObject({ status: 413, error: "body_too_large" });
  });
});
