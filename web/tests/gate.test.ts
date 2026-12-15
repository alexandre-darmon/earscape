/**
 * M0 acceptance (PRD 18.2): the test page opens with a valid token and returns 404 without one.
 * Pages are noindex (PRD 14.1). The live check is `next start` plus curl; these tests keep the
 * wiring from regressing.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  notFound: (): never => {
    throw new Error("NEXT_NOT_FOUND");
  },
}));

const { default: TestPage, dynamic } = await import("@/app/test/[token]/page");
const { default: Home } = await import("@/app/page");
const { default: nextConfig } = await import("@/next.config");

function open(token: string): Promise<unknown> {
  return TestPage({ params: Promise.resolve({ token }) });
}

describe("token gate on /test/<token>", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("renders the page for a configured token", async () => {
    vi.stubEnv("TEST_TOKENS", '{"k7f3": "T01"}');
    await expect(open("k7f3")).resolves.toBeTruthy();
  });

  it.each(["wrong", "T01", "K7F3", "constructor", "__proto__", ""])("returns 404 for the token '%s'", async (token) => {
    vi.stubEnv("TEST_TOKENS", '{"k7f3": "T01"}');
    await expect(open(token)).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it.each([
    ["missing", undefined],
    ["empty", ""],
    ["not JSON", "{k7f3: T01}"],
    ["a list", '["k7f3"]'],
  ])("returns 404 for every token when TEST_TOKENS is %s", async (_label, value) => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    vi.stubEnv("TEST_TOKENS", value);
    await expect(open("k7f3")).rejects.toThrow("NEXT_NOT_FOUND");
  });

  it("reads TEST_TOKENS on every request", () => {
    expect(dynamic).toBe("force-dynamic");
  });

  it("has no public home page", () => {
    expect(() => Home()).toThrow("NEXT_NOT_FOUND");
  });
});

describe("noindex", () => {
  it("sends X-Robots-Tag: noindex on every path", async () => {
    const rules = (await nextConfig.headers?.()) ?? [];
    expect(rules).toContainEqual({
      source: "/:path*",
      headers: [{ key: "X-Robots-Tag", value: "noindex, nofollow" }],
    });
  });
});
