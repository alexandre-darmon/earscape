/**
 * POST /api/talk (PRD 14.7, 15): request checks, the flow with mocked providers, the "2 words"
 * rule, guards, time limits, fallbacks, rate limits and transcripts. No network: the story host
 * and the providers are a fake fetch (tests/helpers/talk.ts).
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as route from "@/app/api/talk/route";
import type { TalkResponse } from "@/lib/server/contract";
import { setStoreForTests, type MemoryStore } from "@/lib/server/db";
import { clearManifestCache } from "@/lib/server/story";
import { errorOf, startSession, useMemoryStore } from "./helpers/api";
import {
  CHAT_URL,
  chatAnswer,
  CURRENT,
  fakeNetwork,
  META,
  STT_HOST_URL,
  talkRequest,
  useTalkEnv,
  type FakeNetwork,
  type TalkFields,
} from "./helpers/talk";
import { toneWav } from "./helpers/wav";

const { POST } = route;

let store: MemoryStore;
let network: FakeNetwork;
let headers: Record<string, string>;
let sessionId: string;

beforeEach(async () => {
  clearManifestCache();
  store = useMemoryStore();
  useTalkEnv();
  network = fakeNetwork();
  ({ id: sessionId, headers } = await startSession());
});

afterEach(() => {
  setStoreForTests(undefined);
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const SAID = "Pourquoi tu refuses ? Il s'est passé quelque chose ?";

async function talk(fields: TalkFields, requestHeaders = headers): Promise<Response> {
  return POST(talkRequest(fields, requestHeaders));
}

async function answerOf(fields: TalkFields): Promise<TalkResponse> {
  const response = await talk(fields);
  expect(response.status).toBe(200);
  return (await response.json()) as TalkResponse;
}

async function talkCalls() {
  return (await store.readReportRows()).events.filter((event) => event.type === "talk_call");
}

describe("POST /api/talk: checks", () => {
  it("needs the token and the session", async () => {
    expect((await errorOf(await talk({ text: SAID }, {}))).error).toBe("invalid_token");
    expect((await errorOf(await talk({ text: SAID }, { "x-earscape-token": "k7f3" }))).error).toBe("invalid_session");
    expect((await errorOf(await talk({ text: SAID }, { ...headers, "x-earscape-token": "p2m9" }))).error).toBe("invalid_session");
  });

  it("refuses a body that is not a multipart form", async () => {
    const response = await POST(
      new Request("http://localhost/api/talk", { method: "POST", headers: { ...headers, "content-type": "application/json" }, body: "{}" }),
    );
    expect(await errorOf(response)).toMatchObject({ status: 400, error: "invalid_body", message: "body must be multipart/form-data" });
    const broken = await POST(
      new Request("http://localhost/api/talk", {
        method: "POST",
        headers: { ...headers, "content-type": "multipart/form-data; boundary=xyz" },
        body: "not a form",
      }),
    );
    expect((await errorOf(broken)).message).toBe("body is not valid multipart form data");
  });

  it.each([
    [{ meta: null, text: SAID }, "field 'meta' (JSON text) is required"],
    [{ meta: "{", text: SAID }, "meta is not valid JSON"],
    [{ text: SAID, audio: toneWav(1) }, "send exactly one of the fields 'audio' and 'text'"],
    [{}, "send exactly one of the fields 'audio' and 'text'"],
    [{ text: SAID, extra: { mode: "voice" } }, "unknown field 'mode': send meta, and audio or text"],
    [{ text: SAID, extra: { text: "encore" } }, "field 'text' is sent twice"],
    [{ text: "a".repeat(501) }, "text is longer than 500 characters"],
    [{ text: "a\u0000b" }, "text: text must not contain the character U+0000"],
    [{ meta: { ...META, story_id: "La Crue" }, text: SAID }, "meta.story_id must be the story id (kebab-case)"],
    [{ meta: { ...META, turn: -1 }, text: SAID }, "meta.turn must be the number of turns already counted (integer from 0 to 4)"],
    [{ meta: { ...META, turn: 1.5 }, text: SAID }, "meta.turn must be the number of turns already counted (integer from 0 to 4)"],
    [{ meta: { ...META, flags: ["Need found"] }, text: SAID }, "meta.flags must be a list of flag names (snake_case)"],
    [{ meta: { ...META, flags: ["need_found", "need_found"] }, text: SAID }, "meta.flags repeats a flag"],
    [{ meta: { ...META, history: Array.from({ length: 11 }, () => ({ input: "a", reply: "r_order" })) }, text: SAID }, "meta.history has more than 10 items"],
    [{ meta: { ...META, history: [{ input: "a" }] }, text: SAID }, "meta.history[0].reply must be a reply id or not_understood"],
    [{ meta: { ...META, history: [{ input: "a".repeat(1001), reply: "r_order" }] }, text: SAID }, "meta.history[0].input must be text of at most 1000 characters"],
    [{ meta: { ...META, node: "x\u0000" }, text: SAID }, "meta: text must not contain the character U+0000"],
  ])("refuses %j", async (fields, message) => {
    expect(await errorOf(await talk(fields as TalkFields))).toEqual({ status: 400, error: "invalid_body", message });
    expect(network.fetch).not.toHaveBeenCalled();
  });

  it.each([
    [new Uint8Array(100), "audio must be a WAV file"],
    [toneWav(1, { sampleRate: 44_100 }), "audio must be sampled at 16000 Hz"],
    [toneWav(1, { channels: 2 }), "audio must be mono"],
    [toneWav(1, { bits: 24 }), "audio must be PCM 16-bit"],
    [toneWav(25.5), "audio is longer than 25 seconds"],
  ])("refuses audio that is not 16 kHz mono PCM of at most 25 s (%#)", async (audio, message) => {
    expect(await errorOf(await talk({ audio }))).toEqual({ status: 400, error: "invalid_body", message });
  });

  it("refuses a body over 1 MB with 413", async () => {
    const response = await talk({ audio: new Uint8Array(1_000_001) });
    expect(await errorOf(response)).toMatchObject({ status: 413, error: "body_too_large" });
  });

  it("checks the meta against the published manifest, not the request", async () => {
    const cases: [unknown, string][] = [
      [{ ...META, story_id: "ep01-autre" }, "meta.story_id is not the story of this test (ep00-la-crue)"],
      [{ ...META, node: "intro" }, "meta.node 'intro' is not a talk node of the published story"],
      [{ ...META, node: "constructor" }, "meta.node 'constructor' is not a talk node of the published story"],
      [{ ...META, turn: 3 }, "meta.turn must be below max_turns (3)"],
      [{ ...META, flags: ["has_key"] }, "meta.flags: 'has_key' is not a flag of the story"],
      [{ ...META, history: [{ input: "Ouvre", reply: "r_fly" }] }, "meta.history[0].reply 'r_fly' is not a reply of bastien"],
    ];
    for (const [meta, message] of cases) {
      expect(await errorOf(await talk({ meta, text: SAID }))).toEqual({ status: 400, error: "invalid_body", message });
    }
    expect(network.urls().filter((url) => url === CHAT_URL)).toEqual([]);
    expect(await talkCalls()).toEqual([]);
  });

  it("answers 503 when the published story cannot be loaded", async () => {
    vi.stubEnv("STORY_BASE_URL", "");
    const log = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(await errorOf(await talk({ text: SAID }))).toMatchObject({ status: 503, error: "story_unavailable" });
    expect(log).toHaveBeenCalledWith("[api/talk] story unavailable: STORY_BASE_URL is not set");
  });
});

describe("POST /api/talk: classification", () => {
  it("classifies typed text without transcription, and records the call", async () => {
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.92, quote: "Pourquoi tu refuses" });
    const answer = await answerOf({ text: `  ${SAID} ` });
    expect(answer).toMatchObject({
      transcript: SAID,
      intent: "open_question",
      confidence: 0.92,
      quote: "Pourquoi tu refuses",
      fallback: false,
      reason: null,
      guards: [],
      usage: { model: "test-model", prompt_tokens: 900, completion_tokens: 20 },
    });
    expect(answer.latency_ms.stt).toBeNull();
    expect(answer.latency_ms.llm).toBeGreaterThanOrEqual(0);
    expect(answer.latency_ms.total).toBeGreaterThanOrEqual(answer.latency_ms.llm ?? 0);
    expect(network.urls()).not.toContain(STT_HOST_URL);

    const [body] = network.chatBodies();
    expect(body?.model).toBe("test-llm-model");
    expect(body?.messages[1]?.content).toContain(`Player said: ${JSON.stringify(SAID)}`);

    const [event] = await talkCalls();
    expect(event).toMatchObject({ node: "bastien", variant: null, session_id: sessionId });
    expect(event?.data).toMatchObject({ mode: "text", turn: 0, intent: "open_question", confidence: 0.92, fallback: false, reason: null });
    expect(JSON.stringify(event?.data)).not.toContain("refuses");
  });

  it("transcribes voice, then classifies the transcript", async () => {
    network.stt = () => Response.json({ text: SAID });
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.8, quote: "il s'est passé quelque chose" });
    const answer = await answerOf({ audio: toneWav(2.4) });
    expect(answer).toMatchObject({ transcript: SAID, intent: "open_question", confidence: 0.8, fallback: false });
    expect(answer.latency_ms.stt).toBeGreaterThanOrEqual(0);
    expect(network.urls().filter((url) => url === STT_HOST_URL || url === CHAT_URL)).toEqual([STT_HOST_URL, CHAT_URL]);
    expect((await talkCalls())[0]?.data).toMatchObject({ mode: "voice", audio_ms: 2400 });
  });

  it("sends the conversation so far, with the reply texts of the published manifest", async () => {
    network.chat = () => chatAnswer({ intent: "fit_proposal", confidence: 0.95, quote: "prévenir Lise" });
    const meta = { ...META, turn: 1, flags: ["clue_lantern", "need_found"], history: [{ input: "Pourquoi tu refuses ?", reply: "r_reveal" }] };
    await answerOf({ meta, text: "On sonne la cloche du moulin pour prévenir Lise." });
    const user = network.chatBodies()[0]?.messages[1]?.content ?? "";
    expect(user).toContain('Player: "Pourquoi tu refuses ?"\nBastien: "Ce qui me retient ? Lise. Ma fille."');
  });

  it("returns the intent as classified: the player applies requires and else", async () => {
    // clue requires clue_lantern || clue_lullaby; neither is set, and the server still answers clue.
    network.chat = () => chatAnswer({ intent: "clue", confidence: 0.9, quote: "la lanterne" });
    expect((await answerOf({ meta: { ...META, flags: [] }, text: "J'ai vu la lanterne sur le marais." })).intent).toBe("clue");
  });

  it("applies the guards of PRD 15.3", async () => {
    network.chat = () => chatAnswer({ intent: "fly_away", confidence: 0.99, quote: "Pourquoi" });
    expect(await answerOf({ text: SAID })).toMatchObject({ intent: "off_topic", guards: ["unknown_intent"] });

    network.chat = () => chatAnswer({ intent: "order", confidence: 0.9, quote: "Ouvre la vanne" });
    expect(await answerOf({ text: SAID })).toMatchObject({ intent: "off_topic", confidence: 0.45, guards: ["quote_not_found", "low_confidence"] });

    network.chat = () => chatAnswer({ intent: "open_question", confidence: 1, quote: "ouvre" });
    expect(await answerOf({ text: SAID })).toMatchObject({ intent: "open_question", confidence: 0.5, guards: ["quote_not_found"] });

    network.chat = () => chatAnswer({ intent: "village", confidence: 0.3, quote: "Pourquoi tu refuses" });
    expect(await answerOf({ text: SAID })).toMatchObject({ intent: "off_topic", confidence: 0.3, guards: ["low_confidence"] });
  });
});

describe("POST /api/talk: not_understood (fewer than 2 words, failed transcription)", () => {
  it("applies the 2-word rule to typed text, without calling the classifier", async () => {
    for (const text of ["Pourquoi ?", "", "  ?! "]) {
      expect(await answerOf({ text })).toMatchObject({ intent: "not_understood", reason: "too_short", fallback: false, confidence: 0 });
    }
    expect(network.urls()).not.toContain(CHAT_URL);
  });

  it("applies it to transcripts", async () => {
    network.stt = () => Response.json({ text: "Euh…" });
    expect(await answerOf({ audio: toneWav(1) })).toMatchObject({ transcript: "Euh…", intent: "not_understood", reason: "too_short" });
    expect(network.urls()).not.toContain(CHAT_URL);
  });

  it("does not send audio shorter than 0.25 s", async () => {
    expect(await answerOf({ audio: toneWav(0.1) })).toMatchObject({ intent: "not_understood", reason: "too_short", latency_ms: { stt: null } });
    expect(network.urls()).not.toContain(STT_HOST_URL);
  });

  it("answers not_understood when the transcription fails", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    network.stt = () => new Response("upstream error", { status: 502 });
    expect(await answerOf({ audio: toneWav(1) })).toMatchObject({ transcript: "", intent: "not_understood", reason: "stt_failed", fallback: false });
    expect(warn).toHaveBeenCalledWith("[api/talk] transcription failed: http_error 502");
  });

  it("answers not_understood when the transcription takes more than 8 seconds", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    vi.spyOn(console, "warn").mockImplementation(() => {});
    network.stt = () => new Promise<Response>(() => {});
    const pending = talk({ audio: toneWav(1) });
    await vi.advanceTimersByTimeAsync(8000);
    const answer = (await (await pending).json()) as TalkResponse;
    expect(answer).toMatchObject({ intent: "not_understood", reason: "stt_failed" });
    expect(network.urls()).not.toContain(CHAT_URL);
  });
});

describe("POST /api/talk: fallback", () => {
  it.each([
    ["an HTTP error", () => new Response("rate limited", { status: 429 })],
    ["a network error", () => Promise.reject(new TypeError("fetch failed"))],
    ["an answer that is not JSON", () => Response.json({ choices: [{ message: { content: "order" } }] })],
  ])("answers fallback on %s of the classifier", async (_name, handler) => {
    vi.spyOn(console, "warn").mockImplementation(() => {});
    network.chat = handler as () => Response;
    const answer = await answerOf({ text: SAID });
    expect(answer).toMatchObject({ transcript: SAID, intent: null, fallback: true, reason: "llm_failed" });
    expect((await talkCalls())[0]?.data).toMatchObject({ fallback: true, reason: "llm_failed", intent: null });
  });

  it("answers fallback when the classifier takes more than 6 seconds", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    network.chat = () => new Promise<Response>(() => {});
    const pending = talk({ text: SAID });
    const settled = vi.fn();
    void pending.then(settled);
    await vi.advanceTimersByTimeAsync(5999);
    expect(settled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(await ((await pending).json() as Promise<TalkResponse>)).toMatchObject({ fallback: true, reason: "llm_failed", intent: null });
    expect(warn).toHaveBeenCalledWith("[api/talk] classifier failed: timeout");
  });

  it("answers fallback at once without the API keys, for voice and text", async () => {
    vi.stubEnv("MISTRAL_API_KEY", "");
    vi.stubEnv("TALK_LLM_API_KEY", "");
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    for (const fields of [{ audio: toneWav(1) }, { text: SAID }]) {
      const answer = await answerOf(fields);
      expect(answer).toMatchObject({ intent: null, fallback: true, reason: "not_configured" });
      expect(answer.latency_ms).toMatchObject({ stt: null, llm: null });
    }
    expect(network.fetch).not.toHaveBeenCalled();
    expect(await talkCalls()).toEqual([]);
    expect(warn.mock.calls.flat().join("\n")).toContain("MISTRAL_API_KEY");
    expect(warn.mock.calls.flat().join("\n")).not.toContain("test-");
  });

  it("classifies text through another API (OpenRouter) when only the classifier is configured", async () => {
    vi.stubEnv("MISTRAL_API_KEY", "");
    vi.stubEnv("TALK_LLM_BASE_URL", "https://openrouter.ai/api/v1");
    vi.stubEnv("TALK_LLM_API_KEY", "test-openrouter-key");
    vi.stubEnv("TALK_LLM_MODEL", "mistralai/ministral-8b-2512");
    vi.spyOn(console, "warn").mockImplementation(() => {});
    network.fetch.mockImplementation(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      if (String(input) === "https://openrouter.ai/api/v1/chat/completions") {
        expect(new Headers(init.headers).get("authorization")).toBe("Bearer test-openrouter-key");
        return chatAnswer({ intent: "order", confidence: 0.9, quote: "Ouvre cette vanne" });
      }
      if (String(input).endsWith("current.json")) return Response.json(CURRENT);
      return Response.json(network.manifest);
    });
    expect(await answerOf({ text: "Ouvre cette vanne, maintenant !" })).toMatchObject({ intent: "order", fallback: false });
    expect(await answerOf({ audio: toneWav(1) })).toMatchObject({ fallback: true, reason: "not_configured" });
  });
});

describe("POST /api/talk: rate limits", () => {
  it("allows 6 calls a minute per session, then answers 429", async () => {
    network.chat = () => chatAnswer({ intent: "order", confidence: 0.9, quote: "Ouvre" });
    for (let i = 0; i < 6; i += 1) expect((await talk({ text: "Ouvre la vanne" })).status).toBe(200);
    const response = await talk({ text: "Ouvre la vanne" });
    expect(response.status).toBe(429);
    const retry = Number(response.headers.get("retry-after"));
    expect(retry).toBeGreaterThanOrEqual(59);
    expect(retry).toBeLessThanOrEqual(60);
    expect(await response.json()).toEqual({
      error: "rate_limited",
      limit: "minute",
      retry_after_s: retry,
      message: `at most 6 talk calls per minute: try again in ${retry} s`,
    });
    expect(network.chatBodies()).toHaveLength(6);
    expect(await talkCalls()).toHaveLength(6);
  });

  it("allows 30 calls per session", async () => {
    network.chat = () => chatAnswer({ intent: "order", confidence: 0.9, quote: "Ouvre" });
    const start = Date.UTC(2026, 11, 20, 18, 0, 0);
    for (let i = 0; i < 30; i += 1) {
      vi.setSystemTime(start + i * 20_000);
      expect((await talk({ text: "Ouvre la vanne" })).status, `call ${i + 1}`).toBe(200);
    }
    vi.setSystemTime(start + 3_600_000);
    const response = await talk({ text: "Ouvre la vanne" });
    expect(response.status).toBe(429);
    expect(response.headers.get("retry-after")).toBeNull();
    expect(await response.json()).toMatchObject({ limit: "session", retry_after_s: null, message: "at most 30 talk calls per session" });
  });

  it("does not limit EVAL testers, so the golden set can run", async () => {
    const evalSession = await startSession("e0v1", "desktop");
    network.chat = () => chatAnswer({ intent: "order", confidence: 0.9, quote: "Ouvre" });
    for (let i = 0; i < 12; i += 1) expect((await talk({ text: "Ouvre la vanne" }, evalSession.headers)).status).toBe(200);
  });
});

describe("POST /api/talk: transcripts and privacy", () => {
  async function consent(transcripts: boolean) {
    await store.recordEvents(sessionId, [{ t_client: Date.now(), type: "consent", variant: null, node: null, data: { transcripts } }]);
  }

  it("keeps the transcript and its intent when the session opted in", async () => {
    await consent(true);
    network.stt = () => Response.json({ text: SAID });
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" });
    await answerOf({ meta: { ...META, turn: 1 }, audio: toneWav(1) });
    await answerOf({ text: "Hein ?" });
    expect(store.transcriptsOf(sessionId)).toEqual([
      { node: "bastien", turn: 1, text: SAID, intent: "open_question" },
      { node: "bastien", turn: 0, text: "Hein ?", intent: "not_understood" },
    ]);
  });

  it("keeps nothing without the opt-in, and nothing for a fallback", async () => {
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" });
    await answerOf({ text: SAID });
    await consent(false);
    await answerOf({ text: SAID });
    expect(store.transcriptsOf(sessionId)).toEqual([]);

    await consent(true);
    vi.spyOn(console, "warn").mockImplementation(() => {});
    network.chat = () => new Response("", { status: 500 });
    await answerOf({ text: SAID });
    network.stt = () => new Response("", { status: 500 });
    await answerOf({ audio: toneWav(1) });
    expect(store.transcriptsOf(sessionId)).toEqual([]);
  });

  it.each([["1"], [""]])("keeps nothing in phase 1 (TEST_PHASE '%s'), even for a session that says it opted in", async (phase) => {
    vi.stubEnv("TEST_PHASE", phase);
    // Phase 1 has no transcript box: only a hand-made consent event can say true.
    await consent(true);
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" });
    // The classifier still answers, so the golden set can run before Test 2.
    expect(await answerOf({ text: SAID })).toMatchObject({ intent: "open_question", fallback: false });
    expect(store.transcriptsOf(sessionId)).toEqual([]);
  });

  it("never logs what was said, the audio or the keys", async () => {
    const logs = [vi.spyOn(console, "log"), vi.spyOn(console, "warn"), vi.spyOn(console, "error"), vi.spyOn(console, "info")];
    for (const spy of logs) spy.mockImplementation(() => {});
    network.stt = () => new Response(`error for ${SAID}`, { status: 500 });
    await answerOf({ audio: toneWav(1) });
    network.chat = () => new Response(`bad request: ${SAID}`, { status: 400 });
    await answerOf({ text: SAID });
    vi.spyOn(store, "finishTalkCall").mockRejectedValue(new Error(`write failed for ${SAID}`));
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" });
    expect((await talk({ text: SAID })).status).toBe(200);
    const logged = logs.flatMap((spy) => spy.mock.calls.flat()).map(String).join("\n");
    expect(logged).not.toMatch(/refuses|test-mistral-key|RIFF/);
    expect(logged).toContain("[api/talk]");
  });
});

describe("route configuration", () => {
  it("runs on Node.js with room for both time limits", () => {
    expect(route.runtime).toBe("nodejs");
    expect(route.maxDuration).toBeGreaterThanOrEqual(15);
  });

  it("never reads the IP address or the user agent", () => {
    for (const file of ["app/api/talk/route.ts", "lib/server/talk.ts", "lib/server/stt.ts", "lib/server/classify.ts", "lib/server/story.ts"]) {
      const source = readFileSync(fileURLToPath(new URL(`../${file}`, import.meta.url)), "utf8");
      expect(source, file).not.toMatch(/user-agent|x-forwarded-for|x-real-ip|request\.ip\b|geolocation/i);
    }
  });
});
