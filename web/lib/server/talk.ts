/**
 * POST /api/talk (PRD 14.7, 15.1): map one voice or text input of a talk scene to an intent.
 *
 *   1. Read the multipart form and check it against the contract (lib/server/contract.ts).
 *   2. Without the API keys or model ids, answer a fallback at once (the player shows the tap options).
 *   3. Find the talk node in the published manifest (lib/server/story.ts), never in the request.
 *   4. Count the call against the rate limits (30 per session, 6 per minute; EVAL testers exempt).
 *   5. Voice: transcribe (8 s). Fewer than 2 words, or a failed transcription: not_understood.
 *   6. Classify (6 s), then apply the guards of PRD 15.3. Any classifier failure: fallback.
 *   7. Keep the transcript when the session opted in (phase 2 only), and record the call's result
 *      in its `talk_call` event (numbers and ids only, never the text).
 * The server never applies the turn algorithm: the player does (PRD 15.1 step 5).
 *
 * Privacy (PRD 17.4): the audio is only sent to the transcription API. Transcripts, typed text,
 * audio and keys are never logged; provider errors are logged by reason and status code.
 */

import type { Manifest, TalkNode } from "../runtime/manifest";
import { classify, type Classification } from "./classify";
import {
  isEvalTester,
  parseTalkMeta,
  TALK_CALLS_PER_MINUTE,
  TALK_CALLS_PER_SESSION,
  TALK_MAX_BODY_BYTES,
  TALK_MAX_META_CHARS,
  TALK_MAX_TEXT_CHARS,
  type TalkMeta,
  type TalkRateLimitError,
  type TalkReason,
  type TalkResponse,
} from "./contract";
import { describeError, invalidBody, jsonError, readBytes, unstorableValue, type ApiContext } from "./http";
import { elapsedMs, ProviderError } from "./provider";
import { getPublishedManifest, storySettingsFromEnv, StoryUnavailableError, type ManifestLoadOptions } from "./story";
import { cleanText, transcribe } from "./stt";
import { talkConfigFromEnv, warnMissingConfig, type TalkConfig } from "./talk-config";
import { applyGuards, countWords, MIN_WORDS, NOT_UNDERSTOOD } from "../talk/guards";
import { buildMessages, replyText } from "../talk/prompt";
import { readWav } from "../talk/wav";

/** Audio shorter than this holds no word: not_understood without calling the transcription API. */
export const MIN_AUDIO_SECONDS = 0.25;

export type TalkInput = { mode: "voice"; wav: Uint8Array; seconds: number } | { mode: "text"; text: string };

export interface TalkRequest {
  meta: TalkMeta;
  input: TalkInput;
}

/** What tests and the route can replace. Every field defaults to the real thing. */
export interface TalkDeps {
  /** fetch for the AI providers. */
  fetch?: typeof fetch;
  /** Loading of the published manifest. */
  story?: ManifestLoadOptions;
  env?: Record<string, string | undefined>;
  now?: () => Date;
}

const FIELDS = new Set(["meta", "audio", "text"]);

/** Step 1: the multipart form, checked. Throws ApiError 400 or 413. */
export async function readTalkRequest(request: Request): Promise<TalkRequest> {
  const contentType = request.headers.get("content-type") ?? "";
  if (!/^multipart\/form-data\s*;/i.test(contentType)) throw invalidBody("body must be multipart/form-data");
  const bytes = await readBytes(request, TALK_MAX_BODY_BYTES);
  let form: FormData;
  try {
    form = await new Response(new Uint8Array(bytes), { headers: { "content-type": contentType } }).formData();
  } catch {
    throw invalidBody("body is not valid multipart form data");
  }

  const seen = new Set<string>();
  for (const name of form.keys()) {
    if (!FIELDS.has(name)) throw invalidBody(`unknown field '${name.slice(0, 40)}': send meta, and audio or text`);
    if (seen.has(name)) throw invalidBody(`field '${name}' is sent twice`);
    seen.add(name);
  }

  const rawMeta = form.get("meta");
  if (typeof rawMeta !== "string") throw invalidBody("field 'meta' (JSON text) is required");
  if (rawMeta.length > TALK_MAX_META_CHARS) throw invalidBody(`meta is longer than ${TALK_MAX_META_CHARS} characters`);
  let metaValue: unknown;
  try {
    metaValue = JSON.parse(rawMeta) as unknown;
  } catch {
    throw invalidBody("meta is not valid JSON");
  }
  const problem = unstorableValue(metaValue);
  if (problem !== null) throw invalidBody(`meta: ${problem}`);
  const meta = parseTalkMeta(metaValue);
  if (!meta.ok) throw invalidBody(meta.error);

  const audio = form.get("audio");
  const text = form.get("text");
  if ((audio === null) === (text === null)) throw invalidBody("send exactly one of the fields 'audio' and 'text'");

  if (text !== null) {
    if (typeof text !== "string") throw invalidBody("field 'text' must be text, not a file");
    const textProblem = unstorableValue(text);
    if (textProblem !== null) throw invalidBody(`text: ${textProblem}`);
    const clean = cleanText(text);
    if (clean.length > TALK_MAX_TEXT_CHARS) throw invalidBody(`text is longer than ${TALK_MAX_TEXT_CHARS} characters`);
    return { meta: meta.value, input: { mode: "text", text: clean } };
  }
  if (typeof audio === "string" || audio === null) throw invalidBody("field 'audio' must be a WAV file");
  const wav = new Uint8Array(await audio.arrayBuffer());
  const info = readWav(wav);
  if (typeof info === "string") throw invalidBody(info);
  return { meta: meta.value, input: { mode: "voice", wav, seconds: info.seconds } };
}

/** Step 3: the talk node of the request in the published manifest, with the meta checked against it. */
export function talkNodeFor(manifest: Manifest, meta: TalkMeta): TalkNode {
  const node = Object.hasOwn(manifest.nodes, meta.node) ? manifest.nodes[meta.node] : undefined;
  if (node === undefined || node.type !== "talk") throw invalidBody(`meta.node '${meta.node}' is not a talk node of the published story`);
  if (meta.turn >= node.max_turns) throw invalidBody(`meta.turn must be below max_turns (${node.max_turns})`);
  const unknownFlag = meta.flags.find((flag) => !manifest.flags.includes(flag));
  if (unknownFlag !== undefined) throw invalidBody(`meta.flags: '${unknownFlag}' is not a flag of the story`);
  meta.history.forEach((item, index) => {
    if (replyText(node, item.reply) === null) throw invalidBody(`meta.history[${index}].reply '${item.reply}' is not a reply of ${meta.node}`);
  });
  return node;
}

/** A full answer, fields in the order of the contract: confidence 0, no quote and no guard unless given. */
function answer(
  started: number,
  fields: Pick<TalkResponse, "transcript" | "intent" | "fallback" | "reason"> & Partial<Pick<TalkResponse, "confidence" | "quote" | "guards">>,
  latency: { stt?: number | null; llm?: number | null } = {},
): TalkResponse {
  return {
    transcript: fields.transcript,
    intent: fields.intent,
    confidence: fields.confidence ?? 0,
    quote: fields.quote ?? "",
    latency_ms: { stt: latency.stt ?? null, llm: latency.llm ?? null, total: elapsedMs(started) },
    fallback: fields.fallback,
    reason: fields.reason,
    guards: fields.guards ?? [],
  };
}

const notUnderstood = (started: number, transcript: string, reason: TalkReason, stt: number | null) =>
  answer(started, { transcript, intent: NOT_UNDERSTOOD, fallback: false, reason }, { stt });

/** Steps 5 and 6, once the call is counted. */
async function runTalk(
  started: number,
  manifest: Manifest,
  talk: TalkNode,
  request: TalkRequest,
  config: TalkConfig,
  deps: TalkDeps,
): Promise<TalkResponse> {
  let transcript: string;
  let sttMs: number | null = null;
  if (request.input.mode === "voice") {
    if (request.input.seconds < MIN_AUDIO_SECONDS) return notUnderstood(started, "", "too_short", null);
    const sttStart = performance.now();
    try {
      transcript = await transcribe(request.input.wav, config.stt!, { fetch: deps.fetch });
      sttMs = elapsedMs(sttStart);
    } catch (error) {
      if (!(error instanceof ProviderError)) throw error;
      console.warn(`[api/talk] transcription failed: ${error.message}`);
      return notUnderstood(started, "", "stt_failed", elapsedMs(sttStart));
    }
  } else {
    transcript = request.input.text;
  }
  if (countWords(transcript) < MIN_WORDS) return notUnderstood(started, transcript, "too_short", sttMs);

  const llmStart = performance.now();
  let classification: Classification;
  try {
    classification = await classify(buildMessages(manifest, talk, request.meta.history, transcript), config.llm!, { fetch: deps.fetch });
  } catch (error) {
    if (!(error instanceof ProviderError)) throw error;
    console.warn(`[api/talk] classifier failed: ${error.message}`);
    return answer(started, { transcript, intent: null, fallback: true, reason: "llm_failed" }, { stt: sttMs, llm: elapsedMs(llmStart) });
  }
  const llmMs = elapsedMs(llmStart);
  const guarded = applyGuards(classification.answer, talk.intents.map((intent) => intent.id), transcript);
  const response = answer(started, { transcript, ...guarded, fallback: false, reason: null }, { stt: sttMs, llm: llmMs });
  if (classification.usage !== undefined) response.usage = classification.usage;
  return response;
}

/** The data of the talk_call event: what happened, never what was said. */
function callData(request: TalkRequest, response: TalkResponse): Record<string, unknown> {
  return {
    mode: request.input.mode,
    turn: request.meta.turn,
    intent: response.intent,
    confidence: response.confidence,
    fallback: response.fallback,
    reason: response.reason,
    guards: response.guards,
    latency_ms: response.latency_ms,
    ...(request.input.mode === "voice" ? { audio_ms: Math.round(request.input.seconds * 1000) } : {}),
    ...(response.usage !== undefined ? { usage: response.usage } : {}),
  };
}

/** A database error by name and code (describeError); any other error by name only, as its message may quote the transcript. */
function safeErrorName(error: unknown): string {
  if (error instanceof Error && typeof (error as { code?: unknown }).code !== "string" && error.name !== "NeonDbError") return error.name;
  return describeError(error);
}

/**
 * Transcripts are kept in phase 2 only (TEST_PHASE=2), where the consent screen has the opt-in box.
 * In phase 1 the player never sends an opt-in, so a session that says it opted in was made by hand.
 * Classification itself works in every phase, so the golden set can run before Test 2.
 */
function keepsTranscripts(env: Record<string, string | undefined>): boolean {
  return env.TEST_PHASE?.trim() === "2";
}

function json(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return Response.json(body, { status, headers: { "Cache-Control": "no-store", ...headers } });
}

/** The whole route, after the token and session checks of apiRoute. */
export async function handleTalk(context: ApiContext, deps: TalkDeps = {}): Promise<Response> {
  const started = performance.now();
  const env = deps.env ?? process.env;
  const session = context.session!;
  const request = await readTalkRequest(context.request);

  // Step 2: off without its settings. Quick, and nothing is counted.
  const config = talkConfigFromEnv(env);
  if (config.llm === null || (request.input.mode === "voice" && config.stt === null)) {
    warnMissingConfig(config.problems[request.input.mode], request.input.mode);
    const transcript = request.input.mode === "text" ? request.input.text : "";
    return json(answer(started, { transcript, intent: null, fallback: true, reason: "not_configured" }));
  }

  // Step 3.
  const settings = storySettingsFromEnv(env);
  if (request.meta.story_id !== settings.storyId) throw invalidBody(`meta.story_id is not the story of this test (${settings.storyId})`);
  let manifest: Manifest;
  try {
    manifest = await getPublishedManifest(settings, deps.story);
  } catch (error) {
    if (!(error instanceof StoryUnavailableError)) throw error;
    console.error(`[api/talk] story unavailable: ${error.message}`);
    return jsonError(503, "story_unavailable", "the server could not load the published story");
  }
  const talk = talkNodeFor(manifest, request.meta);

  // Step 4.
  const reservation = await context.store.reserveTalkCall(
    session.id,
    { node: request.meta.node, data: { mode: request.input.mode, turn: request.meta.turn, status: "pending" } },
    {
      perSession: TALK_CALLS_PER_SESSION,
      perMinute: TALK_CALLS_PER_MINUTE,
      exempt: isEvalTester(context.tester),
      now: (deps.now ?? (() => new Date()))(),
    },
  );
  if (!reservation.ok) {
    const body: TalkRateLimitError = {
      error: "rate_limited",
      limit: reservation.limit,
      retry_after_s: reservation.retryAfterSeconds,
      message:
        reservation.limit === "session"
          ? `at most ${TALK_CALLS_PER_SESSION} talk calls per session`
          : `at most ${TALK_CALLS_PER_MINUTE} talk calls per minute: try again in ${reservation.retryAfterSeconds} s`,
    };
    const headers: Record<string, string> = reservation.retryAfterSeconds === null ? {} : { "Retry-After": String(reservation.retryAfterSeconds) };
    return json(body, 429, headers);
  }

  // Steps 5 and 6.
  const response = await runTalk(started, manifest, talk, request, config, deps);

  // Step 7. A failed write is logged and does not hide the answer from the player.
  const writes: Promise<unknown>[] = [context.store.finishTalkCall(session.id, reservation.id, callData(request, response))];
  if (keepsTranscripts(env) && session.consent_transcripts && response.intent !== null && response.transcript !== "") {
    writes.push(
      context.store.saveTranscript(session.id, { node: request.meta.node, turn: request.meta.turn, text: response.transcript, intent: response.intent }),
    );
  }
  for (const result of await Promise.allSettled(writes)) {
    if (result.status === "rejected") console.error(`[api/talk] could not record the call: ${safeErrorName(result.reason)}`);
  }
  return json(response);
}
