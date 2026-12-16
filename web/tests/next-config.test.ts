/**
 * next.config.ts keeps `next dev` (npm run dev) from writing web/AGENTS.md: Next.js 16 writes agent
 * instructions there by default, a file that git does not ignore and whose text breaks the repo
 * rules of CLAUDE.md (decision of 2026-12-15). The test runs the same Next.js functions as `next dev`
 * (next/dist/server/lib/start-server.js) on a temporary folder, with this project's settings.
 */

import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import nextConfig from "@/next.config";

const { syncAgentRulesForDev, syncAgentUpgradeForDev } = require("next/dist/server/lib/app-info-log") as {
  syncAgentRulesForDev: (dir: string, enabled: boolean) => Promise<unknown>;
  syncAgentUpgradeForDev: (dir: string, enabled: boolean) => Promise<unknown>;
};

const folders: string[] = [];
afterEach(() => {
  for (const folder of folders.splice(0)) rmSync(folder, { recursive: true, force: true });
});

describe("next.config.ts and the files next dev writes", () => {
  it("turns off the agent rules and upgrade notes, so next dev writes no AGENTS.md", async () => {
    const dir = mkdtempSync(path.join(tmpdir(), "earscape-next-"));
    folders.push(dir);
    await syncAgentRulesForDev(dir, nextConfig.agentRules !== false);
    await syncAgentUpgradeForDev(dir, nextConfig.experimental?.agentUpgrade !== false);
    expect(existsSync(path.join(dir, "AGENTS.md"))).toBe(false);
  });
});
