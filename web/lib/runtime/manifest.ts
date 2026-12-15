/**
 * Types of manifest.json, the file the engine writes and the player reads (PRD 13.7).
 *
 * They mirror spec/manifest.schema.json field by field. The schema is the contract: when it
 * changes, change these types in the same pull request. tests/manifest.test.ts checks a fixture
 * against both the types (at compile time) and the schema (with ajv).
 */

export type Variant = "plain" | "rich";
export type Outcome = "success" | "partial" | "failure";

/** Reserved transition target: the story ends (PRD 11.3). */
export const END = "END";

/** Story flags and node ids follow these patterns in the schema. */
export type FlagName = string;
export type NodeId = string;
/** Cast name, pattern ^[A-Z][A-Z0-9_]*$ */
export type CastName = string;
/** Expression of PRD 11.10, or null for always true. */
export type Condition = string | null;

export interface AudioRef {
  /** File name relative to the manifest, with a content hash. */
  src: string;
  /** Seconds, greater than 0. */
  duration: number;
}

/** One entry per rendered variant (at least one). */
export interface VariantAudio {
  plain?: AudioRef;
  rich?: AudioRef;
}

/** Loops exist only in the rich variant (PRD 13.5.5). */
export interface RichOnlyAudio {
  rich: AudioRef;
}

export interface Caption {
  /** Start time in seconds from the start of the segment. */
  t: number;
  /** Duration in seconds. */
  d: number;
  who: CastName;
  text: string;
}

/** A pre-rendered spoken clip played over the loop: reply, filler, reprompt. */
export interface Clip {
  text: string;
  audio: VariantAudio;
}

export interface Transition {
  /** Node id or END. */
  to: NodeId;
  if: Condition;
}

export interface SceneNode {
  type: "scene";
  audio: VariantAudio;
  /** Present when the scene is followed by a choice or a talk node and the rich variant is rendered. */
  loop?: RichOnlyAudio;
  captions: {
    plain?: Caption[];
    rich?: Caption[];
  };
  set: FlagName[];
  unset: FlagName[];
  next: Transition[];
}

export interface Reprompt {
  /** Seconds without a tap before the reprompt plays. */
  after: number;
  who: CastName;
  text: string;
  audio: VariantAudio;
}

export interface ChoiceOption {
  /** At most 60 characters. */
  label: string;
  to: NodeId;
  set: FlagName[];
  unset: FlagName[];
  if: Condition;
}

export interface ChoiceNode {
  type: "choice";
  prompt: string;
  /** The loop of the preceding scene. */
  bed?: RichOnlyAudio;
  reprompt: Reprompt | null;
  options: ChoiceOption[];
}

export interface Intent {
  id: string;
  description: string;
  examples: string[];
  reply: string;
  requires: Condition;
  /** Intent id used when requires is false. Null when requires is null. */
  else: string | null;
  set: FlagName[];
  unset: FlagName[];
  outcome: Outcome | null;
  critical: boolean;
}

export interface IdleClip {
  text: string;
  /** Seconds without input before the idle line plays. */
  after: number;
  audio: VariantAudio;
}

export interface EndRule {
  if: Condition;
  outcome: Outcome;
}

export interface TapOption {
  label: string;
  intent: string;
  if: Condition;
}

export interface TalkNode {
  type: "talk";
  character: CastName;
  goal: string;
  /** Visible to anyone who opens the manifest. Acceptable for tests (PRD 21, Q7). */
  hidden_need: string;
  /** 1 to 5. */
  max_turns: number;
  /** The loop of the preceding scene. */
  bed?: RichOnlyAudio;
  intents: Intent[];
  replies: Record<string, Clip>;
  off_topic_reply: string;
  thinking: Clip;
  not_understood: Clip;
  idle: IdleClip | null;
  end_rules: EndRule[];
  outcomes: Partial<Record<Outcome, NodeId>>;
  tap_options: TapOption[];
  /** At most 200 characters each. */
  debrief: Partial<Record<Outcome, string>>;
}

export type StoryNode = SceneNode | ChoiceNode | TalkNode;

export interface StoryInfo {
  id: string;
  title: string;
  lang: string;
  version: string;
  /** ISO 8601 date-time. */
  rendered_at: string;
}

export interface CastMember {
  display: string;
}

export interface LicenseEntry {
  /** Asset key: 16 hex characters. */
  asset: string;
  kind: string;
  /** generated:<engine>, file:<path> or library:<file> */
  source: string;
  license: string;
}

export interface Manifest {
  schema: "earscape.manifest/1";
  story: StoryInfo;
  start: NodeId;
  flags: FlagName[];
  variants: Variant[];
  /** Display names, for captions. */
  cast: Record<CastName, CastMember>;
  nodes: Record<NodeId, StoryNode>;
  licenses: LicenseEntry[];
}
