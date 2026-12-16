import { afterEach, describe, expect, it, vi } from "vitest";
import { isEvalTester } from "@/lib/server/contract";
import { parseTestTokens, testerForToken } from "@/lib/server/tokens";

describe("TEST_TOKENS", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("maps each token to its tester label", () => {
    const tokens = parseTestTokens('{"k7f3": "T01", "p2m9": "T02"}');
    expect(tokens.get("k7f3")).toBe("T01");
    expect(tokens.get("p2m9")).toBe("T02");
    expect(tokens.size).toBe(2);
  });

  it("trims the label, so a stray space never turns an EVAL dry run into a real tester (same rule as immerscore)", () => {
    const raw = '{"k1": " EVAL01", "k2": "T03 "}';
    expect(testerForToken("k1", raw)).toBe("EVAL01");
    expect(isEvalTester(testerForToken("k1", raw) ?? "")).toBe(true);
    expect(testerForToken("k2", raw)).toBe("T03");
  });

  it("is empty when the variable is missing or blank", () => {
    expect(parseTestTokens(undefined).size).toBe(0);
    expect(parseTestTokens("  ").size).toBe(0);
  });

  it("is empty, without throwing, when the JSON is malformed or not an object", () => {
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(parseTestTokens("{k7f3: T01}").size).toBe(0);
    expect(parseTestTokens('["k7f3"]').size).toBe(0);
    expect(parseTestTokens('"k7f3"').size).toBe(0);
    expect(parseTestTokens("null").size).toBe(0);
    expect(log).toHaveBeenCalledTimes(4);
  });

  it("ignores entries whose label is not a non-empty string", () => {
    const tokens = parseTestTokens('{"a": 1, "b": "", "c": null, "": "T09", "d": "T04"}');
    expect([...tokens.entries()]).toEqual([["d", "T04"]]);
  });

  it("ignores labels that the sessions table cannot store (over 64 characters, or U+0000)", () => {
    const raw = JSON.stringify({ a: "T".repeat(65), b: "T".repeat(64), c: "T\u000001" });
    expect([...parseTestTokens(raw).keys()]).toEqual(["b"]);
  });

  it("accepts only configured tokens", () => {
    const raw = '{"k7f3": "T01"}';
    expect(testerForToken("k7f3", raw)).toBe("T01");
    expect(testerForToken("wrong", raw)).toBeNull();
    expect(testerForToken("K7F3", raw)).toBeNull();
    expect(testerForToken("", raw)).toBeNull();
  });

  it("does not match inherited object properties", () => {
    const raw = '{"k7f3": "T01"}';
    for (const token of ["constructor", "__proto__", "toString", "hasOwnProperty"]) {
      expect(testerForToken(token, raw)).toBeNull();
    }
  });

  it("reads process.env.TEST_TOKENS by default", () => {
    vi.stubEnv("TEST_TOKENS", '{"k7f3": "T01"}');
    expect(testerForToken("k7f3")).toBe("T01");
    vi.stubEnv("TEST_TOKENS", "");
    expect(testerForToken("k7f3")).toBeNull();
  });
});
