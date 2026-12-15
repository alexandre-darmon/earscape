import { describe, expect, it } from "vitest";
import type { TalkNode } from "@/lib/runtime/manifest";
import {
  applyEndRules,
  applyFlags,
  initialState,
  NOT_UNDERSTOOD,
  OFF_TOPIC,
  outcomeTarget,
  resolveIntent,
  step,
  takeIdle,
  TalkError,
  visibleTapOptions,
  type TalkRules,
  type TalkState,
  type TalkStep,
} from "@/lib/runtime/talk";
import { fixtureManifest } from "./fixtures/ep00-mini.manifest";
import { readSpec } from "./spec";

interface TalkCases {
  talks: Record<string, TalkRules & { flags: string[] }>;
  cases: { id: string; talk: string; description: string; flags: string[]; inputs: string[]; steps: TalkStep[] }[];
}

const spec = readSpec<TalkCases>("talk-rules-cases.json");
const bastien = spec.talks.bastien as TalkRules;
const chain = spec.talks.chain as TalkRules;

/** Run inputs from a fresh state and return every step. */
function run(talk: TalkRules, flags: string[], inputs: string[]): { steps: TalkStep[]; state: TalkState } {
  let state = initialState(flags);
  const steps: TalkStep[] = [];
  for (const input of inputs) {
    const out = step(talk, state, input);
    steps.push(out.result);
    state = out.state;
  }
  return { steps, state };
}

describe("spec/talk-rules-cases.json", () => {
  it.each(spec.cases)("$id: $description", (testCase) => {
    const talk = spec.talks[testCase.talk];
    expect(talk).toBeDefined();
    const { steps } = run(talk as TalkRules, testCase.flags, testCase.inputs);
    expect(steps).toEqual(testCase.steps);
  });
});

describe("initial state", () => {
  it("starts with the story flags, sorted, and no turn used", () => {
    expect(initialState(["need_found", "clue_lantern", "clue_lantern"])).toEqual({
      flags: ["clue_lantern", "need_found"],
      turn: 0,
      not_understood_used: false,
      ended: false,
      outcome: null,
      idle_played: false,
    });
  });

  it("is not mutated by a step", () => {
    const state = initialState([]);
    const copy = structuredClone(state);
    step(bastien, state, "open_question");
    expect(state).toEqual(copy);
  });
});

describe("step 1: get an intent", () => {
  const talk = fixtureManifest.nodes.bastien as TalkNode;

  it("shows the tap options whose condition is true, with their original index", () => {
    expect(visibleTapOptions(talk, [])).toEqual([
      { index: 0, label: "Lui ordonner d'ouvrir la vanne", intent: "order" },
      { index: 1, label: "Lui rappeler que le village va être noyé", intent: "village" },
      { index: 2, label: "Lui demander ce qui le retient", intent: "open_question" },
    ]);
    expect(visibleTapOptions(talk, ["clue_lullaby"]).map((option) => option.index)).toEqual([0, 2, 4]);
    expect(visibleTapOptions(talk, ["need_found"]).map((option) => option.intent)).toEqual([
      "order",
      "generic_proposal",
      "fit_proposal",
    ]);
  });

  it("rejects an intent id the talk does not define", () => {
    expect(() => step(bastien, initialState([]), "dance")).toThrow(TalkError);
  });

  it("accepts the built-in off_topic", () => {
    expect(step(bastien, initialState([]), OFF_TOPIC).result.reply).toBe("r_off_topic");
  });
});

describe("step 2: requires and else", () => {
  it("keeps the intent when requires is true", () => {
    expect(resolveIntent(chain, ["x"], "a")).toEqual({ intent: "a", else_applied: false });
  });

  it("replaces the intent by its else when requires is false", () => {
    expect(resolveIntent(chain, ["y"], "a")).toEqual({ intent: "b", else_applied: true });
  });

  it("repeats while the replacement is also blocked", () => {
    expect(resolveIntent(chain, [], "a")).toEqual({ intent: "c", else_applied: true });
  });

  it("uses off_topic when the else is missing", () => {
    const talk: TalkRules = {
      ...chain,
      intents: chain.intents.map((intent) => (intent.id === "e" ? { ...intent, else: null } : intent)),
    };
    expect(resolveIntent(talk, [], "e")).toEqual({ intent: OFF_TOPIC, else_applied: true });
  });

  it("stops on an else cycle instead of looping forever", () => {
    const talk: TalkRules = {
      ...chain,
      intents: chain.intents.map((intent) => (intent.id === "c" ? { ...intent, requires: "x", else: "a" } : intent)),
    };
    expect(() => resolveIntent(talk, [], "a")).toThrow(/cycle/);
  });
});

describe("step 3: reply, set and unset", () => {
  it("plays the reply of the effective intent", () => {
    expect(step(bastien, initialState([]), "fit_proposal").result.reply).toBe("r_generic");
  });

  it("applies set, then unset", () => {
    expect(applyFlags(["x"], ["z"], ["x"])).toEqual(["z"]);
    expect(applyFlags([], ["x"], ["x"])).toEqual([]);
    expect(step(chain, initialState(["x"]), "d").result.flags).toEqual(["y"]);
  });
});

describe("step 4: intent outcome", () => {
  it("ends the talk at once and goes to the outcome node, without counting a turn", () => {
    const { result, state } = step(bastien, initialState(["need_found"]), "fit_proposal");
    expect(result).toMatchObject({ outcome: "success", ended: true, next: "end-success", turn: 0 });
    expect(state.ended).toBe(true);
  });

  it("refuses any input after the end", () => {
    const { state } = step(bastien, initialState(["need_found"]), "fit_proposal");
    expect(() => step(bastien, state, "order")).toThrow(/already ended/);
  });

  it("fails when the outcome has no node", () => {
    expect(() => outcomeTarget({ outcomes: { success: "end-success" } }, "partial")).toThrow(TalkError);
  });
});

describe("step 5: turns and not_understood", () => {
  it("counts one turn per input", () => {
    expect(run(bastien, [], ["order", "village"]).state.turn).toBe(2);
  });

  it("does not count the first not_understood", () => {
    const { steps, state } = run(bastien, [], [NOT_UNDERSTOOD]);
    expect(steps[0]).toMatchObject({ intent: NOT_UNDERSTOOD, reply: NOT_UNDERSTOOD, turn: 0 });
    expect(state.not_understood_used).toBe(true);
  });

  it("turns a second not_understood into off_topic, which counts", () => {
    const { steps } = run(bastien, [], [NOT_UNDERSTOOD, "order", NOT_UNDERSTOOD]);
    expect(steps[2]).toMatchObject({ intent: OFF_TOPIC, reply: "r_off_topic", turn: 2 });
  });
});

describe("step 6: end rules", () => {
  it("gives the outcome of the first true rule", () => {
    expect(applyEndRules(bastien, ["need_found"])).toBe("partial");
    expect(applyEndRules(bastien, [])).toBe("failure");
  });

  it("applies when the turns reach max_turns", () => {
    const { steps } = run(bastien, [], ["order", "open_question", "order"]);
    expect(steps.map((s) => s.ended)).toEqual([false, false, true]);
    expect(steps[2]).toMatchObject({ outcome: "partial", next: "end-partial", turn: 3 });
  });

  it("fails when no rule applies", () => {
    expect(() => applyEndRules({ end_rules: [{ if: "need_found", outcome: "partial" }] }, [])).toThrow(TalkError);
  });
});

describe("step 7: wait and idle", () => {
  const talk = fixtureManifest.nodes.bastien as TalkNode;

  it("waits for the next input when the talk goes on", () => {
    const { result } = step(bastien, initialState([]), "order");
    expect(result).toMatchObject({ ended: false, next: null, outcome: null });
  });

  it("plays idle once per talk", () => {
    const first = takeIdle(talk, initialState([]));
    expect(first.play).toBe(true);
    const second = takeIdle(talk, first.state);
    expect(second.play).toBe(false);
  });

  it("never plays idle when the talk has none, or after the end", () => {
    expect(takeIdle({ idle: null }, initialState([])).play).toBe(false);
    const { state } = step(bastien, initialState(["need_found"]), "fit_proposal");
    expect(takeIdle(talk, state).play).toBe(false);
  });
});

/** Cases beyond the shared vectors. */
describe("turn algorithm: edge cases", () => {
  it("lets an intent outcome on the last turn win over the end rules", () => {
    // After "c", z is true: the end rules would give success, but e ends the talk with failure first.
    const { steps } = run(chain, [], ["c", "e"]);
    expect(steps[1]).toMatchObject({ intent: "e", outcome: "failure", next: "n_failure", ended: true, turn: 1 });
  });

  it("follows an else to an intent that has an outcome, and applies it", () => {
    const talk: TalkRules = {
      ...chain,
      intents: chain.intents.map((intent) => (intent.id === "a" ? { ...intent, else: "f" } : intent)),
    };
    expect(step(talk, initialState([]), "a").result).toEqual({
      input: "a",
      intent: "f",
      else_applied: true,
      reply: "rf",
      outcome: "partial",
      ended: true,
      next: "n_partial",
      turn: 0,
      flags: ["x"],
    });
  });

  it("checks requires with the flags before the reply's set", () => {
    // clue sets need_found, but its requires reads the flags as they were before the input.
    expect(step(bastien, initialState([]), "clue").result).toMatchObject({ intent: OFF_TOPIC, flags: [] });
  });

  it("ends the talk with the end rules when a second not_understood uses the last turn", () => {
    const { steps, state } = run(bastien, [], ["order", "order", NOT_UNDERSTOOD, NOT_UNDERSTOOD]);
    expect(steps[2]).toMatchObject({ intent: NOT_UNDERSTOOD, turn: 2, ended: false });
    expect(steps[3]).toMatchObject({ intent: OFF_TOPIC, reply: "r_off_topic", turn: 3, outcome: "failure", ended: true });
    expect(state.ended).toBe(true);
  });

  it("turns every not_understood after the first into off_topic", () => {
    const { steps } = run(chain, [], [NOT_UNDERSTOOD, NOT_UNDERSTOOD, NOT_UNDERSTOOD]);
    expect(steps.map((s) => [s.intent, s.turn])).toEqual([
      [NOT_UNDERSTOOD, 0],
      [OFF_TOPIC, 1],
      [OFF_TOPIC, 2],
    ]);
    expect(steps[2]).toMatchObject({ ended: true, outcome: "partial" });
  });

  it("ends a one-turn talk on the first input", () => {
    const { steps } = run({ ...chain, max_turns: 1 }, ["z"], ["g"]);
    expect(steps[0]).toMatchObject({ intent: "g", turn: 1, ended: true, outcome: "success", flags: ["z"] });
  });

  it("does not apply else to the built-in off_topic", () => {
    expect(resolveIntent(bastien, [], OFF_TOPIC)).toEqual({ intent: OFF_TOPIC, else_applied: false });
  });

  it("refuses not_understood after the end, like any input", () => {
    const { state } = run(bastien, [], ["order", "order", "order"]);
    expect(() => step(bastien, state, NOT_UNDERSTOOD)).toThrow(/already ended/);
  });
});
