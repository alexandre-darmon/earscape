/**
 * Report fixture: two dry-run sessions of the reference story (PRD 18.2, M4 acceptance), one per
 * A/B order, with every event type, every survey question and one signup. Helpers add an EVAL
 * session, an unfinished session and Test 2 talk turns.
 */

import type { AbOrder, Variant } from "@/lib/server/contract";
import type { ReportEvent, ReportRows, ReportSession, ReportSurvey } from "@/lib/report/types";

const START = Date.UTC(2026, 11, 20, 18, 0, 0);

export const SESSION_A = "11111111-1111-4111-8111-111111111111";
export const SESSION_B = "22222222-2222-4222-8222-222222222222";
export const SESSION_EVAL = "33333333-3333-4333-8333-333333333333";
export const SESSION_STOPPED = "44444444-4444-4444-8444-444444444444";

function session(id: string, tester: string, ab_order: AbOrder, platform: string, headphone: string | null, minutes: number): ReportSession {
  const created_at = new Date(START + minutes * 60_000);
  return { id, tester, created_at, ab_order, platform, headphone_check: headphone, consent_at: created_at, consent_transcripts: false };
}

/** Builds the events of one session with increasing times. */
class Timeline {
  readonly events: ReportEvent[] = [];
  private t: number;

  constructor(
    private readonly sessionId: string,
    minutes: number,
  ) {
    this.t = START + minutes * 60_000;
  }

  add(type: string, variant: Variant | null = null, node: string | null = null, data: Record<string, unknown> = {}): this {
    this.t += 5000;
    this.events.push({ session_id: this.sessionId, t_client: new Date(this.t), t_server: new Date(this.t + 80), type, variant, node, data });
    return this;
  }

  /** One listen of the reference story: intro, the path choice, the Bastien talk scene, an ending. */
  version(
    variant: Variant,
    index: 1 | 2,
    choice: { option: number; to: string; decision_ms: number; reprompt?: boolean },
    talk: { intents: [string, boolean][]; outcome: "success" | "partial" | "failure"; ending: string },
  ): this {
    this.add("version_start", variant, null, { index });
    this.add("segment_start", variant, "intro").add("segment_end", variant, "intro");
    this.add("choice_shown", variant, "path");
    if (choice.reprompt) this.add("reprompt_played", variant, "path");
    this.add("choice_made", variant, "path", { option: choice.option, decision_ms: choice.decision_ms, to: choice.to });
    this.add("segment_start", variant, choice.to).add("segment_end", variant, choice.to);
    this.add("segment_start", variant, "lock").add("segment_end", variant, "lock");
    this.add("talk_start", variant, "bastien");
    for (const [intent, elseApplied] of talk.intents) {
      this.add("talk_turn", variant, "bastien", { mode: "tap", intent, confidence: null, latency_ms: null, else_applied: elseApplied });
    }
    this.add("talk_outcome", variant, "bastien", { outcome: talk.outcome });
    this.add("segment_start", variant, talk.ending).add("segment_end", variant, talk.ending);
    return this.add("version_end", variant, null, { ending: talk.ending });
  }
}

function answers(sessionId: string, list: [Variant | null, string, string][]): ReportSurvey[] {
  return list.map(([variant, question, answer]) => ({ session_id: sessionId, variant, question, answer }));
}

/** T01 heard plain then rich and clearly prefers rich; T02 heard rich then plain and prefers rich weakly. */
export function dryRunRows(): ReportRows {
  const a = new Timeline(SESSION_A, 0)
    .add("session_start")
    .add("headphone_check", null, null, { result: "pass" })
    .add("consent", null, null, { transcripts: false })
    .version("plain", 1, { option: 0, to: "bridge", decision_ms: 4200, reprompt: true }, { intents: [["open_question", false], ["fit_proposal", false]], outcome: "success", ending: "end-success" })
    .add("pause")
    .add("resume")
    .version("rich", 2, { option: 1, to: "willows", decision_ms: 2500 }, { intents: [["fit_proposal", true], ["order", false], ["threat", false]], outcome: "partial", ending: "end-partial" });

  const b = new Timeline(SESSION_B, 30)
    .add("session_start")
    .add("headphone_check", null, null, { result: "fail" })
    .add("headphone_check", null, null, { result: "retry_pass" })
    .add("consent", null, null, { transcripts: false })
    .version("rich", 1, { option: 0, to: "bridge", decision_ms: 9800 }, { intents: [["order", false], ["order", false], ["threat", false]], outcome: "failure", ending: "end-failure" })
    .add("error", null, null, { code: "decode_failed", message: "EncodingError" })
    .version("plain", 2, { option: 0, to: "bridge", decision_ms: 3100 }, { intents: [["open_question", false], ["fit_proposal", false]], outcome: "success", ending: "end-success" });

  return {
    sessions: [session(SESSION_A, "T01", "plain-rich", "ios", "pass", 0), session(SESSION_B, "T02", "rich-plain", "android", "retry_pass", 30)],
    events: [...a.events, ...b.events],
    surveys: [
      ...answers(SESSION_A, [
        ["plain", "q1", "3"],
        ["plain", "q2", "4"],
        ["rich", "q1", "5"],
        ["rich", "q2", "5"],
        [null, "q3", "version_2"],
        [null, "q4", "4"],
        [null, "q5", "La pluie sur le toit m'a mis dedans.\nEt Bastien à droite, c'était fort."],
        [null, "q6", '{"place":"transports","device":"ecouteurs"}'],
      ]),
      ...answers(SESSION_B, [
        ["rich", "q1", "4"],
        ["rich", "q2", "3"],
        ["plain", "q1", "4"],
        ["plain", "q2", "2"],
        [null, "q3", "version_1"],
        [null, "q4", "2"],
        [null, "q5", "Pas une grosse différence | un peu plus vivant."],
        [null, "q6", '{"place":"chez_moi","device":"casque"}'],
      ]),
    ],
    signups: [{ session_id: SESSION_A, created_at: new Date(START + 20 * 60_000) }],
  };
}

/** An EVAL session that would change every number if it were counted. */
export function withEvalSession(rows: ReportRows): ReportRows {
  const timeline = new Timeline(SESSION_EVAL, 60)
    .add("session_start")
    .version("plain", 1, { option: 1, to: "willows", decision_ms: 100 }, { intents: [["threat", false]], outcome: "failure", ending: "end-failure" });
  return {
    sessions: [...rows.sessions, session(SESSION_EVAL, "EVAL01", "plain-rich", "desktop", "fail", 60)],
    events: [...rows.events, ...timeline.events],
    surveys: [...rows.surveys, ...answers(SESSION_EVAL, [[null, "q3", "version_1"], [null, "q4", "5"], [null, "q5", "EVAL TEXT"]])],
    signups: [...rows.signups, { session_id: SESSION_EVAL, created_at: new Date(START) }],
  };
}

/** T03 failed the headphone check and stopped at the first choice. */
export function withStoppedSession(rows: ReportRows): ReportRows {
  const timeline = new Timeline(SESSION_STOPPED, 90)
    .add("session_start")
    .add("headphone_check", null, null, { result: "fail" })
    .add("consent", null, null, { transcripts: false })
    .add("version_start", "rich", null, { index: 1 })
    .add("segment_start", "rich", "intro")
    .add("segment_end", "rich", "intro")
    .add("choice_shown", "rich", "path")
    .add("pause");
  return {
    ...rows,
    sessions: [...rows.sessions, session(SESSION_STOPPED, "T03", "rich-plain", "ios", "fail", 90)],
    events: [...rows.events, ...timeline.events],
  };
}

/** Test 2: voice and text turns with latencies, a fallback, and the fairness question. */
export function withTest2Talk(rows: ReportRows): ReportRows {
  const extra = new Timeline(SESSION_A, 25);
  for (const [mode, latency] of [["voice", 1800], ["voice", 2200], ["text", 3900], ["voice", 2600]] as const) {
    extra.add("talk_turn", "rich", "bastien", { mode, intent: "open_question", confidence: 0.9, latency_ms: latency, else_applied: false });
  }
  extra.add("talk_fallback", "rich", "bastien", { reason: "timeout" });
  return {
    ...rows,
    events: [...rows.events, ...extra.events],
    surveys: [...rows.surveys, ...answers(SESSION_A, [[null, "q8", "5"]]), ...answers(SESSION_B, [[null, "q8", "4"]])],
  };
}
