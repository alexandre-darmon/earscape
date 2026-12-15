/**
 * Test report (PRD 14.9): turn database rows into one Markdown page.
 *
 * Pure: rows and options in, Markdown out. `scripts/report.ts` reads the rows from Postgres and
 * writes the page to docs/tests/test-<n>-results.md.
 *
 * Definitions used in the page:
 * - A session is complete when it answered Q3, the comparison question (PRD 6: "reach the
 *   comparison survey").
 * - Version 1 and Version 2 map to plain and rich with the session's A/B order.
 * - A clear preference is Q3 on the rich version with Q4 at 3 or more (PRD 14.5).
 * - Sessions of testers whose label starts with EVAL are dry runs and are left out.
 * - Hypotheses H1 and H2 are judged on complete sessions, as a share of the "of 10" of PRD 2.2.
 *   Under 10 complete sessions the page says the sample is too small and still computes.
 * - Emails are never read: only the number of sessions with a signup. An address that a tester
 *   typed in a free-text answer is replaced by "[email removed]".
 */

import { isEvalTester, variantsOf, type Variant } from "../server/contract";
import { countBy, formatMs, formatNumber, formatPercent, mean, percentile, table } from "./stats";
import type { ReportEvent, ReportRows, ReportSession } from "./types";

export interface ProductionInputs {
  /** Where render-report.json was looked for, as shown in the page. */
  renderReportPath?: string;
  /** Parsed render-report.json, or null when the file was not found. */
  renderReport?: unknown;
  /** Where the owner log was looked for. */
  ownerLogPath?: string;
  /** Text of the owner log, or null when the file was not found. */
  ownerLog?: string | null;
}

export interface ReportOptions {
  test: 1 | 2;
  /** Only sessions created at or after this time were read. */
  since?: Date | null;
  /** Shown in the header. Leave out for a page that does not change between runs (tests). */
  generatedAt?: Date;
  production?: ProductionInputs;
}

/** PRD 2.2 thresholds. */
const SAMPLE_SIZE = 10;
const H1_PASS = 7 / 10;
const H1_KILL = 6 / 10;
const H2_PASS = 5 / 10;
const H3_PASS = 0.4;
const H3_KILL = 0.2;
const H4_FAIRNESS = 4;
/** "One day of owner time" is read as 8 working hours; 2 days (16 h) is the kill criterion of PRD 6. */
const H5_HOURS = 8;
const H5_KILL_HOURS = 16;
const COMPLETION_TARGET = 8 / 10;

type Verdict = "PASS" | "FAIL" | "NO DATA" | "NOT IN TEST 1" | "OWNER INPUT NEEDED" | "PASS (Q8 only)" | "FAIL (Q8 only)";

/** "1 session", "2 sessions". */
function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

interface SessionView {
  session: ReportSession;
  events: ReportEvent[];
  /** Answers by `${variant ?? "final"}:${question}`. */
  answers: Map<string, string>;
  /** [Version 1, Version 2]. */
  versions: [Variant, Variant];
  complete: boolean;
  finishedVersions: number;
  /** Q3 mapped to a variant, "none", or null when not answered. */
  preferred: Variant | "none" | null;
  /** Q4, 1 to 5. */
  strength: number | null;
  signedUp: boolean;
}

interface Context {
  views: SessionView[];
  complete: SessionView[];
  options: ReportOptions;
}

/** 1 or 2: the version in which a variant was heard. */
function versionOf(view: SessionView, variant: Variant | null): 1 | 2 | null {
  if (variant === null) return null;
  return view.versions[0] === variant ? 1 : 2;
}

function scale(value: string | undefined): number | null {
  if (value === undefined) return null;
  const number = Number(value);
  return Number.isInteger(number) && number >= 1 && number <= 5 ? number : null;
}

function buildViews(rows: ReportRows): { views: SessionView[]; evalCount: number } {
  const kept = rows.sessions.filter((session) => !isEvalTester(session.tester));
  const signed = new Set(rows.signups.map((row) => row.session_id));
  const views = kept.map((session): SessionView => {
    const events = rows.events.filter((event) => event.session_id === session.id);
    const answers = new Map<string, string>();
    for (const row of rows.surveys) {
      if (row.session_id === session.id) answers.set(`${row.variant ?? "final"}:${row.question}`, row.answer);
    }
    const versions = variantsOf(session.ab_order);
    const q3 = answers.get("final:q3");
    const preferred = q3 === "version_1" ? versions[0] : q3 === "version_2" ? versions[1] : q3 === "none" ? "none" : null;
    const finished = new Set(events.filter((event) => event.type === "version_end" && event.variant !== null).map((event) => event.variant));
    return {
      session,
      events,
      answers,
      versions,
      complete: q3 !== undefined,
      finishedVersions: finished.size,
      preferred,
      strength: scale(answers.get("final:q4")),
      signedUp: signed.has(session.id),
    };
  });
  return { views, evalCount: rows.sessions.length - kept.length };
}

const isClearRich = (view: SessionView): boolean => view.preferred === "rich" && view.strength !== null && view.strength >= 3;

function dateText(date: Date): string {
  return date.toISOString().slice(0, 16).replace("T", " ") + " UTC";
}

// ---------------------------------------------------------------------------------------------
// Sections
// ---------------------------------------------------------------------------------------------

function header(context: Context, evalCount: number): string[] {
  const { options, views, complete } = context;
  const lines = [`# Test ${options.test} results`, ""];
  const generated = options.generatedAt === undefined ? "" : ` on ${dateText(options.generatedAt)}`;
  lines.push(`Generated${generated} by \`npm run report -- --test ${options.test}\` from the test database (PRD 14.9).`);
  lines.push(
    options.since ? `Sessions created since ${dateText(options.since)}.` : "All sessions in the database.",
    `${plural(views.length, "session")} counted; ${plural(evalCount, "EVAL session")} left out. Testers appear by label only; emails are counted, never shown.`,
    "Before committing this page, read the free-text answers and remove anything personal.",
    "",
  );
  if (complete.length < SAMPLE_SIZE) {
    lines.push(
      `> Sample too small: ${plural(complete.length, "complete session")}, the hypotheses are judged on ${SAMPLE_SIZE}. ` +
        "Everything below is still computed, as a direction at most.",
      "",
    );
  }
  return lines;
}

/** Owner hours from lines such as "2026-12-20: 2.5 h, rewrote the scene". */
export function ownerHours(log: string): number | null {
  let total = 0;
  let found = false;
  for (const line of log.split(/\r?\n/)) {
    const match = /^\s*[-*]?\s*\d{4}-\d{2}-\d{2}\b\D*?(\d+(?:[.,]\d+)?)\s*h\b/i.exec(line);
    if (match?.[1] !== undefined) {
      total += Number(match[1].replace(",", "."));
      found = true;
    }
  }
  return found ? total : null;
}

/** Total and per-stage seconds from render-report.json, read defensively (the file belongs to the engine). */
export function renderTimings(report: unknown): { total: number | null; stages: [string, number][] } {
  const seconds = (value: unknown): number | null => {
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "object" && value !== null) {
      const record = value as Record<string, unknown>;
      for (const key of ["seconds", "duration_s", "total_seconds"]) {
        if (typeof record[key] === "number") return record[key] as number;
      }
    }
    return null;
  };
  if (typeof report !== "object" || report === null) return { total: null, stages: [] };
  const record = report as Record<string, unknown>;
  const stages: [string, number][] = [];
  const raw = record.stages ?? record.timings;
  if (Array.isArray(raw)) {
    for (const item of raw) {
      const name = typeof item === "object" && item !== null ? (item as Record<string, unknown>).name ?? (item as Record<string, unknown>).stage : null;
      const value = seconds(item);
      if (typeof name === "string" && value !== null) stages.push([name, value]);
    }
  } else if (typeof raw === "object" && raw !== null) {
    for (const [name, item] of Object.entries(raw)) {
      const value = seconds(item);
      if (value !== null) stages.push([name, value]);
    }
  }
  let total: number | null = null;
  for (const key of ["total_seconds", "seconds", "duration_s"]) {
    if (typeof record[key] === "number") total = record[key] as number;
  }
  if (total === null && stages.length > 0) total = stages.reduce((sum, [, value]) => sum + value, 0);
  return { total, stages };
}

interface TalkTurn {
  view: SessionView;
  event: ReportEvent;
}

function talkTurns(context: Context): TalkTurn[] {
  return context.views.flatMap((view) => view.events.filter((event) => event.type === "talk_turn").map((event) => ({ view, event })));
}

function verdicts(context: Context): string[] {
  const { complete, options } = context;
  const rows: string[][] = [];
  const kill: string[] = [];
  const share = (part: number, whole: number) => `${part} of ${whole} (${formatPercent(part, whole)})`;
  const judge = (part: number, whole: number, threshold: number): Verdict =>
    whole === 0 ? "NO DATA" : part / whole >= threshold ? "PASS" : "FAIL";

  const clear = complete.filter(isClearRich).length;
  rows.push([
    "H1 A rich mix is clearly preferred",
    "≥ 7 of 10 complete sessions pick the rich version with strength ≥ 3",
    share(clear, complete.length),
    judge(clear, complete.length, H1_PASS),
  ]);
  if (complete.length > 0 && clear / complete.length < H1_KILL) {
    kill.push("H1: fewer than 6 of 10 clearly prefer the rich version. PRD 6 says to stop work on the sound pipeline.");
  }

  const signed = complete.filter((view) => view.signedUp).length;
  rows.push(["H2 Listeners want the next episode", "≥ 5 of 10 complete sessions leave an email", share(signed, complete.length), judge(signed, complete.length, H2_PASS)]);

  if (options.test === 1) {
    rows.push(["H3 Listeners talk instead of tapping", "≥ 40% of talk turns are spoken (Test 2)", "not measured", "NOT IN TEST 1"]);
    rows.push(["H4 The intent mapping feels fair", "Q8 mean ≥ 4/5 and golden set ≥ 90% (Test 2)", "not measured", "NOT IN TEST 1"]);
  } else {
    const turns = talkTurns(context);
    const spoken = turns.filter(({ event }) => event.data.mode === "voice").length;
    rows.push(["H3 Listeners talk instead of tapping", "≥ 40% of talk turns are spoken", share(spoken, turns.length), judge(spoken, turns.length, H3_PASS)]);
    if (turns.length > 0 && spoken / turns.length < H3_KILL) {
      kill.push("H3: fewer than 20% of talk turns are spoken. PRD 6 says voice becomes optional and talk scenes stay tap-first.");
    }
    const fairness = context.views.map((view) => scale(view.answers.get("final:q8"))).filter((value): value is number => value !== null);
    const fairMean = mean(fairness);
    rows.push([
      "H4 The intent mapping feels fair",
      "Q8 mean ≥ 4/5 (golden set ≥ 90% with 0 critical errors: see the talk eval report)",
      `mean ${formatNumber(fairMean)} over ${fairness.length} answers`,
      fairMean === null ? "NO DATA" : fairMean >= H4_FAIRNESS ? "PASS (Q8 only)" : "FAIL (Q8 only)",
    ]);
  }

  const production = options.production ?? {};
  const hours = typeof production.ownerLog === "string" ? ownerHours(production.ownerLog) : null;
  const timings = renderTimings(production.renderReport ?? null);
  const renderText = timings.total === null ? "render time unknown" : `render ${(timings.total / 60).toFixed(1)} min`;
  rows.push([
    "H5 One person can produce an episode fast",
    "A new 3-minute scene goes from partition to test link in ≤ 1 day (8 h) of owner time",
    hours === null ? `owner time not logged; ${renderText}` : `${formatNumber(hours)} h of owner time; ${renderText}`,
    hours === null ? "OWNER INPUT NEEDED" : hours <= H5_HOURS ? "PASS" : "FAIL",
  ]);
  if (hours !== null && hours > H5_KILL_HOURS) {
    kill.push("H5: the scene took more than 2 days of owner time. PRD 6 says to simplify the pipeline before episode 1.");
  }

  const lines = ["## Verdicts", "", table(["Hypothesis", "Pass threshold (PRD 2.2)", "Result", "Verdict"], rows), ""];
  lines.push(kill.length === 0 ? "No kill criterion of PRD 6 is met." : `Kill criteria met (PRD 6):\n\n${kill.map((line) => `- ${line}`).join("\n")}`, "");
  return lines;
}

function sessionsSection(context: Context): string[] {
  const { views, complete } = context;
  const platforms = countBy(views, (view) => view.session.platform ?? "unknown");
  const orders = countBy(views, (view) => view.session.ab_order);
  const finishedBoth = views.filter((view) => view.finishedVersions >= 2).length;
  const list = (counts: Map<string, number>) => [...counts].map(([name, count]) => `${name} ${count}`).join(", ") || "none";
  const lines = [
    "## Sessions",
    "",
    `- Started: ${views.length} (${list(platforms)}).`,
    `- A/B order: ${list(orders)}.`,
    `- Finished both versions: ${finishedBoth} of ${views.length}.`,
    `- Completed (answered the comparison question Q3): ${complete.length} of ${views.length} (${formatPercent(complete.length, views.length)}). ` +
      `Target: 8 of 10 started sessions (${views.length === 0 ? "NO DATA" : complete.length / views.length >= COMPLETION_TARGET ? "met" : "not met"}).`,
    "",
  ];
  const repeated = [...countBy(complete, (view) => view.session.tester)].filter(([, count]) => count > 1);
  if (repeated.length > 0) {
    lines.push(`Testers with more than one complete session (each one counts): ${repeated.map(([tester, count]) => `${tester} (${count})`).join(", ")}.`, "");
  }
  if (views.length > 0) {
    lines.push(
      table(
        ["Tester", "Started", "Platform", "Order", "Headphone check", "Consent", "Versions finished", "Complete"],
        views.map((view) => [
          view.session.tester,
          dateText(view.session.created_at),
          view.session.platform ?? "unknown",
          view.session.ab_order,
          view.session.headphone_check ?? "not recorded",
          view.session.consent_at === null ? "no" : view.session.consent_transcripts ? "yes, with transcripts" : "yes",
          view.finishedVersions,
          view.complete ? "yes" : "no",
        ]),
      ),
      "",
    );
  }
  return lines;
}

function headphoneSection(context: Context): string[] {
  const counts = countBy(context.views, (view) => view.session.headphone_check ?? "not recorded");
  const order = ["pass", "retry_pass", "fail", "not recorded"];
  return [
    "## Headphone check",
    "",
    table(["Result", "Sessions"], order.map((name) => [name, counts.get(name) ?? 0])),
    "",
    "`retry_pass` passed on the second try. A `fail` session still listened (the check only shows how to fix the setup).",
    "",
  ];
}

function preferenceSection(context: Context): string[] {
  const { complete } = context;
  const count = (filter: (view: SessionView) => boolean, views = complete) => views.filter(filter).length;
  const strengths = (variant: Variant) =>
    complete.filter((view) => view.preferred === variant && view.strength !== null).map((view) => view.strength as number);
  const strengthText = (variant: Variant) => {
    const values = strengths(variant);
    return values.length === 0 ? "no answer" : `mean ${formatNumber(mean(values))} (answers: ${values.join(", ")})`;
  };
  const clear = count(isClearRich);
  const lines = [
    "## Preference (Q3 and Q4)",
    "",
    "Q3 « Laquelle préfères-tu ? » is mapped to plain or rich with each session's order. A clear preference is the rich version with Q4 at 3 or more.",
    "",
    table(
      ["Answer", "Sessions", "Share"],
      [
        ["Prefers rich", count((view) => view.preferred === "rich"), formatPercent(count((view) => view.preferred === "rich"), complete.length)],
        ["Prefers plain", count((view) => view.preferred === "plain"), formatPercent(count((view) => view.preferred === "plain"), complete.length)],
        ["No preference", count((view) => view.preferred === "none"), formatPercent(count((view) => view.preferred === "none"), complete.length)],
      ],
    ),
    "",
    `- Clear preference for rich: ${clear} of ${complete.length} complete sessions (${formatPercent(clear, complete.length)}).`,
    `- Strength (Q4) when rich is preferred: ${strengthText("rich")}.`,
    `- Strength (Q4) when plain is preferred: ${strengthText("plain")}.`,
    "",
    "By order (a strong link between preference and order points to a learning effect, PRD 19):",
    "",
    table(
      ["Order", "Complete", "Prefers rich", "Prefers plain", "No preference", "Clear rich", "Chose Version 2"],
      (["plain-rich", "rich-plain"] as const).map((order) => {
        const views = complete.filter((view) => view.session.ab_order === order);
        return [
          order,
          views.length,
          count((view) => view.preferred === "rich", views),
          count((view) => view.preferred === "plain", views),
          count((view) => view.preferred === "none", views),
          count(isClearRich, views),
          count((view) => view.answers.get("final:q3") === "version_2", views),
        ];
      }),
    ),
    "",
  ];
  return lines;
}

function ratingsSection(context: Context): string[] {
  const rows: (string | number)[][] = [];
  for (const variant of ["plain", "rich"] as const) {
    for (const heard of [1, 2, null] as const) {
      const views = context.views.filter((view) => heard === null || versionOf(view, variant) === heard);
      const values = (question: string) =>
        views.map((view) => scale(view.answers.get(`${variant}:${question}`))).filter((value): value is number => value !== null);
      const q1 = values("q1");
      const q2 = values("q2");
      rows.push([
        variant,
        heard === 1 ? "first (Version 1)" : heard === 2 ? "second (Version 2)" : "both orders",
        Math.max(q1.length, q2.length),
        formatNumber(mean(q1)),
        formatNumber(mean(q2)),
      ]);
    }
  }
  return [
    "## Ratings per version (Q1 and Q2)",
    "",
    "Q1 « Tu as aimé cette version ? » and Q2 « Pendant l'écoute, tu avais envie de connaître la suite ? », 1 to 5, asked after each version.",
    "",
    table(["Variant", "Heard", "Answers", "Q1 mean", "Q2 mean"], rows),
    "",
  ];
}

function contextSection(context: Context): string[] {
  const places = new Map<string, number>();
  const devices = new Map<string, number>();
  for (const view of context.views) {
    const raw = view.answers.get("final:q6");
    if (raw === undefined) continue;
    try {
      const value = JSON.parse(raw) as { place?: unknown; device?: unknown };
      if (typeof value.place === "string") places.set(value.place, (places.get(value.place) ?? 0) + 1);
      if (typeof value.device === "string") devices.set(value.device, (devices.get(value.device) ?? 0) + 1);
    } catch {
      // An answer stored by hand in another format is skipped.
    }
  }
  const list = (counts: Map<string, number>) => [...counts].map(([name, count]) => `${name} ${count}`).join(", ") || "no answer";
  return ["## Listening context (Q6)", "", `- Where: ${list(places)}.`, `- With what: ${list(devices)}.`, ""];
}

function signupSection(context: Context): string[] {
  const total = context.views.filter((view) => view.signedUp).length;
  const complete = context.complete.filter((view) => view.signedUp).length;
  return [
    "## Email opt-ins (Q7)",
    "",
    `${plural(total, "session")} left an email (${complete} of ${plural(context.complete.length, "complete session")}). The addresses stay in the database and are not shown here.`,
    "",
  ];
}

/**
 * Where an incomplete session stopped: the last step of the story it reached (a node, the start or
 * the end of a version), or the last step before the story. Pauses and errors are not steps.
 */
function stoppedAt(view: SessionView): string {
  const events = [...view.events].reverse();
  if (events.length === 0) return "no event received";
  const isVersionMark = (event: ReportEvent) => event.type === "version_start" || event.type === "version_end";
  const step = events.find((event) => event.variant !== null && (event.node !== null || isVersionMark(event)));
  if (step === undefined) {
    const before = events.find((event) => ["consent", "headphone_check", "session_start"].includes(event.type));
    return `before Version 1 (last step: ${before?.type ?? events[0]?.type ?? "none"})`;
  }
  const version = versionOf(view, step.variant) ?? "?";
  if (step.type === "version_end") return `after Version ${version} (survey not answered)`;
  if (step.type === "version_start") return `start of Version ${version}, before its first node`;
  return `Version ${version}, node ${step.node}`;
}

function dropOffSection(context: Context): string[] {
  const incomplete = context.views.filter((view) => !view.complete);
  const lines = ["## Drop-off per node", ""];
  if (incomplete.length === 0) {
    lines.push("Every session reached the comparison survey.", "");
  } else {
    const stops = countBy(incomplete, stoppedAt);
    lines.push(
      `${plural(incomplete.length, "session")} stopped before the comparison survey:`,
      "",
      table(["Stopped at", "Sessions"], [...stops].sort((a, b) => b[1] - a[1]).map(([where, count]) => [where, count])),
      "",
    );
  }

  const reached = new Map<string, [Set<string>, Set<string>]>();
  for (const view of context.views) {
    for (const event of view.events) {
      const version = versionOf(view, event.variant);
      if (event.node === null || version === null) continue;
      const entry = reached.get(event.node) ?? [new Set<string>(), new Set<string>()];
      (version === 1 ? entry[0] : entry[1]).add(view.session.id);
      reached.set(event.node, entry);
    }
  }
  if (reached.size > 0) {
    lines.push(
      "Sessions that reached each node:",
      "",
      table(
        ["Node", "Version 1", "Version 2"],
        [...reached].map(([node, [first, second]]) => [node, first.size, second.size]),
      ),
      "",
    );
  }
  return lines;
}

function choicesSection(context: Context): string[] {
  const lines = ["## Choices", ""];
  const made = context.views.flatMap((view) =>
    view.events.filter((event) => event.type === "choice_made").map((event) => ({ view, event })),
  );
  if (made.length === 0) return [...lines, "No choice was made.", ""];

  const nodes = [...new Set(made.map(({ event }) => event.node ?? "?"))];
  for (const node of nodes) {
    const here = made.filter(({ event }) => event.node === node);
    const options = new Map<string, [number, number]>();
    for (const { view, event } of here) {
      const target = typeof event.data.to === "string" ? ` (to ${event.data.to})` : "";
      const name = `option ${String(event.data.option)}${target}`;
      const [first, second] = options.get(name) ?? [0, 0];
      options.set(name, versionOf(view, event.variant) === 2 ? [first, second + 1] : [first + 1, second]);
    }
    const times = here.map(({ event }) => event.data.decision_ms).filter((value): value is number => typeof value === "number");
    const reprompts = context.views.flatMap((view) => view.events).filter((event) => event.type === "reprompt_played" && event.node === node).length;
    lines.push(
      `### ${node}`,
      "",
      table(
        ["Option (index from 0)", "Version 1", "Version 2", "Total"],
        [...options]
          .sort((a, b) => a[0].localeCompare(b[0]))
          .map(([name, [first, second]]) => [name, first, second, first + second]),
      ),
      "",
      `Decision time over ${plural(times.length, "choice")}: median ${formatMs(percentile(times, 50))}, p95 ${formatMs(percentile(times, 95))}. ` +
        `Reprompt played ${plural(reprompts, "time")}.`,
      "",
    );
  }
  return lines;
}

function talkSection(context: Context): string[] {
  const lines = ["## Talk scenes", ""];
  const all = context.views.flatMap((view) => view.events.map((event) => ({ view, event })));
  const outcomes = all.filter(({ event }) => event.type === "talk_outcome");
  const turns = talkTurns(context);
  if (outcomes.length === 0 && turns.length === 0) return [...lines, "No talk scene was played.", ""];

  const nodes = [...new Set([...outcomes, ...turns].map(({ event }) => event.node ?? "?"))];
  for (const node of nodes) {
    const nodeOutcomes = outcomes.filter(({ event }) => event.node === node);
    const nodeTurns = turns.filter(({ event }) => event.node === node);
    const rows = (["success", "partial", "failure"] as const).map((outcome) => {
      const matching = nodeOutcomes.filter(({ event }) => event.data.outcome === outcome);
      const first = matching.filter(({ view, event }) => versionOf(view, event.variant) === 1).length;
      return [outcome, first, matching.length - first, matching.length];
    });
    const modes = countBy(nodeTurns, ({ event }) => String(event.data.mode));
    const intents = countBy(nodeTurns, ({ event }) => String(event.data.intent));
    const elseApplied = nodeTurns.filter(({ event }) => event.data.else_applied === true).length;
    const fallbacks = all.filter(({ event }) => event.type === "talk_fallback" && event.node === node).length;
    lines.push(
      `### ${node}`,
      "",
      table(["Outcome", "Version 1", "Version 2", "Total"], rows),
      "",
      `- Turns: ${nodeTurns.length} (tap ${modes.get("tap") ?? 0}, voice ${modes.get("voice") ?? 0}, text ${modes.get("text") ?? 0}).`,
      `- Intent replaced by its \`else\` (requires false): ${plural(elseApplied, "turn")}. Fallbacks to tap options: ${fallbacks}.`,
      `- Intents: ${[...intents].map(([intent, count]) => `${intent} ${count}`).join(", ") || "none"}.`,
      "",
    );
  }

  const latencies = turns
    .filter(({ event }) => event.data.mode === "voice" || event.data.mode === "text")
    .map(({ event }) => event.data.latency_ms)
    .filter((value): value is number => typeof value === "number");
  const p50 = percentile(latencies, 50);
  const p95 = percentile(latencies, 95);
  lines.push("### Talk latency", "");
  if (latencies.length === 0) {
    lines.push("No voice or text turn with a latency (Test 1 is tap only).", "");
  } else {
    const met = p50 !== null && p95 !== null && p50 <= 2500 && p95 <= 4000;
    lines.push(
      `End of speech to reply start, over ${latencies.length} voice and text turns: p50 ${formatMs(p50)}, p95 ${formatMs(p95)}. ` +
        `Target p50 ≤ 2.5 s and p95 ≤ 4 s (${met ? "met" : "not met"}).`,
      "",
    );
  }
  const spoken = turns.filter(({ event }) => event.data.mode === "voice").length;
  lines.push(`Spoken turns: ${spoken} of ${turns.length} (${formatPercent(spoken, turns.length)}). Microphone access is not recorded, so this counts every turn.`, "");
  return lines;
}

function fairnessSection(context: Context): string[] {
  const values = context.views.map((view) => scale(view.answers.get("final:q8"))).filter((value): value is number => value !== null);
  const counts = [1, 2, 3, 4, 5].map((score) => [score, values.filter((value) => value === score).length]);
  return [
    "## Fairness (Q8)",
    "",
    `« La réaction de Bastien t'a paru juste ? » mean ${formatNumber(mean(values))} over ${values.length} answers.`,
    "",
    table(["Score", "Answers"], counts),
    "",
  ];
}

/** Something@domain.tld inside free text. The TLD is letters only, so a final full stop stays out. */
const EMAIL_IN_TEXT = /[^\s@<>()[\]"',;:]+@[^\s@<>()[\]"',;:]+\.[A-Za-z]{2,}/g;

/** Free text without email addresses (PRD 14.9: tester labels only, never emails). */
export function withoutEmails(text: string): string {
  return text.replace(EMAIL_IN_TEXT, "[email removed]");
}

function freeTextSection(context: Context): string[] {
  const lines = ["## Free-text answers (Q5)", "", "« Qu'est-ce qui a fait la différence ? », verbatim, email addresses removed.", ""];
  const answered = context.views.filter((view) => view.answers.has("final:q5"));
  if (answered.length === 0) return [...lines, "No answer.", ""];
  for (const view of answered) {
    const preference =
      view.preferred === null ? "no preference given" : view.preferred === "none" ? "no preference" : `prefers ${view.preferred}`;
    const strength = view.strength === null ? "" : `, strength ${view.strength}`;
    lines.push(`**${view.session.tester}** (${view.session.ab_order}, ${preference}${strength}):`, "");
    const text = withoutEmails(view.answers.get("final:q5") ?? "");
    lines.push(...text.split(/\r?\n/).map((line) => `> ${line}`), "");
  }
  return lines;
}

function errorsSection(context: Context): string[] {
  const errors = context.views.flatMap((view) => view.events).filter((event) => event.type === "error");
  const lines = ["## Player errors", ""];
  if (errors.length === 0) return [...lines, "No error event.", ""];
  const counts = countBy(errors, (event) => String(event.data.code));
  return [...lines, table(["Code", "Events"], [...counts]), ""];
}

function productionSection(context: Context): string[] {
  const production = context.options.production ?? {};
  const lines = ["## Production (H5)", ""];
  const reportPath = production.renderReportPath ?? "render-report.json";
  if (production.renderReport === undefined || production.renderReport === null) {
    lines.push(`- \`${reportPath}\` was not found: render the story to measure the render time.`);
  } else {
    const { total, stages } = renderTimings(production.renderReport);
    if (total === null) {
      lines.push(`- \`${reportPath}\` has no stage timings this report can read.`);
    } else {
      const detail = stages.map(([name, value]) => `${name} ${value.toFixed(1)} s`).join(", ");
      lines.push(`- Last render (\`${reportPath}\`): ${(total / 60).toFixed(1)} min${detail === "" ? "" : ` (${detail})`}.`);
    }
  }
  const logPath = production.ownerLogPath ?? "docs/tests/owner-log.md";
  if (typeof production.ownerLog !== "string") {
    lines.push(
      `- Owner log \`${logPath}\` was not found. Write one line per work session on the new scene, for example ` +
        "`- 2026-12-20: 2.5 h, wrote and rendered the scene`, and run the report again.",
    );
  } else {
    const hours = ownerHours(production.ownerLog);
    lines.push(
      hours === null
        ? `- Owner log \`${logPath}\` has no line such as \`- 2026-12-20: 2.5 h, ...\`.`
        : `- Owner log \`${logPath}\`: ${formatNumber(hours)} h in total. Threshold: 8 h (one day).`,
    );
  }
  lines.push("");
  return lines;
}

/** The whole report as Markdown. */
export function buildReport(rows: ReportRows, options: ReportOptions): string {
  const { views, evalCount } = buildViews(rows);
  const context: Context = { views, complete: views.filter((view) => view.complete), options };
  const sections = [
    header(context, evalCount),
    verdicts(context),
    sessionsSection(context),
    headphoneSection(context),
    preferenceSection(context),
    ratingsSection(context),
    contextSection(context),
    signupSection(context),
    dropOffSection(context),
    choicesSection(context),
    talkSection(context),
    options.test === 2 ? fairnessSection(context) : [],
    freeTextSection(context),
    errorsSection(context),
    productionSection(context),
  ];
  return `${sections.flat().join("\n").replace(/\n{3,}/g, "\n\n").trimEnd()}\n`;
}
