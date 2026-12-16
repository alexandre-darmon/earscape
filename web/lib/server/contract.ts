/**
 * API contract between the player and the server (PRD 14.5, 14.7, 14.8).
 *
 * Pure TypeScript with no Node, browser or database import, so the player may import the types and
 * constants from here. Every route validates its body with the parse functions below; a body that
 * does not match gets a 400 with the first problem found.
 *
 * Headers on every call: `x-earscape-token` (the token of the test link), and `x-earscape-session`
 * (the id returned by POST /api/session) on every route but /api/session.
 *
 * Bodies:
 *   POST /api/session  { platform: "ios" | "android" | "desktop" }  -> 201 { session_id, ab_order }
 *   POST /api/events   { events: EventInput[] } (1 to 100)          -> 204
 *   POST /api/survey   { answers: SurveyAnswerInput[] } (1 to 20)   -> 204
 *   POST /api/signup   { email }                                    -> 204
 * Errors: { error: "<code>", message: "<detail>" } with 400, 401, 403, 413 or 500.
 *
 * Ids in events use the formats of the partition and the manifest: node ids in kebab-case
 * (`end-success`), intent ids in snake_case (`open_question`). Before these checks, lib/server/http.ts
 * refuses any text with U+0000 or half of a surrogate pair, and nesting deeper than 20 levels.
 *
 * Send events with `fetch(..., { keepalive: true })` when the page is hidden: `sendBeacon` cannot
 * set the token header.
 */

export const PLATFORMS = ["ios", "android", "desktop"] as const;
export type Platform = (typeof PLATFORMS)[number];

/** plain-rich: Version 1 is plain. rich-plain: Version 1 is rich (PRD 14.5). */
export const AB_ORDERS = ["plain-rich", "rich-plain"] as const;
export type AbOrder = (typeof AB_ORDERS)[number];

export const VARIANTS = ["plain", "rich"] as const;
export type Variant = (typeof VARIANTS)[number];

export const HEADPHONE_RESULTS = ["pass", "fail", "retry_pass"] as const;
export type HeadphoneResult = (typeof HEADPHONE_RESULTS)[number];

export const OUTCOMES = ["success", "partial", "failure"] as const;
export const TALK_MODES = ["tap", "voice", "text"] as const;

/** Event types the player may send (PRD 14.8). */
export const CLIENT_EVENT_TYPES = [
  "session_start",
  "headphone_check",
  "consent",
  "version_start",
  "segment_start",
  "segment_end",
  "choice_shown",
  "choice_made",
  "reprompt_played",
  "talk_start",
  "talk_turn",
  "talk_fallback",
  "talk_outcome",
  "version_end",
  "pause",
  "resume",
  "error",
] as const;

/** Event types only the server writes: `talk_call` logs each /api/talk call (M5). */
export const SERVER_EVENT_TYPES = ["talk_call"] as const;

export const EVENT_TYPES = [...CLIENT_EVENT_TYPES, ...SERVER_EVENT_TYPES] as const;
export type EventType = (typeof EVENT_TYPES)[number];

export const MAX_EVENTS_PER_BATCH = 100;
/** Size of one event's `data` as JSON, in characters. */
export const MAX_EVENT_DATA_CHARS = 2000;
export const MAX_NODE_CHARS = 100;
export const MAX_FREE_TEXT_CHARS = 2000;
export const MAX_EMAIL_CHARS = 254;
export const MAX_ANSWERS_PER_SURVEY = 20;

/** One event as the player sends it. `t_client` is milliseconds since the Unix epoch. */
export interface EventInput {
  t_client: number;
  type: EventType;
  variant: Variant | null;
  node: string | null;
  data: Record<string, unknown>;
}

/**
 * Survey questions of PRD 14.5. Q7 (the email) goes to /api/signup, never to the survey table.
 * q1 and q2 are asked after each version (variant set); q3 to q6 and q8 at the end (variant null).
 */
export const SURVEY_QUESTIONS = ["q1", "q2", "q3", "q4", "q5", "q6", "q8"] as const;
export type SurveyQuestion = (typeof SURVEY_QUESTIONS)[number];

export const PREFERENCES = ["version_1", "version_2", "none"] as const;
export type Preference = (typeof PREFERENCES)[number];
export const PLACES = ["chez_moi", "transports", "dehors", "autre"] as const;
export const DEVICES = ["casque", "ecouteurs", "haut_parleur"] as const;

/**
 * One answer as the player sends it. `answer` is an integer 1 to 5 for q1, q2, q4 and q8; one of
 * PREFERENCES for q3; free text for q5; `{ place?, device? }` for q6 (at least one of the two).
 */
export interface SurveyAnswerInput {
  variant: Variant | null;
  question: SurveyQuestion;
  answer: unknown;
}

/** An answer ready to store: the answer is text (q6 is compact JSON). */
export interface SurveyAnswer {
  variant: Variant | null;
  question: SurveyQuestion;
  answer: string;
}

export type Parsed<T> = { ok: true; value: T } | { ok: false; error: string };

const ok = <T>(value: T): Parsed<T> => ({ ok: true, value });
const fail = <T>(error: string): Parsed<T> => ({ ok: false, error });

/** Sessions of testers whose label starts with EVAL are dry runs: left out of the report and the A/B count. */
export function isEvalTester(tester: string): boolean {
  return /^eval/i.test(tester);
}

/** Version 1 and Version 2 of an order. */
export function variantsOf(order: AbOrder): [Variant, Variant] {
  return order === "plain-rich" ? ["plain", "rich"] : ["rich", "plain"];
}

/** The order for a count (of testers, or of EVAL sessions; see lib/server/db.ts): even plain-rich, odd rich-plain. */
export function abOrderForCount(count: number): AbOrder {
  return count % 2 === 0 ? "plain-rich" : "rich-plain";
}

export function isOneOf<T extends string>(values: readonly T[], value: unknown): value is T {
  return typeof value === "string" && (values as readonly string[]).includes(value);
}

export function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function isUuid(value: string): boolean {
  return UUID.test(value);
}

/** Node ids are kebab-case (PRD 11.3), intent ids snake_case (PRD 11.9), as in the manifest schema. */
const NODE_ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const INTENT_ID = /^[a-z][a-z0-9_]*$/;
/** A short error code such as decode_failed or NotAllowedError. The free detail goes in data.message. */
const ERROR_CODE = /^[A-Za-z0-9_.:-]{1,64}$/;

export function isNodeId(value: unknown): value is string {
  return typeof value === "string" && value.length <= MAX_NODE_CHARS && NODE_ID.test(value);
}

export function isIntentId(value: unknown): value is string {
  return typeof value === "string" && value.length <= MAX_NODE_CHARS && INTENT_ID.test(value);
}

// ---------------------------------------------------------------------------------------------
// POST /api/session
// ---------------------------------------------------------------------------------------------

export interface SessionBody {
  platform: Platform;
  /** Only read in development (PRD 14.5: the server alternates the order). */
  ab_order?: AbOrder;
}

export function parseSessionBody(body: unknown, options: { allowAbOrder: boolean }): Parsed<SessionBody> {
  if (!isPlainObject(body)) return fail("body must be a JSON object");
  if (!isOneOf(PLATFORMS, body.platform)) return fail("platform must be ios, android or desktop");
  const result: SessionBody = { platform: body.platform };
  if (options.allowAbOrder && body.ab_order !== undefined && body.ab_order !== null) {
    if (!isOneOf(AB_ORDERS, body.ab_order)) return fail("ab_order must be plain-rich or rich-plain");
    result.ab_order = body.ab_order;
  }
  return ok(result);
}

// ---------------------------------------------------------------------------------------------
// POST /api/events
// ---------------------------------------------------------------------------------------------

/** Plausible client clock: 2020-01-01 to 2100-01-01. */
const MIN_T_CLIENT = Date.UTC(2020, 0, 1);
const MAX_T_CLIENT = Date.UTC(2100, 0, 1);

/** Events that happen inside a version: they need the variant being played. */
const NEEDS_VARIANT = new Set<string>([
  "version_start",
  "version_end",
  "segment_start",
  "segment_end",
  "choice_shown",
  "choice_made",
  "reprompt_played",
  "talk_start",
  "talk_turn",
  "talk_fallback",
  "talk_outcome",
]);

/** Events about one node: they need its id. */
const NEEDS_NODE = new Set<string>([
  "segment_start",
  "segment_end",
  "choice_shown",
  "choice_made",
  "reprompt_played",
  "talk_start",
  "talk_turn",
  "talk_fallback",
  "talk_outcome",
]);

const isCount = (value: unknown): boolean => typeof value === "number" && Number.isInteger(value) && value >= 0;
const isDuration = (value: unknown): boolean => typeof value === "number" && Number.isFinite(value) && value >= 0;
const isOptional = (value: unknown, check: (value: unknown) => boolean): boolean =>
  value === undefined || value === null || check(value);
const isConfidence = (value: unknown): boolean => typeof value === "number" && value >= 0 && value <= 1;

/**
 * Fields the report and the session table read. Other fields of `data` are free (within the size
 * limit). Returns the problem, or null when the data is fine.
 */
function checkEventData(type: string, data: Record<string, unknown>): string | null {
  switch (type) {
    case "headphone_check":
      return isOneOf(HEADPHONE_RESULTS, data.result) ? null : "data.result must be pass, fail or retry_pass";
    case "consent":
      return typeof data.transcripts === "boolean" ? null : "data.transcripts must be true or false";
    case "choice_made":
      if (!isCount(data.option)) return "data.option must be the index of the option (integer, 0 or more)";
      if (!isDuration(data.decision_ms)) return "data.decision_ms must be a number of milliseconds";
      return isOptional(data.to, isNodeId) ? null : "data.to must be the node id the option leads to";
    case "talk_turn":
      if (!isOneOf(TALK_MODES, data.mode)) return "data.mode must be tap, voice or text";
      if (!isIntentId(data.intent)) return "data.intent must be an intent id (snake_case)";
      if (typeof data.else_applied !== "boolean") return "data.else_applied must be true or false";
      if (!isOptional(data.confidence, isConfidence)) return "data.confidence must be a number from 0 to 1, or null";
      return isOptional(data.latency_ms, isDuration) ? null : "data.latency_ms must be a number of milliseconds or null";
    case "talk_outcome":
      return isOneOf(OUTCOMES, data.outcome) ? null : "data.outcome must be success, partial or failure";
    case "version_end":
      return isNodeId(data.ending) ? null : "data.ending must be the id of the ending node";
    case "error":
      return typeof data.code === "string" && ERROR_CODE.test(data.code)
        ? null
        : "data.code must be a short error code (letters, digits, _ . : -, at most 64)";
    default:
      return null;
  }
}

function parseEvent(raw: unknown, index: number): Parsed<EventInput> {
  const where = `events[${index}]`;
  if (!isPlainObject(raw)) return fail(`${where} must be an object`);
  const { t_client, type, variant = null, node = null, data = {} } = raw;

  if (typeof t_client !== "number" || !Number.isFinite(t_client) || t_client < MIN_T_CLIENT || t_client > MAX_T_CLIENT) {
    return fail(`${where}.t_client must be milliseconds since 1970 (Date.now())`);
  }
  if (isOneOf(SERVER_EVENT_TYPES, type)) return fail(`${where}.type '${type}' is written by the server only`);
  if (!isOneOf(CLIENT_EVENT_TYPES, type)) return fail(`${where}.type is not an event type of PRD 14.8`);
  if (variant !== null && !isOneOf(VARIANTS, variant)) return fail(`${where}.variant must be plain, rich or null`);
  if (variant === null && NEEDS_VARIANT.has(type)) return fail(`${where}.variant is required for ${type}`);
  if (node !== null && !isNodeId(node)) return fail(`${where}.node must be a node id (kebab-case) or null`);
  if (node === null && NEEDS_NODE.has(type)) return fail(`${where}.node is required for ${type}`);
  if (!isPlainObject(data)) return fail(`${where}.data must be an object`);
  if (JSON.stringify(data).length > MAX_EVENT_DATA_CHARS) {
    return fail(`${where}.data is longer than ${MAX_EVENT_DATA_CHARS} characters`);
  }
  const problem = checkEventData(type, data);
  if (problem !== null) return fail(`${where}.${problem}`);

  return ok({ t_client, type, variant: variant as Variant | null, node: node as string | null, data });
}

export function parseEventsBody(body: unknown): Parsed<EventInput[]> {
  if (!isPlainObject(body) || !Array.isArray(body.events)) return fail("body must be { events: [...] }");
  const { events } = body;
  if (events.length === 0) return fail("events is empty");
  if (events.length > MAX_EVENTS_PER_BATCH) return fail(`at most ${MAX_EVENTS_PER_BATCH} events per batch`);
  const parsed: EventInput[] = [];
  for (const [index, raw] of events.entries()) {
    const event = parseEvent(raw, index);
    if (!event.ok) return event;
    parsed.push(event.value);
  }
  return ok(parsed);
}

// ---------------------------------------------------------------------------------------------
// POST /api/survey
// ---------------------------------------------------------------------------------------------

const isScale = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 5;

/** Validate one answer. Returns the stored form, null to skip it (blank free text), or a problem. */
function parseAnswer(raw: unknown, index: number): Parsed<SurveyAnswer | null> {
  const where = `answers[${index}]`;
  if (!isPlainObject(raw)) return fail(`${where} must be an object`);
  const { question, answer } = raw;
  const rawVariant = raw.variant ?? null;
  if (question === "q7") return fail(`${where}: the email (Q7) goes to /api/signup`);
  if (!isOneOf(SURVEY_QUESTIONS, question)) return fail(`${where}.question must be one of ${SURVEY_QUESTIONS.join(", ")}`);
  if (rawVariant !== null && !isOneOf(VARIANTS, rawVariant)) return fail(`${where}.variant must be plain, rich or null`);
  const variant = rawVariant as Variant | null;

  const perVersion = question === "q1" || question === "q2";
  if (perVersion && variant === null) return fail(`${where}: ${question} is asked after each version, variant is required`);
  if (!perVersion && variant !== null) return fail(`${where}: ${question} is a final question, variant must be null`);

  switch (question) {
    case "q1":
    case "q2":
    case "q4":
    case "q8":
      if (!isScale(answer)) return fail(`${where}.answer must be an integer from 1 to 5`);
      return ok({ variant, question, answer: String(answer) });
    case "q3":
      if (!isOneOf(PREFERENCES, answer)) return fail(`${where}.answer must be version_1, version_2 or none`);
      return ok({ variant, question, answer });
    case "q5": {
      if (typeof answer !== "string") return fail(`${where}.answer must be text`);
      const text = answer.trim();
      if (text.length > MAX_FREE_TEXT_CHARS) return fail(`${where}.answer is longer than ${MAX_FREE_TEXT_CHARS} characters`);
      return ok(text === "" ? null : { variant, question, answer: text });
    }
    case "q6": {
      if (!isPlainObject(answer)) return fail(`${where}.answer must be { place, device }`);
      const place = answer.place ?? null;
      const device = answer.device ?? null;
      if (place !== null && !isOneOf(PLACES, place)) return fail(`${where}.answer.place must be one of ${PLACES.join(", ")}`);
      if (device !== null && !isOneOf(DEVICES, device)) {
        return fail(`${where}.answer.device must be one of ${DEVICES.join(", ")}`);
      }
      if (place === null && device === null) return fail(`${where}.answer needs a place or a device`);
      return ok({ variant, question, answer: JSON.stringify({ place, device }) });
    }
  }
}

export function parseSurveyBody(body: unknown): Parsed<SurveyAnswer[]> {
  if (!isPlainObject(body) || !Array.isArray(body.answers)) return fail("body must be { answers: [...] }");
  const { answers } = body;
  if (answers.length === 0) return fail("answers is empty");
  if (answers.length > MAX_ANSWERS_PER_SURVEY) return fail(`at most ${MAX_ANSWERS_PER_SURVEY} answers per call`);

  const parsed: SurveyAnswer[] = [];
  const seen = new Set<string>();
  for (const [index, raw] of answers.entries()) {
    const answer = parseAnswer(raw, index);
    if (!answer.ok) return fail(answer.error);
    if (answer.value === null) continue;
    const key = `${answer.value.variant ?? "final"}:${answer.value.question}`;
    if (seen.has(key)) return fail(`answers[${index}] repeats ${answer.value.question}`);
    seen.add(key);
    parsed.push(answer.value);
  }

  const q3 = parsed.find((answer) => answer.question === "q3");
  if (q3?.answer === "none" && parsed.some((answer) => answer.question === "q4")) {
    return fail("q4 is not asked when q3 is none");
  }
  return ok(parsed);
}

// ---------------------------------------------------------------------------------------------
// POST /api/signup
// ---------------------------------------------------------------------------------------------

/** A simple shape check: something@something.tld, no spaces. The real check is the email we send. */
const EMAIL = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/;

export function parseSignupBody(body: unknown): Parsed<{ email: string }> {
  if (!isPlainObject(body) || typeof body.email !== "string") return fail("body must be { email }");
  const email = body.email.trim().toLowerCase();
  if (email.length > MAX_EMAIL_CHARS) return fail(`email is longer than ${MAX_EMAIL_CHARS} characters`);
  if (!EMAIL.test(email)) return fail("email is not a valid address");
  return ok({ email });
}

// ---------------------------------------------------------------------------------------------
// POST /api/talk (M5, PRD 14.6, 14.7, 15)
// ---------------------------------------------------------------------------------------------
//
// One talk input (voice or typed text) mapped to an intent of the talk node. The server only
// classifies: the player applies the turn algorithm (lib/runtime/talk.ts), `requires` and `else`
// included. The talk definition (intents, replies, character, hidden need) comes from the published
// manifest on the server, never from the request.
//
// Request: multipart form data (FormData), with the usual headers x-earscape-token and
// x-earscape-session. Do not set Content-Type yourself: fetch adds the multipart boundary.
//   meta   JSON text of TalkMeta (required)
//   audio  a WAV file: PCM 16-bit, 16,000 Hz, mono, at most 25 seconds (voice input)
//   text   what the listener typed, at most 500 characters (text input)
// Exactly one of `audio` and `text`. The whole body is at most TALK_MAX_BODY_BYTES.
//
//   const form = new FormData();
//   form.set("meta", JSON.stringify(meta));
//   form.set("audio", new Blob([wavBytes], { type: "audio/wav" }), "speech.wav");   // or form.set("text", typed)
//   const response = await fetch("/api/talk", { method: "POST", headers: { "x-earscape-token": token, "x-earscape-session": sessionId }, body: form });
//
// Answers:
//   200 TalkResponse. When `fallback` is true, `intent` is null: show the tap options for this turn
//       and log `talk_fallback` (PRD 14.6). Otherwise pass `intent` to StoryRuntime.talkInput with
//       mode "voice" or "text"; it may be "not_understood" or "off_topic".
//   400 invalid_body       the form, the meta or the audio does not match this contract, or the node
//                          is not a talk node of the published story
//   401 invalid_token, 403 invalid_session, 413 body_too_large (as on every route)
//   429 rate_limited       TalkRateLimitError: 30 calls per session, 6 per minute (Retry-After header
//                          for the minute limit). Testers whose label starts with EVAL are exempt.
//   503 story_unavailable  the server could not load the published manifest
//   500 server_error
// The player treats every answer but a 200 without `fallback` as a fallback (PRD 14.6), and gives
// up after 6 seconds on its side.

/** Typed text, in characters (after trimming). */
export const TALK_MAX_TEXT_CHARS = 500;
/** Voice input: WAV, PCM 16-bit, mono, at this sample rate. */
export const TALK_AUDIO_SAMPLE_RATE = 16_000;
export const TALK_MAX_AUDIO_SECONDS = 25;
/** Whole multipart body: 25 s of audio is 800,044 bytes, plus the meta. */
export const TALK_MAX_BODY_BYTES = 1_000_000;
/** Length of the meta field, in characters. */
export const TALK_MAX_META_CHARS = 16_000;
export const TALK_MAX_HISTORY = 10;
/** One previous input in the history (a transcript can be longer than a typed text). */
export const TALK_MAX_HISTORY_INPUT_CHARS = 1000;
/** Rate limits of PRD 14.7, counted per session. */
export const TALK_CALLS_PER_SESSION = 30;
export const TALK_CALLS_PER_MINUTE = 6;

/** One earlier input of this talk and what the character answered. */
export interface TalkHistoryItem {
  /** What the listener said (the transcript the server returned), typed, or the label of the tap option. */
  input: string;
  /**
   * The reply id played (TalkStep.reply of lib/runtime/talk.ts), or "not_understood" for the built-in
   * not_understood line. A reply the author named "not_understood" wins (lib/talk/prompt.ts replyText).
   */
  reply: string;
}

/** The `meta` field of POST /api/talk. */
export interface TalkMeta {
  /** STORY_ID of the story being played. */
  story_id: string;
  /** Id of the talk node, for example "bastien". */
  node: string;
  /** Turns already counted in this talk (StoryRuntime.snapshot().turn), from 0 to max_turns - 1. */
  turn: number;
  /** Flags that are true now (StoryRuntime.snapshot().flags). */
  flags: string[];
  /** Earlier inputs of this talk, oldest first, at most TALK_MAX_HISTORY. */
  history: TalkHistoryItem[];
}

/**
 * Why the answer is not a plain classification.
 *   too_short       intent not_understood: fewer than 2 words (or under 0.25 s of audio)
 *   stt_failed      intent not_understood: the transcription failed or took more than 8 s
 *   not_configured  fallback: an API key or a model id is missing on the server
 *   llm_failed      fallback: the classifier failed, took more than 6 s, or answered something unreadable
 */
export const TALK_REASONS = ["too_short", "stt_failed", "not_configured", "llm_failed"] as const;
export type TalkReason = (typeof TALK_REASONS)[number];

/** Guards of PRD 15.3 that changed the classifier's answer. */
export const TALK_GUARDS = ["unknown_intent", "quote_not_found", "low_confidence"] as const;
export type TalkGuard = (typeof TALK_GUARDS)[number];

/** Classifier tokens of one call, for the cost estimate of the talk eval (PRD 16.2). */
export interface TalkUsage {
  model: string;
  prompt_tokens: number;
  completion_tokens: number;
}

/** The 200 answer of POST /api/talk (PRD 14.7). */
export interface TalkResponse {
  /** What was understood: the transcription, or the typed text. Empty when nothing was transcribed. */
  transcript: string;
  /** An intent id of the talk, "off_topic" or "not_understood". Null only when `fallback` is true. */
  intent: string | null;
  /** 0 to 1, after the guards. 0 for not_understood and fallback. */
  confidence: number;
  /** The listener's words that justify the intent, as the classifier quoted them. */
  quote: string;
  /**
   * Milliseconds on the server: the transcription, the classifier, and the whole request until the
   * answer was known (the last database writes excluded). `stt` is null when nothing was sent to the
   * transcription API (text input), `llm` when the classifier was not called.
   */
  latency_ms: { stt: number | null; llm: number | null; total: number };
  /** True: show the tap options for this turn (PRD 15.3). */
  fallback: boolean;
  reason: TalkReason | null;
  guards: TalkGuard[];
  /** Present when the classifier was called and its provider reported token counts. */
  usage?: TalkUsage;
}

/** Body of a 429 from POST /api/talk. */
export interface TalkRateLimitError {
  error: "rate_limited";
  message: string;
  /** "session": no more calls in this session. "minute": try again after retry_after_s seconds. */
  limit: "session" | "minute";
  retry_after_s: number | null;
}

const FLAG = /^[a-z][a-z0-9_]*$/;
const MAX_FLAGS = 100;
const MAX_TURN = 5;

/**
 * Check the shape of the `meta` field (already parsed from JSON). The server then checks it
 * against the published manifest: the talk node, its max_turns, its flags and its reply ids.
 */
export function parseTalkMeta(value: unknown): Parsed<TalkMeta> {
  if (!isPlainObject(value)) return fail("meta must be a JSON object");
  const { story_id, node, turn, flags = [], history = [] } = value;
  if (!isNodeId(story_id)) return fail("meta.story_id must be the story id (kebab-case)");
  if (!isNodeId(node)) return fail("meta.node must be the id of the talk node (kebab-case)");
  if (typeof turn !== "number" || !Number.isInteger(turn) || turn < 0 || turn >= MAX_TURN) {
    return fail("meta.turn must be the number of turns already counted (integer from 0 to 4)");
  }
  if (!Array.isArray(flags) || flags.length > MAX_FLAGS || !flags.every((flag) => typeof flag === "string" && FLAG.test(flag))) {
    return fail("meta.flags must be a list of flag names (snake_case)");
  }
  if (new Set(flags).size !== flags.length) return fail("meta.flags repeats a flag");
  if (!Array.isArray(history)) return fail("meta.history must be a list");
  if (history.length > TALK_MAX_HISTORY) return fail(`meta.history has more than ${TALK_MAX_HISTORY} items`);
  const items: TalkHistoryItem[] = [];
  for (const [index, item] of history.entries()) {
    const where = `meta.history[${index}]`;
    if (!isPlainObject(item)) return fail(`${where} must be { input, reply }`);
    if (typeof item.input !== "string" || item.input.length > TALK_MAX_HISTORY_INPUT_CHARS) {
      return fail(`${where}.input must be text of at most ${TALK_MAX_HISTORY_INPUT_CHARS} characters`);
    }
    if (!isIntentId(item.reply)) return fail(`${where}.reply must be a reply id or not_understood`);
    items.push({ input: item.input, reply: item.reply });
  }
  return ok({ story_id, node, turn, flags: [...(flags as string[])], history: items });
}
