import { describe, expect, it } from "vitest";
import { compileExpr, evalCondition, evaluate, ExprError, exprFlags, MAX_EXPR_DEPTH, parseExpr } from "@/lib/runtime/expr";
import { readSpec } from "./spec";

interface ExprCases {
  flags: string[];
  valid: { expr: string; true_flags: string[]; expected: boolean }[];
  invalid: { expr: string; error: "syntax" | "unknown_flag" }[];
}

const cases = readSpec<ExprCases>("expr-cases.json");

function errorCode(source: string): string | null {
  try {
    compileExpr(source, cases.flags);
    return null;
  } catch (error) {
    return error instanceof ExprError ? error.code : `unexpected ${String(error)}`;
  }
}

describe("spec/expr-cases.json", () => {
  it.each(cases.valid)("$expr with [$true_flags] is $expected", ({ expr, true_flags, expected }) => {
    expect(evaluate(compileExpr(expr, cases.flags), new Set(true_flags))).toBe(expected);
  });

  it.each(cases.invalid)("'$expr' is rejected with $error", ({ expr, error }) => {
    expect(errorCode(expr)).toBe(error);
  });
});

describe("expressions", () => {
  it("binds && tighter than ||", () => {
    expect(parseExpr("a || b && c")).toEqual({
      kind: "or",
      operands: [
        { kind: "flag", name: "a" },
        { kind: "and", operands: [{ kind: "flag", name: "b" }, { kind: "flag", name: "c" }] },
      ],
    });
  });

  it("keeps a chain of the same operator flat, as the engine does", () => {
    expect(parseExpr("a && b && c")).toEqual({
      kind: "and",
      operands: [{ kind: "flag", name: "a" }, { kind: "flag", name: "b" }, { kind: "flag", name: "c" }],
    });
  });

  it("reports a syntax error before an unknown flag", () => {
    expect(errorCode("zz &&")).toBe("syntax");
  });

  it("lists the flags an expression reads, once each", () => {
    expect(exprFlags(parseExpr("!a && (b || a) && true"))).toEqual(["a", "b"]);
  });

  it("gives the column of a syntax error", () => {
    expect(() => parseExpr("a & b")).toThrow(/column 3/);
  });

  it("treats a null condition as true", () => {
    expect(evalCondition(null, [])).toBe(true);
    expect(evalCondition("a && b", ["a", "b"])).toBe(true);
    expect(evalCondition("a && b", new Set(["a"]))).toBe(false);
  });
});

/** Cases beyond the shared vectors. The engine's expr.py gives the same answer on each of them. */
describe("expressions: edge cases", () => {
  const flags = ["a", "b", "c", "constructor"];

  it.each([
    ["tabs and newlines", "a\t&&\nb"],
    ["Windows line ends", "a\r\n&&\r\nb"],
    ["non-breaking spaces, common in French text", "a && b"],
    ["an ideographic space", "a　&& b"],
    ["control separators that Python's isspace() accepts", "a\x1f&&\x1cb"],
    ["the next-line character", "a\x85&& b"],
  ])("accepts %s as whitespace", (_label, source) => {
    expect(evaluate(compileExpr(source, flags), new Set(["a", "b"]))).toBe(true);
  });

  it.each([
    ["a byte order mark", "﻿a"],
    ["a zero-width space", "a​&& b"],
  ])("rejects %s, as the engine does", (_label, source) => {
    expect(errorCode(source)).toBe("syntax");
  });

  it.each([
    ["true_flag", "unknown_flag"],
    ["truex", "unknown_flag"],
    ["falsey", "unknown_flag"],
    ["TRUE", "syntax"],
    ["True", "syntax"],
    ["true(", "syntax"],
    ["a &&& b", "syntax"],
    ["a ||| b", "syntax"],
    ["!!", "syntax"],
    ["a !b", "syntax"],
    ["a && (b || c", "syntax"],
    ["a && b)", "syntax"],
    ["a_B", "syntax"],
    ["é", "syntax"],
    ["a && 1", "syntax"],
  ])("'%s' gives %s", (source, code) => {
    expect(errorCode(source)).toBe(code);
  });

  it("reads keywords and flag names that look like keywords", () => {
    expect(evaluate(compileExpr("!true || (false)", flags), new Set())).toBe(false);
    expect(evaluate(compileExpr("a_ || a__b", ["a_", "a__b"]), new Set(["a__b"]))).toBe(true);
  });

  it("does not confuse a flag with an inherited object property", () => {
    expect(evalCondition("constructor", [])).toBe(false);
    expect(evalCondition("constructor", ["constructor"])).toBe(true);
    expect(() => compileExpr("constructor || a", flags)).not.toThrow();
    expect(() => compileExpr("constructor", ["a"])).toThrow(/unknown flag 'constructor'/);
  });

  it("accepts nesting up to the limit", () => {
    const depth = MAX_EXPR_DEPTH;
    expect(evaluate(compileExpr(`${"(".repeat(depth)}a${")".repeat(depth)}`, flags), new Set(["a"]))).toBe(true);
    expect(evaluate(compileExpr(`${"!".repeat(depth)}a`, flags), new Set(["a"]))).toBe(true);
  });

  it.each([
    ["parentheses", `${"(".repeat(MAX_EXPR_DEPTH + 1)}a${")".repeat(MAX_EXPR_DEPTH + 1)}`],
    ["negations", `${"!".repeat(MAX_EXPR_DEPTH + 1)}a`],
    ["a mix", `${"!(".repeat(MAX_EXPR_DEPTH)}a${")".repeat(MAX_EXPR_DEPTH)}`],
    ["absurd parentheses", `${"(".repeat(20000)}a${")".repeat(20000)}`],
    ["absurd negations", `${"!".repeat(50000)}a`],
  ])("rejects %s nested beyond the limit with a syntax error, not a stack overflow", (_label, source) => {
    expect(() => parseExpr(source)).toThrow(/nested too deeply/);
    expect(errorCode(source)).toBe("syntax");
  });

  it("evaluates long flat chains without deep recursion", () => {
    const names = Array.from({ length: 5000 }, (_, i) => `f${i}`);
    expect(evaluate(compileExpr(names.join(" && "), names), new Set(names))).toBe(true);
    expect(evaluate(compileExpr(names.join(" || "), names), new Set(["f4999"]))).toBe(true);
  });
});
