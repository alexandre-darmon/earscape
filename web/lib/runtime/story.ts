/**
 * Story runtime (PRD 14.2): takes a manifest and the listener's inputs, returns the next actions.
 *
 * Pure TypeScript with no browser or Node API, so it runs the same in the player and in tests.
 * The player plays what the actions say and calls back when a segment ends, an option is chosen,
 * or a talk input is known. Calls that do not match the current node throw a StoryError: they
 * are bugs in the caller, and failing loudly keeps the story state trustworthy.
 */

import { compileExpr, evalCondition } from "./expr";
import { END } from "./manifest";
import type { ChoiceNode, Clip, Manifest, Outcome, StoryNode, TalkNode, Variant, VariantAudio } from "./manifest";
import {
  applyFlags,
  initialState,
  NOT_UNDERSTOOD,
  OFF_TOPIC,
  step as talkStep,
  takeIdle,
  visibleTapOptions,
  type TalkState,
  type TalkStep,
  type VisibleTapOption,
} from "./talk";

export type { Outcome, Variant } from "./manifest";
export type { VisibleTapOption } from "./talk";

export interface VisibleOption {
  /** Index in the choice's options, kept so keys 1 to 3 and logs name the same option in every state. */
  index: number;
  label: string;
  to: string;
}

/**
 * Clip ids used in playClip actions:
 *   "reply:<reply_id>"  a talk reply
 *   "not_understood"    the talk's "say it again" line
 *   "thinking"          the talk's filler while the server answers (played by the UI, M5)
 *   "idle"              the talk's idle line
 *   "reprompt"          the choice's reprompt
 */
export type ClipId = `reply:${string}` | "not_understood" | "thinking" | "idle" | "reprompt";

export type Action =
  | { kind: "playSegment"; node: string }
  | { kind: "showChoice"; node: string; options: VisibleOption[] }
  | { kind: "startTalk"; node: string }
  | { kind: "playClip"; node: string; clip: ClipId }
  | { kind: "showTapOptions"; node: string; options: VisibleTapOption[] }
  | { kind: "ending"; node: string; outcome?: Outcome }
  | { kind: "end" };

export type InputSource = "tap" | "voice" | "text";

/** The last talk input, for the talk_turn event (PRD 14.8). */
export interface LastTalkStep extends TalkStep {
  node: string;
  source: InputSource;
}

export interface Snapshot {
  /** Current node id, or END once the story has ended. */
  node: string;
  /** True flags, sorted. */
  flags: string[];
  /** Turns used in the current talk scene; 0 outside a talk scene. */
  turn: number;
  /** Outcome of the last talk scene, once it has ended. */
  outcome?: Outcome;
}

export interface Debrief {
  /** The talk node the outcome comes from. */
  node: string;
  outcome: Outcome;
  text: string;
}

export class StoryError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "StoryError";
  }
}

/** Choices and talk scenes show 2 or 3 options in every reachable state (PRD 11.8, 11.9). */
const MIN_OPTIONS = 2;
const MAX_OPTIONS = 3;

export class StoryRuntime {
  readonly manifest: Manifest;
  readonly variant: Variant;

  /** Null before start(), END after the end. */
  private current: string | null = null;
  private flags = new Set<string>();
  private talk: TalkState | null = null;
  private lastScene: string | null = null;
  private lastTalk: { node: string; outcome: Outcome } | null = null;
  private lastStep: LastTalkStep | null = null;
  private waitClipPlayed = false;

  constructor(manifest: Manifest, variant: Variant) {
    if (!manifest.variants.includes(variant)) {
      throw new StoryError(`variant '${variant}' is not in the manifest`);
    }
    checkManifest(manifest);
    checkVariantAudio(manifest, variant);
    this.manifest = manifest;
    this.variant = variant;
  }

  /** Enter the start node. */
  start(): Action[] {
    if (this.current !== null) {
      throw new StoryError("the story has already started");
    }
    return this.enter(this.manifest.start);
  }

  /** The segment of the current scene finished: apply its set and unset, then take the first true transition. */
  segmentEnded(node: string): Action[] {
    const scene = this.expect("scene", node);
    this.flags = new Set(applyFlags(this.flags, scene.set, scene.unset));
    const transition = scene.next.find((candidate) => evalCondition(candidate.if, this.flags));
    if (transition === undefined) {
      throw new StoryError(`scene '${node}' has no true transition`);
    }
    return this.enter(transition.to);
  }

  /** The listener picked a visible option of the current choice, by its original index. */
  choose(optionIndex: number): Action[] {
    const choice = this.expect("choice");
    const visible = this.visibleOptions(choice);
    const option = visible.some((candidate) => candidate.index === optionIndex) ? choice.options[optionIndex] : undefined;
    if (option === undefined) {
      throw new StoryError(`option ${optionIndex} is not visible in choice '${this.current}'`);
    }
    this.flags = new Set(applyFlags(this.flags, option.set, option.unset));
    return this.enter(option.to);
  }

  /**
   * An input in the current talk scene: an intent id, "off_topic" or "not_understood".
   * Returns the clip to play, then either the tap options of the next turn or the outcome node.
   */
  talkInput(intentId: string, source: InputSource): Action[] {
    const talk = this.expect("talk");
    const node = this.current as string;
    if (this.talk === null) {
      throw new StoryError(`talk '${node}' has no state`);
    }
    const { result, state } = talkStep(talk, this.talk, intentId);
    this.talk = state;
    this.flags = new Set(state.flags);
    this.lastStep = { ...result, flags: [...result.flags], node, source };

    // By the intent, not the reply id: an author may name a reply "not_understood" (only intent ids reserve it).
    const clip: ClipId = result.intent === NOT_UNDERSTOOD ? "not_understood" : `reply:${result.reply}`;
    const actions: Action[] = [{ kind: "playClip", node, clip }];
    if (result.ended && result.outcome !== null && result.next !== null) {
      this.lastTalk = { node, outcome: result.outcome };
      actions.push(...this.enter(result.next));
    } else {
      actions.push({ kind: "showTapOptions", node, options: this.visibleTapOptions(talk) });
    }
    return actions;
  }

  /**
   * Nobody tapped or spoke for the delay of the current node (the choice's reprompt.after or the
   * talk's idle.after). Returns the reprompt or idle clip the first time, then nothing: each plays
   * at most once per visit of the node. The player owns the timer; the runtime owns the rule.
   * After the end it returns nothing, so a timer that fires late is harmless.
   */
  noInput(): Action[] {
    if (this.current === END) return [];
    const node = this.requireCurrentNode();
    const id = this.current as string;
    if (node.type === "choice") {
      if (node.reprompt === null || this.waitClipPlayed) return [];
      this.waitClipPlayed = true;
      return [{ kind: "playClip", node: id, clip: "reprompt" }];
    }
    if (node.type === "talk" && this.talk !== null) {
      const { play, state } = takeIdle(node, this.talk);
      this.talk = state;
      return play ? [{ kind: "playClip", node: id, clip: "idle" }] : [];
    }
    return [];
  }

  snapshot(): Snapshot {
    if (this.current === null) {
      throw new StoryError("the story has not started");
    }
    const inTalk = this.current !== END && own(this.manifest.nodes, this.current)?.type === "talk";
    const snapshot: Snapshot = {
      node: this.current,
      flags: [...this.flags].sort(),
      turn: inTalk && this.talk !== null ? this.talk.turn : 0,
    };
    if (this.lastTalk !== null) {
      snapshot.outcome = this.lastTalk.outcome;
    }
    return snapshot;
  }

  /** The last talk input with its effective intent, else_applied and turn, or null. */
  get lastTalkStep(): LastTalkStep | null {
    return this.lastStep;
  }

  /** The debrief text for the outcome of the last talk scene, shown after the ending (PRD 14.4). */
  debrief(): Debrief | null {
    if (this.lastTalk === null) return null;
    const talk = own(this.manifest.nodes, this.lastTalk.node);
    const text = talk?.type === "talk" ? talk.debrief[this.lastTalk.outcome] : undefined;
    return text === undefined ? null : { node: this.lastTalk.node, outcome: this.lastTalk.outcome, text };
  }

  private enter(id: string): Action[] {
    this.waitClipPlayed = false;
    if (id === END) {
      this.current = END;
      this.talk = null;
      if (this.lastScene === null) {
        throw new StoryError("END reached before any scene");
      }
      const ending: Action = this.lastTalk
        ? { kind: "ending", node: this.lastScene, outcome: this.lastTalk.outcome }
        : { kind: "ending", node: this.lastScene };
      return [ending, { kind: "end" }];
    }

    const node = own(this.manifest.nodes, id);
    if (node === undefined) {
      throw new StoryError(`unknown node '${id}'`);
    }
    this.current = id;
    switch (node.type) {
      case "scene":
        this.talk = null;
        this.lastScene = id;
        return [{ kind: "playSegment", node: id }];
      case "choice":
        this.talk = null;
        return [{ kind: "showChoice", node: id, options: this.visibleOptions(node) }];
      case "talk":
        this.talk = initialState(this.flags);
        return [
          { kind: "startTalk", node: id },
          { kind: "showTapOptions", node: id, options: this.visibleTapOptions(node) },
        ];
    }
  }

  private visibleOptions(choice: ChoiceNode): VisibleOption[] {
    const visible: VisibleOption[] = [];
    choice.options.forEach((option, index) => {
      if (evalCondition(option.if, this.flags)) {
        visible.push({ index, label: option.label, to: option.to });
      }
    });
    checkVisibleCount(visible.length, `choice '${this.current}'`);
    return visible;
  }

  private visibleTapOptions(talk: TalkNode): VisibleTapOption[] {
    const visible = visibleTapOptions(talk, this.flags);
    checkVisibleCount(visible.length, `talk '${this.current}'`);
    return visible;
  }

  private requireCurrentNode(): StoryNode {
    if (this.current === null) throw new StoryError("the story has not started");
    if (this.current === END) throw new StoryError("the story has ended");
    const node = own(this.manifest.nodes, this.current);
    if (node === undefined) throw new StoryError(`unknown node '${this.current}'`);
    return node;
  }

  private expect(type: "scene", id?: string): Extract<StoryNode, { type: "scene" }>;
  private expect(type: "choice", id?: string): ChoiceNode;
  private expect(type: "talk", id?: string): TalkNode;
  private expect(type: StoryNode["type"], id?: string): StoryNode {
    const node = this.requireCurrentNode();
    if (id !== undefined && id !== this.current) {
      throw new StoryError(`'${id}' is not the current node ('${this.current}')`);
    }
    if (node.type !== type) {
      throw new StoryError(`the current node '${this.current}' is a ${node.type}, not a ${type}`);
    }
    return node;
  }
}

/** Own property only, so ids such as "constructor" never match what every object inherits. */
function own<T>(record: Readonly<Record<string, T>>, key: string): T | undefined {
  return Object.hasOwn(record, key) ? record[key] : undefined;
}

function checkVisibleCount(count: number, where: string): void {
  if (count < MIN_OPTIONS || count > MAX_OPTIONS) {
    throw new StoryError(`${where} shows ${count} options; 2 or 3 must be visible`);
  }
}

/**
 * The clip object behind a clip id, so the player can find its text and audio for the variant.
 * Returns null when the node has no such clip (for example a choice without reprompt).
 */
export function resolveClip(manifest: Manifest, nodeId: string, clip: ClipId): Clip | null {
  const node = own(manifest.nodes, nodeId);
  if (node === undefined) return null;
  if (node.type === "choice") {
    return clip === "reprompt" && node.reprompt !== null ? { text: node.reprompt.text, audio: node.reprompt.audio } : null;
  }
  if (node.type !== "talk") return null;
  if (clip.startsWith("reply:")) return own(node.replies, clip.slice("reply:".length)) ?? null;
  if (clip === "thinking") return node.thinking;
  if (clip === "not_understood") return node.not_understood;
  if (clip === "idle") return node.idle === null ? null : { text: node.idle.text, audio: node.idle.audio };
  return null;
}

/**
 * Check what the runtime relies on before the story starts, so a bad manifest fails at load
 * time and not in the middle of a session: every expression parses and reads declared flags,
 * every target exists, every reply and else intent exists, every outcome a talk can give has a
 * node, and no chain of else loops. The engine validator checks more.
 */
export function checkManifest(manifest: Manifest): void {
  const problems: string[] = [];
  const isTarget = (id: string): boolean => id === END || own(manifest.nodes, id) !== undefined;
  const checkExpr = (where: string, source: string | null): void => {
    if (source === null) return;
    try {
      compileExpr(source, manifest.flags);
    } catch (error) {
      problems.push(`${where}: ${(error as Error).message} in '${source}'`);
    }
  };

  if (own(manifest.nodes, manifest.start) === undefined) {
    problems.push(`start node '${manifest.start}' does not exist`);
  }

  for (const [id, node] of Object.entries(manifest.nodes)) {
    if (node.type === "scene") {
      node.next.forEach((transition, i) => {
        checkExpr(`${id} next[${i}]`, transition.if);
        if (!isTarget(transition.to)) problems.push(`${id}: unknown target '${transition.to}'`);
      });
    } else if (node.type === "choice") {
      node.options.forEach((option, i) => {
        checkExpr(`${id} options[${i}]`, option.if);
        if (!isTarget(option.to)) problems.push(`${id}: unknown target '${option.to}'`);
      });
    } else {
      const intentIds = new Set(node.intents.map((intent) => intent.id));
      if (own(node.replies, node.off_topic_reply) === undefined) {
        problems.push(`${id}: unknown off_topic_reply '${node.off_topic_reply}'`);
      }
      for (const intent of node.intents) {
        checkExpr(`${id} intent ${intent.id}`, intent.requires);
        if (own(node.replies, intent.reply) === undefined) problems.push(`${id}: unknown reply '${intent.reply}'`);
        if (intent.else !== null && intent.else !== OFF_TOPIC && !intentIds.has(intent.else)) {
          problems.push(`${id}: unknown else intent '${intent.else}'`);
        }
      }
      node.end_rules.forEach((rule, i) => checkExpr(`${id} end_rules[${i}]`, rule.if));
      node.tap_options.forEach((option, i) => {
        checkExpr(`${id} tap_options[${i}]`, option.if);
        if (option.intent !== OFF_TOPIC && !intentIds.has(option.intent)) {
          problems.push(`${id}: tap option ${i} has unknown intent '${option.intent}'`);
        }
      });
      for (const target of Object.values(node.outcomes)) {
        if (!isTarget(target)) problems.push(`${id}: unknown outcome node '${target}'`);
      }
      const given = new Set<Outcome>(node.end_rules.map((rule) => rule.outcome));
      for (const intent of node.intents) if (intent.outcome !== null) given.add(intent.outcome);
      for (const outcome of given) {
        if (node.outcomes[outcome] === undefined) problems.push(`${id}: outcome '${outcome}' has no node in outcomes`);
      }
      const cycleStart = elseCycle(node);
      if (cycleStart !== null) problems.push(`${id}: 'else' cycle from intent '${cycleStart}'`);
    }
  }

  if (problems.length > 0) {
    throw new StoryError(`invalid manifest: ${problems.join("; ")}`);
  }
}

/**
 * The first intent whose chain of `else` comes back to an intent already seen, or null. Only
 * intents with `requires` can be replaced, so the chain stops at one without it.
 */
function elseCycle(talk: TalkNode): string | null {
  for (const start of talk.intents) {
    const seen = new Set<string>();
    let current: TalkNode["intents"][number] | undefined = start;
    while (current !== undefined && current.requires !== null) {
      if (seen.has(current.id)) return start.id;
      seen.add(current.id);
      const elseId: string = current.else ?? OFF_TOPIC;
      current = talk.intents.find((intent) => intent.id === elseId);
    }
  }
  return null;
}

/**
 * Check that every segment and clip the listener can hear exists in the chosen variant, so a
 * missing file fails when the story loads and not when the player reaches it. Loops and beds are
 * not checked: they are optional in the contract.
 */
export function checkVariantAudio(manifest: Manifest, variant: Variant): void {
  const missing: string[] = [];
  const need = (where: string, audio: VariantAudio): void => {
    if (audio[variant] === undefined) missing.push(`${where}: no ${variant} audio`);
  };
  for (const [id, node] of Object.entries(manifest.nodes)) {
    if (node.type === "scene") {
      need(id, node.audio);
    } else if (node.type === "choice") {
      if (node.reprompt !== null) need(`${id} reprompt`, node.reprompt.audio);
    } else {
      for (const [replyId, reply] of Object.entries(node.replies)) need(`${id} reply ${replyId}`, reply.audio);
      need(`${id} thinking`, node.thinking.audio);
      need(`${id} not_understood`, node.not_understood.audio);
      if (node.idle !== null) need(`${id} idle`, node.idle.audio);
    }
  }
  if (missing.length > 0) {
    throw new StoryError(`invalid manifest for the ${variant} variant: ${missing.join("; ")}`);
  }
}
