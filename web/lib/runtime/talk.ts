/**
 * Turn algorithm of a talk scene (PRD 11.9), as pure functions.
 *
 * Mirrored in engine/immerscore/score/talk.py. Both pass spec/talk-rules-cases.json exactly.
 *
 *   1. Get an intent: from a tap option, or from voice or text through the classifier.
 *   2. If the intent has `requires` and it is false, replace it with its `else`. Repeat.
 *   3. Play its reply. Apply `set`, then `unset`.
 *   4. If the intent has `outcome`, go to `outcomes[outcome]`.
 *   5. Otherwise count one turn, except for `not_understood`, which is allowed once per talk;
 *      a second one becomes `off_topic`.
 *   6. If turns equal `max_turns`, apply `end_rules`: the first rule whose `if` is true gives the outcome.
 *   7. Otherwise wait for the next input. Play `idle` once if it is defined.
 *
 * State is never mutated: each function returns a new state.
 */

import { evalCondition } from "./expr";
import type { Intent, Outcome, TalkNode } from "./manifest";

/** Built-in intent: something was said, but it matches no intent. Uses a turn. */
export const OFF_TOPIC = "off_topic";
/** Built-in intent: nothing usable was heard. Uses no turn, once per talk. */
export const NOT_UNDERSTOOD = "not_understood";

/** The parts of a talk node the turn algorithm reads. A full TalkNode fits. */
export interface TalkRules {
  max_turns: number;
  intents: ReadonlyArray<Pick<Intent, "id" | "reply" | "requires" | "else" | "set" | "unset" | "outcome">>;
  off_topic_reply: string;
  end_rules: TalkNode["end_rules"];
  outcomes: TalkNode["outcomes"];
}

export interface TalkState {
  /** True flags, sorted. */
  flags: string[];
  /** Turns counted so far. */
  turn: number;
  not_understood_used: boolean;
  ended: boolean;
  outcome: Outcome | null;
  idle_played: boolean;
}

/** What one input did. Same fields as the steps of spec/talk-rules-cases.json. */
export interface TalkStep {
  input: string;
  /** Effective intent after `else` replacement, or not_understood. */
  intent: string;
  else_applied: boolean;
  /** Reply id played, or "not_understood" for the not_understood clip. */
  reply: string;
  outcome: Outcome | null;
  ended: boolean;
  /** Node to go to when the talk ended, else null. */
  next: string | null;
  turn: number;
  /** True flags after the input, sorted. */
  flags: string[];
}

export interface VisibleTapOption {
  /** Index in the talk's tap_options, kept so logs name the same option in every state. */
  index: number;
  label: string;
  intent: string;
}

export class TalkError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "TalkError";
  }
}

function sortedFlags(flags: Iterable<string>): string[] {
  return [...new Set(flags)].sort();
}

/** State at the start of a talk: the story flags as they are, no turn used. */
export function initialState(flags: Iterable<string>): TalkState {
  return {
    flags: sortedFlags(flags),
    turn: 0,
    not_understood_used: false,
    ended: false,
    outcome: null,
    idle_played: false,
  };
}

/** Step 1 (tap mode): the tap options whose `if` is true, with their original index. */
export function visibleTapOptions(talk: Pick<TalkNode, "tap_options">, flags: Iterable<string>): VisibleTapOption[] {
  const trueFlags = new Set(flags);
  const visible: VisibleTapOption[] = [];
  talk.tap_options.forEach((option, index) => {
    if (evalCondition(option.if, trueFlags)) {
      visible.push({ index, label: option.label, intent: option.intent });
    }
  });
  return visible;
}

function findIntent(talk: TalkRules, id: string): TalkRules["intents"][number] {
  const intent = talk.intents.find((candidate) => candidate.id === id);
  if (intent === undefined) {
    throw new TalkError(`unknown intent '${id}'`);
  }
  return intent;
}

/**
 * Step 2: replace an intent whose `requires` is false by its `else` (off_topic by default),
 * and repeat while the replacement is also blocked. The validator forbids cycles; the loop
 * still stops after one pass over the intents so a bad manifest cannot hang the player.
 */
export function resolveIntent(
  talk: TalkRules,
  flags: Iterable<string>,
  intentId: string,
): { intent: string; else_applied: boolean } {
  const trueFlags = new Set(flags);
  let current = intentId;
  let elseApplied = false;
  for (let hops = 0; hops <= talk.intents.length; hops += 1) {
    if (current === OFF_TOPIC) {
      return { intent: current, else_applied: elseApplied };
    }
    const intent = findIntent(talk, current);
    if (evalCondition(intent.requires, trueFlags)) {
      return { intent: current, else_applied: elseApplied };
    }
    current = intent.else ?? OFF_TOPIC;
    elseApplied = true;
  }
  throw new TalkError(`'else' cycle from intent '${intentId}'`);
}

/** Step 3: `set` is applied before `unset`, so a flag in both ends false. */
export function applyFlags(flags: Iterable<string>, set: readonly string[], unset: readonly string[]): string[] {
  const next = new Set(flags);
  for (const flag of set) next.add(flag);
  for (const flag of unset) next.delete(flag);
  return sortedFlags(next);
}

/** Step 6: the first end rule whose `if` is true, or has no `if`, gives the outcome. */
export function applyEndRules(talk: Pick<TalkRules, "end_rules">, flags: Iterable<string>): Outcome {
  const trueFlags = new Set(flags);
  const rule = talk.end_rules.find((candidate) => evalCondition(candidate.if, trueFlags));
  if (rule === undefined) {
    throw new TalkError("no end rule applies: the last rule must have no 'if'");
  }
  return rule.outcome;
}

/** Step 4: the node an outcome leads to. */
export function outcomeTarget(talk: Pick<TalkRules, "outcomes">, outcome: Outcome): string {
  const target = talk.outcomes[outcome];
  if (target === undefined) {
    throw new TalkError(`no node for outcome '${outcome}'`);
  }
  return target;
}

/**
 * Apply one input to the talk. `input` is an intent id, "off_topic" or "not_understood".
 * Returns what happened (same fields as the shared vectors) and the new state.
 */
export function step(talk: TalkRules, state: TalkState, input: string): { result: TalkStep; state: TalkState } {
  if (state.ended) {
    throw new TalkError("the talk has already ended");
  }

  // Step 5, first half: the first not_understood replays the clip and uses no turn.
  if (input === NOT_UNDERSTOOD && !state.not_understood_used) {
    const next: TalkState = { ...state, not_understood_used: true };
    return {
      result: {
        input,
        intent: NOT_UNDERSTOOD,
        else_applied: false,
        reply: NOT_UNDERSTOOD,
        outcome: null,
        ended: false,
        next: null,
        turn: next.turn,
        flags: next.flags,
      },
      state: next,
    };
  }

  // Step 5, second half: a second not_understood becomes off_topic. Step 2: else replacement.
  const requested = input === NOT_UNDERSTOOD ? OFF_TOPIC : input;
  const { intent: effective, else_applied } = resolveIntent(talk, state.flags, requested);

  // Step 3: reply, then set and unset.
  let reply = talk.off_topic_reply;
  let flags = state.flags;
  let outcome: Outcome | null = null;
  if (effective !== OFF_TOPIC) {
    const intent = findIntent(talk, effective);
    reply = intent.reply;
    flags = applyFlags(flags, intent.set, intent.unset);
    outcome = intent.outcome;
  }

  // Step 4: an intent outcome ends the talk at once, without counting a turn.
  let turn = state.turn;
  if (outcome === null) {
    // Step 5: count one turn. Step 6: end rules when the turns run out.
    turn += 1;
    if (turn >= talk.max_turns) {
      outcome = applyEndRules(talk, flags);
    }
  }

  const ended = outcome !== null;
  const next: TalkState = {
    ...state,
    flags,
    turn,
    not_understood_used: state.not_understood_used || input === NOT_UNDERSTOOD,
    ended,
    outcome,
  };
  return {
    result: {
      input,
      intent: effective,
      else_applied,
      reply,
      outcome,
      ended,
      next: outcome === null ? null : outcomeTarget(talk, outcome),
      turn,
      flags,
    },
    state: next,
  };
}

/**
 * Step 7: called when nobody has spoken or tapped for `idle.after` seconds. The idle line plays
 * at most once per talk, and never once the talk has ended.
 */
export function takeIdle(talk: Pick<TalkNode, "idle">, state: TalkState): { play: boolean; state: TalkState } {
  if (talk.idle === null || state.idle_played || state.ended) {
    return { play: false, state };
  }
  return { play: true, state: { ...state, idle_played: true } };
}
