/**
 * Rules applied around the classifier of talk scenes (PRD 15.1 step 2 and 15.3). Pure functions.
 *
 *   countWords       the "fewer than 2 words" rule, for transcripts and typed text
 *   normalizeText    case, accents and punctuation removed, to look for the quote in the transcript
 *   applyGuards      the guards of PRD 15.3 on the classifier's JSON answer
 */

import type { TalkGuard } from "../server/contract";

/** The built-in intent for "something was said, but it matches no intent" (PRD 15.4). */
export const OFF_TOPIC = "off_topic";
/** The built-in intent for "nothing usable was heard" (PRD 15.4). */
export const NOT_UNDERSTOOD = "not_understood";
/** Fewer words than this give not_understood (PRD 15.1 step 2). */
export const MIN_WORDS = 2;
/** A confidence below this gives off_topic (PRD 15.3). */
export const MIN_CONFIDENCE = 0.5;
/** Longest quote kept in the answer, in characters. */
const MAX_QUOTE_CHARS = 500;

/**
 * Number of words: pieces separated by spaces that hold at least one letter or digit.
 * "Pourquoi ?" is 1 word, "C'est vrai" 2, "Ouvre-la !" 1.
 */
export function countWords(text: string): number {
  return text.split(/\s+/u).filter((piece) => /[\p{L}\p{N}]/u.test(piece)).length;
}

/**
 * Lowercase, without accents, with every character that is not a letter or a digit replaced by a
 * space, and single spaces. "Ça, c'est NON !" becomes "ca c est non".
 */
export function normalizeText(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

/**
 * True when the quote appears in the transcript as whole words, after normalization. An empty
 * quote is not found: it justifies nothing.
 */
export function quoteFound(quote: string, transcript: string): boolean {
  const needle = normalizeText(quote);
  if (needle === "") return false;
  return ` ${normalizeText(transcript)} `.includes(` ${needle} `);
}

/** The classifier's answer as it parsed from JSON. Every field may be missing or of the wrong type. */
export interface ClassifierAnswer {
  intent?: unknown;
  confidence?: unknown;
  quote?: unknown;
}

export interface GuardedAnswer {
  intent: string;
  confidence: number;
  quote: string;
  /** The guards that changed the answer, in the order they ran. */
  guards: TalkGuard[];
}

/** A number from 0 to 1. Text such as "0.8" is read as a number; anything else is 0. */
function readConfidence(value: unknown): number {
  const number = typeof value === "number" ? value : typeof value === "string" && value.trim() !== "" ? Number(value) : NaN;
  if (!Number.isFinite(number)) return 0;
  return Math.min(1, Math.max(0, number));
}

/**
 * The guards of PRD 15.3, in order:
 *   1. an intent that is not in the list (`intentIds` or off_topic) becomes off_topic;
 *   2. a quote not found in the transcript (case, accents and punctuation normalized) halves the confidence;
 *   3. a confidence below 0.5 becomes off_topic.
 * The caller handles a missing or unreadable answer (a provider error, so a fallback).
 */
export function applyGuards(answer: ClassifierAnswer, intentIds: readonly string[], transcript: string): GuardedAnswer {
  const guards: TalkGuard[] = [];
  const raw = typeof answer.intent === "string" ? answer.intent.trim() : "";
  let intent = raw;
  if (raw !== OFF_TOPIC && !intentIds.includes(raw)) {
    intent = OFF_TOPIC;
    guards.push("unknown_intent");
  }

  const quote = typeof answer.quote === "string" ? answer.quote.trim().slice(0, MAX_QUOTE_CHARS) : "";
  let confidence = readConfidence(answer.confidence);
  if (!quoteFound(quote, transcript)) {
    confidence /= 2;
    guards.push("quote_not_found");
  }

  if (confidence < MIN_CONFIDENCE && intent !== OFF_TOPIC) {
    intent = OFF_TOPIC;
    guards.push("low_confidence");
  }
  return { intent, confidence, quote, guards };
}
