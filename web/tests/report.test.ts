/** The test report (PRD 14.9) built from two dry-run sessions, one per A/B order (M4 acceptance). */

import { describe, expect, it } from "vitest";
import { buildReport, ownerHours, renderTimings } from "@/lib/report/build";
import { formatPercent, percentile } from "@/lib/report/stats";
import { dryRunRows, SESSION_A, SESSION_B, withEvalSession, withStoppedSession, withTest2Talk } from "./fixtures/report-rows";

const GENERATED = new Date(Date.UTC(2026, 11, 21, 9, 0));

/** The lines of one `## ` section. */
function section(markdown: string, title: string): string {
  const start = markdown.indexOf(`\n## ${title}`);
  if (start === -1) throw new Error(`no section ${title}`);
  const end = markdown.indexOf("\n## ", start + 1);
  return markdown.slice(start, end === -1 ? undefined : end);
}

/** The verdict row of a hypothesis. */
function verdict(markdown: string, id: string): string {
  return section(markdown, "Verdicts").split("\n").find((line) => line.startsWith(`| ${id} `)) ?? "";
}

describe("buildReport, Test 1 dry run", () => {
  const markdown = buildReport(dryRunRows(), { test: 1, generatedAt: GENERATED, since: new Date(Date.UTC(2026, 11, 18)) });

  it("has every section of PRD 14.9, in order", () => {
    const titles = [...markdown.matchAll(/^## (.+)$/gm)].map((match) => match[1]);
    expect(titles).toEqual([
      "Verdicts",
      "Sessions",
      "Headphone check",
      "Preference (Q3 and Q4)",
      "Ratings per version (Q1 and Q2)",
      "Listening context (Q6)",
      "Email opt-ins (Q7)",
      "Drop-off per node",
      "Choices",
      "Talk scenes",
      "Free-text answers (Q5)",
      "Player errors",
      "Production (H5)",
    ]);
    expect(markdown.startsWith("# Test 1 results\n")).toBe(true);
    expect(markdown).toContain("Generated on 2026-12-21 09:00 UTC");
    expect(markdown).toContain("Sessions created since 2026-12-18 00:00 UTC.");
  });

  it("says the sample is too small and still computes", () => {
    expect(markdown).toContain("> Sample too small: 2 complete sessions");
    expect(verdict(markdown, "H1")).toContain("| 1 of 2 (50%) | FAIL |");
  });

  it("counts sessions started and completed", () => {
    const sessions = section(markdown, "Sessions");
    expect(sessions).toContain("- Started: 2 (ios 1, android 1).");
    expect(sessions).toContain("- A/B order: plain-rich 1, rich-plain 1.");
    expect(sessions).toContain("- Finished both versions: 2 of 2.");
    expect(sessions).toContain("- Completed (answered the comparison question Q3): 2 of 2 (100%). Target: 8 of 10 started sessions (met).");
    expect(sessions).toContain("| T01 | 2026-12-20 18:00 UTC | ios | plain-rich | pass | yes | 2 | yes |");
  });

  it("shows headphone check results", () => {
    const check = section(markdown, "Headphone check");
    expect(check).toContain("| pass | 1 |");
    expect(check).toContain("| retry_pass | 1 |");
    expect(check).toContain("| fail | 0 |");
  });

  it("maps Version 1 and Version 2 to plain and rich with each session's order", () => {
    const preference = section(markdown, "Preference (Q3 and Q4)");
    // T01 (plain-rich) chose Version 2 = rich with strength 4; T02 (rich-plain) chose Version 1 = rich with strength 2.
    expect(preference).toContain("| Prefers rich | 2 | 100% |");
    expect(preference).toContain("| Prefers plain | 0 | 0% |");
    expect(preference).toContain("- Clear preference for rich: 1 of 2 complete sessions (50%).");
    expect(preference).toContain("- Strength (Q4) when rich is preferred: mean 3.0 (answers: 4, 2).");
    expect(preference).toContain("| plain-rich | 1 | 1 | 0 | 0 | 1 | 1 |");
    expect(preference).toContain("| rich-plain | 1 | 1 | 0 | 0 | 0 | 0 |");
  });

  it("gives Q1 and Q2 per variant and per order", () => {
    const ratings = section(markdown, "Ratings per version (Q1 and Q2)");
    expect(ratings).toContain("| plain | first (Version 1) | 1 | 3.0 | 4.0 |");
    expect(ratings).toContain("| plain | second (Version 2) | 1 | 4.0 | 2.0 |");
    expect(ratings).toContain("| rich | first (Version 1) | 1 | 4.0 | 3.0 |");
    expect(ratings).toContain("| rich | second (Version 2) | 1 | 5.0 | 5.0 |");
    expect(ratings).toContain("| rich | both orders | 2 | 4.5 | 4.0 |");
  });

  it("counts email opt-ins without any address", () => {
    expect(section(markdown, "Email opt-ins (Q7)")).toContain("1 session left an email (1 of 2 complete sessions).");
    expect(verdict(markdown, "H2")).toContain("| 1 of 2 (50%) | PASS |");
    expect(markdown).not.toMatch(/@/);
  });

  it("shows the nodes each session reached", () => {
    const dropOff = section(markdown, "Drop-off per node");
    expect(dropOff).toContain("Every session reached the comparison survey.");
    expect(dropOff).toContain("| intro | 2 | 2 |");
    expect(dropOff).toContain("| willows | 0 | 1 |");
  });

  it("gives the choice distribution and decision times", () => {
    const choices = section(markdown, "Choices");
    expect(choices).toContain("### path");
    expect(choices).toContain("| option 0 (to bridge) | 2 | 1 | 3 |");
    expect(choices).toContain("| option 1 (to willows) | 0 | 1 | 1 |");
    // Decision times 4200, 2500, 9800, 3100 ms: nearest-rank median 3100, p95 9800.
    expect(choices).toContain("Decision time over 4 choices: median 3.1 s, p95 9.8 s. Reprompt played 1 time.");
  });

  it("gives talk outcomes, modes and the latency section", () => {
    const talk = section(markdown, "Talk scenes");
    expect(talk).toContain("| success | 1 | 1 | 2 |");
    expect(talk).toContain("| partial | 0 | 1 | 1 |");
    expect(talk).toContain("| failure | 1 | 0 | 1 |");
    expect(talk).toContain("- Turns: 10 (tap 10, voice 0, text 0).");
    expect(talk).toContain("(requires false): 1 turn.");
    expect(talk).toContain("No voice or text turn with a latency (Test 1 is tap only).");
  });

  it("quotes free-text answers verbatim, with tester labels only", () => {
    const freeText = section(markdown, "Free-text answers (Q5)");
    expect(freeText).toContain("**T01** (plain-rich, prefers rich, strength 4):");
    expect(freeText).toContain("> La pluie sur le toit m'a mis dedans.\n> Et Bastien à droite, c'était fort.");
    expect(freeText).toContain("> Pas une grosse différence | un peu plus vivant.");
    expect(section(markdown, "Listening context (Q6)")).toContain("- Where: transports 1, chez_moi 1.");
  });

  it("gives a verdict for every hypothesis, H3 and H4 only in Test 2", () => {
    for (const id of ["H1", "H2", "H3", "H4", "H5"]) expect(verdict(markdown, id)).not.toBe("");
    expect(verdict(markdown, "H3")).toContain("| NOT IN TEST 1 |");
    expect(verdict(markdown, "H4")).toContain("| NOT IN TEST 1 |");
    expect(verdict(markdown, "H5")).toContain("| OWNER INPUT NEEDED |");
    expect(markdown).toContain("- H1: fewer than 6 of 10 clearly prefer the rich version.");
    expect(markdown).not.toContain("## Fairness");
  });

  it("lists player errors and is plain text without em dashes", () => {
    expect(section(markdown, "Player errors")).toContain("| decode_failed | 1 |");
    expect(markdown).not.toContain("\u2014");
  });

  it("does not change between two runs on the same rows", () => {
    expect(buildReport(dryRunRows(), { test: 1, generatedAt: GENERATED, since: new Date(Date.UTC(2026, 11, 18)) })).toBe(markdown);
  });
});

describe("buildReport, other cases", () => {
  it("leaves out EVAL sessions everywhere", () => {
    const withEval = buildReport(withEvalSession(dryRunRows()), { test: 1, generatedAt: GENERATED });
    const without = buildReport(dryRunRows(), { test: 1, generatedAt: GENERATED });
    expect(withEval).toContain("2 sessions counted; 1 EVAL session left out.");
    expect(withEval.replace("1 EVAL session left out", "0 EVAL sessions left out")).toBe(without);
    expect(withEval).not.toContain("EVAL01");
    expect(withEval).not.toContain("EVAL TEXT");
  });

  it("shows where an unfinished session stopped", () => {
    const markdown = buildReport(withStoppedSession(dryRunRows()), { test: 1, generatedAt: GENERATED });
    const dropOff = section(markdown, "Drop-off per node");
    expect(dropOff).toContain("1 session stopped before the comparison survey:");
    expect(dropOff).toContain("| Version 1, node path | 1 |");
    expect(dropOff).toContain("| path | 3 | 2 |");
    expect(section(markdown, "Sessions")).toContain("2 of 3 (67%). Target: 8 of 10 started sessions (not met).");
    expect(section(markdown, "Headphone check")).toContain("| fail | 1 |");
  });

  it("says a session stopped at the start of Version 2 when no node of Version 2 was reached", () => {
    const rows = dryRunRows();
    const starts = rows.events.filter((event) => event.session_id === SESSION_B && event.type === "version_start");
    const cut = rows.events.indexOf(starts[1] as (typeof rows.events)[number]);
    const stopped = {
      ...rows,
      events: rows.events.filter((event, index) => event.session_id !== SESSION_B || index <= cut),
      surveys: rows.surveys.filter((row) => row.session_id !== SESSION_B),
    };
    const dropOff = section(buildReport(stopped, { test: 1 }), "Drop-off per node");
    expect(dropOff).toContain("| start of Version 2, before its first node | 1 |");
  });

  it("judges H3 and H4 in Test 2 and gives the talk latency", () => {
    const markdown = buildReport(withTest2Talk(dryRunRows()), { test: 2, generatedAt: GENERATED });
    expect(verdict(markdown, "H3")).toContain("| 3 of 14 (21%) | FAIL |");
    expect(verdict(markdown, "H4")).toContain("| mean 4.5 over 2 answers | PASS (Q8 only) |");
    const talk = section(markdown, "Talk scenes");
    // Latencies 1800, 2200, 3900, 2600 ms over the voice and text turns.
    expect(talk).toContain("over 4 voice and text turns: p50 2.2 s, p95 3.9 s. Target p50 ≤ 2.5 s and p95 ≤ 4 s (met).");
    expect(talk).toContain("- Turns: 14 (tap 10, voice 3, text 1).");
    expect(talk).toContain("Fallbacks to tap options: 1.");
    expect(section(markdown, "Fairness (Q8)")).toContain("mean 4.5 over 2 answers");
  });

  it("judges H5 from the owner log and shows the render time", () => {
    const markdown = buildReport(dryRunRows(), {
      test: 1,
      generatedAt: GENERATED,
      production: {
        renderReportPath: "dist/ep00-la-crue/render-report.json",
        renderReport: { stages: { plan: 0.4, generate: 1200.5, mix: 299.1 } },
        ownerLogPath: "docs/tests/owner-log.md",
        ownerLog: "# Owner log\n\n- 2026-12-20: 2.5 h, wrote the scene\n- 2026-12-21: 3 h, rendered and fixed two takes\n",
      },
    });
    expect(verdict(markdown, "H5")).toContain("| 5.5 h of owner time; render 25.0 min | PASS |");
    const production = section(markdown, "Production (H5)");
    expect(production).toContain("25.0 min (plan 0.4 s, generate 1200.5 s, mix 299.1 s)");
    expect(production).toContain("5.5 h in total. Threshold: 8 h (one day).");
  });

  it("removes email addresses from free-text answers (PRD 14.9: never emails)", () => {
    const rows = dryRunRows();
    const q5 = rows.surveys.find((row) => row.session_id === SESSION_A && row.question === "q5");
    if (q5 === undefined) throw new Error("fixture has no q5");
    q5.answer = "Super, écris-moi à camille.dupont@example.fr ou à Camille+test@Mail.Example.FR.\nMerci @Bastien !";
    const freeText = section(buildReport(rows, { test: 1 }), "Free-text answers (Q5)");
    expect(freeText).toContain("> Super, écris-moi à [email removed] ou à [email removed].\n> Merci @Bastien !");
    expect(freeText).not.toContain("example");
  });

  it("says when there is no data at all", () => {
    const markdown = buildReport({ sessions: [], events: [], surveys: [], signups: [] }, { test: 1 });
    expect(verdict(markdown, "H1")).toContain("| 0 of 0 (n/a) | NO DATA |");
    expect(markdown).toContain("No choice was made.");
    expect(markdown).toContain("No talk scene was played.");
    expect(markdown).toContain("All sessions in the database.");
    expect(markdown).not.toContain("Generated on");
  });
});

describe("report helpers", () => {
  it("uses nearest-rank percentiles", () => {
    expect(percentile([], 50)).toBeNull();
    expect(percentile([5], 95)).toBe(5);
    expect(percentile([4, 1, 3, 2], 50)).toBe(2);
    expect(percentile([4, 1, 3, 2], 95)).toBe(4);
    expect(percentile(Array.from({ length: 20 }, (_, index) => index + 1), 95)).toBe(19);
    expect(formatPercent(1, 3)).toBe("33%");
  });

  it("reads owner hours from dated lines only", () => {
    expect(ownerHours("- 2026-12-20: 2,5 h écriture\n2026-12-21 : 1h\nnotes: 4 h\n")).toBe(3.5);
    expect(ownerHours("nothing here")).toBeNull();
  });

  it("reads render timings in several shapes", () => {
    expect(renderTimings({ total_seconds: 90, stages: [{ name: "mix", seconds: 30 }] })).toEqual({ total: 90, stages: [["mix", 30]] });
    expect(renderTimings({ stages: { mix: { duration_s: 12 } } })).toEqual({ total: 12, stages: [["mix", 12]] });
    expect(renderTimings("not an object")).toEqual({ total: null, stages: [] });
  });
});
