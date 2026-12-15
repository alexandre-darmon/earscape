/**
 * Write the test report (PRD 14.9):
 *
 *   npm run report -- --test 1 [--since 2026-12-18]
 *
 * Reads the test database (DATABASE_URL from the environment, web/.env.local or the repository's
 * .env), the last render report (dist/<STORY_ID>/render-report.json) and the owner log
 * (docs/tests/owner-log.md) when they exist, and writes docs/tests/test-<n>-results.md.
 */

import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { buildReport } from "../lib/report/build";
import { PgStore } from "../lib/server/db";
import { isMain, parseArgs, readSetting, REPO_DIR, WEB_DIR } from "./env";

export interface ReportArgs {
  test: 1 | 2;
  since: Date | null;
}

export function parseReportArgs(argv: readonly string[]): ReportArgs {
  const args = parseArgs(argv);
  for (const name of args.keys()) {
    if (name !== "test" && name !== "since") throw new Error(`unknown option --${name}`);
  }
  const test = args.get("test");
  if (test !== "1" && test !== "2") throw new Error("--test must be 1 or 2");
  const sinceArg = args.get("since");
  let since: Date | null = null;
  if (sinceArg !== undefined) {
    since = typeof sinceArg === "string" ? new Date(sinceArg) : new Date(Number.NaN);
    if (Number.isNaN(since.getTime())) throw new Error("--since must be a date such as 2026-12-18");
  }
  return { test: test === "1" ? 1 : 2, since };
}

function readOptional(file: string): string | null {
  return existsSync(file) ? readFileSync(file, "utf8") : null;
}

async function main(argv: readonly string[]): Promise<number> {
  const { test, since } = parseReportArgs(argv);
  const url = readSetting("DATABASE_URL", [path.join(WEB_DIR, ".env.local"), path.join(REPO_DIR, ".env")]);
  if (url === null) throw new Error("DATABASE_URL is not set (environment, web/.env.local or .env)");

  const rows = await new PgStore(url.value).readReportRows({ since });

  const storyId = readSetting("STORY_ID", [path.join(WEB_DIR, ".env.local"), path.join(REPO_DIR, ".env")])?.value ?? "ep00-la-crue";
  const renderReportPath = path.join(REPO_DIR, "dist", storyId, "render-report.json");
  const renderText = readOptional(renderReportPath);
  let renderReport: unknown = null;
  if (renderText !== null) {
    try {
      renderReport = JSON.parse(renderText);
    } catch {
      console.warn(`${path.relative(REPO_DIR, renderReportPath)} is not valid JSON: skipped`);
    }
  }
  const ownerLogPath = path.join(REPO_DIR, "docs", "tests", "owner-log.md");

  const markdown = buildReport(rows, {
    test,
    since,
    generatedAt: new Date(),
    production: {
      renderReportPath: path.relative(REPO_DIR, renderReportPath),
      renderReport,
      ownerLogPath: path.relative(REPO_DIR, ownerLogPath),
      ownerLog: readOptional(ownerLogPath),
    },
  });

  const output = path.join(REPO_DIR, "docs", "tests", `test-${test}-results.md`);
  mkdirSync(path.dirname(output), { recursive: true });
  writeFileSync(output, markdown);
  console.log(`wrote ${output}`);
  return 0;
}

if (isMain(import.meta.url)) {
  main(process.argv.slice(2)).then(
    (code) => process.exit(code),
    (error: unknown) => {
      console.error(`report: error: ${error instanceof Error ? error.message : String(error)}`);
      process.exit(1);
    },
  );
}
