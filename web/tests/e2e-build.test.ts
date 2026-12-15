/**
 * The end-to-end test build (NEXT_PUBLIC_E2E=1) cuts every audio file to about a second and opens a
 * read-back route. It must never reach a deployment: next.config.ts refuses to build it on Vercel,
 * and the read-back route answers 404 unless every one of its conditions holds.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as postSession } from "@/app/api/session/route";
import { GET as readBack } from "@/app/test/[token]/e2e/route";
import { PgStore, setStoreForTests } from "@/lib/server/db";
import { request, TOKENS, useMemoryStore } from "./helpers/api";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
  setStoreForTests(undefined);
});

describe("next.config.ts and the test build", () => {
  it("refuses to build on Vercel with NEXT_PUBLIC_E2E=1, so the shortened audio is never deployed", async () => {
    vi.stubEnv("NEXT_PUBLIC_E2E", "1");
    vi.stubEnv("VERCEL", "1");
    await expect(import("@/next.config")).rejects.toThrow(/NEXT_PUBLIC_E2E/);
  });

  it("builds the local test build and every normal build", async () => {
    vi.stubEnv("NEXT_PUBLIC_E2E", "1");
    vi.stubEnv("VERCEL", undefined);
    await expect(import("@/next.config")).resolves.toBeTruthy();
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_E2E", undefined);
    vi.stubEnv("VERCEL", "1");
    await expect(import("@/next.config")).resolves.toBeTruthy();
  });
});

describe("GET /test/<token>/e2e (read back of a session, test build only)", () => {
  const evalToken = Object.entries(TOKENS).find(([, label]) => label.startsWith("EVAL"))?.[0] as string;

  async function sessionOf(token: string): Promise<string> {
    const response = await postSession(request({ platform: "desktop" }, { "x-earscape-token": token }));
    return ((await response.json()) as { session_id: string }).session_id;
  }

  const get = (token: string, session: string) =>
    readBack(new Request(`http://localhost/test/${token}/e2e?session=${session}`), { params: Promise.resolve({ token }) });

  it("answers for a dry run session of the test build", async () => {
    useMemoryStore();
    vi.stubEnv("NEXT_PUBLIC_E2E", "1");
    const session = await sessionOf(evalToken);
    expect((await get(evalToken, session)).status).toBe(200);
  });

  it("answers 404 in a normal build, for a real tester, for another tester's session, or on the real database", async () => {
    useMemoryStore();
    const dryRun = await sessionOf(evalToken);
    const tester = await sessionOf("k7f3");
    expect((await get(evalToken, dryRun)).status).toBe(404); // flag off
    vi.stubEnv("NEXT_PUBLIC_E2E", "1");
    expect((await get("k7f3", tester)).status).toBe(404);
    expect((await get(evalToken, tester)).status).toBe(404);
    expect((await get("e2v2", dryRun)).status).toBe(404);
    setStoreForTests(new PgStore("postgres://user:secret@db.invalid/earscape"));
    expect((await get(evalToken, dryRun)).status).toBe(404);
  });
});
