/** Small rules of the API contract (lib/server/contract.ts). Route tests cover the body checks. */

import { describe, expect, it } from "vitest";
import {
  abOrderForCount,
  CLIENT_EVENT_TYPES,
  EVENT_TYPES,
  isEvalTester,
  isUuid,
  parseSessionBody,
  variantsOf,
} from "@/lib/server/contract";

describe("API contract", () => {
  it("alternates the order on the session count", () => {
    expect([0, 1, 2, 3].map(abOrderForCount)).toEqual(["plain-rich", "rich-plain", "plain-rich", "rich-plain"]);
    expect(variantsOf("plain-rich")).toEqual(["plain", "rich"]);
    expect(variantsOf("rich-plain")).toEqual(["rich", "plain"]);
  });

  it("recognizes EVAL testers by the start of their label", () => {
    expect(["EVAL", "EVAL01", "eval-alex", "Eval 2"].every(isEvalTester)).toBe(true);
    expect(["T01", "T-EVAL", "EVA01", ""].some(isEvalTester)).toBe(false);
  });

  it("accepts session ids in UUID form only", () => {
    expect(isUuid("11111111-1111-4111-8111-111111111111")).toBe(true);
    expect(isUuid("11111111-1111-4111-8111-11111111111")).toBe(false);
    expect(isUuid("' or 1=1 --")).toBe(false);
  });

  it("has the event types of PRD 14.8 plus talk_call for the server", () => {
    expect(CLIENT_EVENT_TYPES).toHaveLength(17);
    expect(EVENT_TYPES.filter((type) => !(CLIENT_EVENT_TYPES as readonly string[]).includes(type))).toEqual(["talk_call"]);
  });

  it("reads ab_order only when allowed", () => {
    expect(parseSessionBody({ platform: "ios", ab_order: "rich-plain" }, { allowAbOrder: false })).toEqual({ ok: true, value: { platform: "ios" } });
    expect(parseSessionBody({ platform: "ios", ab_order: "rich-plain" }, { allowAbOrder: true })).toEqual({
      ok: true,
      value: { platform: "ios", ab_order: "rich-plain" },
    });
    expect(parseSessionBody({ platform: "ios", ab_order: "bad" }, { allowAbOrder: false }).ok).toBe(true);
  });
});
