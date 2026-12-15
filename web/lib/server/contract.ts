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
