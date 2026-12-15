/**
 * M4 acceptance (PRD 18.2): "the report is generated from 2 dry-run sessions". The two sessions of
 * the report fixture go through the real routes (session, events, survey, signup) on both stores,
 * and the report built from what was stored must equal the report of the fixture.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import type { AbOrder } from "@/lib/server/contract";
import { setStoreForTests } from "@/lib/server/db";
import { buildReport } from "@/lib/report/build";
import type { ReportRows } from "@/lib/report/types";
import { POST as postEvents } from "@/app/api/events/route";
import { POST as postSession } from "@/app/api/session/route";
import { POST as postSignup } from "@/app/api/signup/route";
import { POST as postSurvey } from "@/app/api/survey/route";
import { dryRunRows } from "./fixtures/report-rows";
import { request, useStore } from "./helpers/api";
import { storeBackends } from "./helpers/neon-pglite";

afterEach(() => {
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

const TOKEN_OF: Record<string, string> = { T01: "k7f3", T02: "p2m9" };

/** The survey answer as the player sends it (numbers for ratings, an object for Q6). */
function answerInput(question: string, answer: string): unknown {
  if (["q1", "q2", "q4", "q8"].includes(question)) return Number(answer);
  if (question === "q6") return JSON.parse(answer) as unknown;
  return answer;
}

async function post(handler: (request: Request) => Promise<Response>, body: unknown, headers: Record<string, string>) {
  const response = await handler(request(body, headers));
  if (response.status >= 300) throw new Error(`${response.status} ${await response.text()}`);
  return response;
}

/** Play the fixture's sessions through the API, in the fixture's order. */
async function replay(rows: ReportRows): Promise<void> {
  for (const session of rows.sessions) {
    const token = TOKEN_OF[session.tester] ?? "";
    const created = await post(postSession, { platform: session.platform, ab_order: session.ab_order }, { "x-earscape-token": token });
    const { session_id, ab_order } = (await created.json()) as { session_id: string; ab_order: AbOrder };
    expect(ab_order).toBe(session.ab_order);
    const headers = { "x-earscape-token": token, "x-earscape-session": session_id };

    const events = rows.events
      .filter((event) => event.session_id === session.id)
      .map((event) => ({ t_client: event.t_client?.getTime(), type: event.type, variant: event.variant, node: event.node, data: event.data }));
    // Two batches, as the player flushes during the session.
    const half = Math.ceil(events.length / 2);
    await post(postEvents, { events: events.slice(0, half) }, headers);
    await post(postEvents, { events: events.slice(half) }, headers);

    const answers = rows.surveys.filter((row) => row.session_id === session.id);
    const perVersion = answers.filter((row) => row.variant !== null);
    const final = answers.filter((row) => row.variant === null);
    for (const group of [perVersion, final]) {
      const body = { answers: group.map((row) => ({ variant: row.variant, question: row.question, answer: answerInput(row.question, row.answer) })) };
      await post(postSurvey, body, headers);
    }
    if (rows.signups.some((row) => row.session_id === session.id)) {
      await post(postSignup, { email: `${session.tester.toLowerCase()}@example.org` }, headers);
    }
  }
}

/** Dates and times of creation differ between the fixture and a replay: compare everything else. */
const withoutDates = (markdown: string) => markdown.replace(/\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC/g, "<date>");

describe.each(storeBackends())("report from 2 dry-run sessions through the API, $name", (backend) => {
  it("equals the report of the fixture and never shows an email", async () => {
    const store = useStore(await backend.make());
    const fixture = dryRunRows();
    await replay(fixture);

    const stored = await store.readReportRows();
    expect(stored.sessions.map((row) => [row.tester, row.ab_order, row.platform, row.headphone_check, row.consent_at !== null])).toEqual([
      ["T01", "plain-rich", "ios", "pass", true],
      ["T02", "rich-plain", "android", "retry_pass", true],
    ]);
    const options = { test: 1 as const };
    const markdown = buildReport(stored, options);
    expect(withoutDates(markdown)).toBe(withoutDates(buildReport(fixture, options)));
    expect(markdown).toContain("| H1 A rich mix is clearly preferred |");
    expect(markdown).not.toContain("@");
    expect(JSON.stringify(stored)).not.toContain("example.org");
  });
});
