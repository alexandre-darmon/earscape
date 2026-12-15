/**
 * Calls to the transcription API and the chat model (PRD 15.1), with a mocked fetch: request
 * shape, answers, errors and time limits (fake timers). No network.
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import { chatRequest, classify, LLM_TIMEOUT_MS, parseAnswer } from "@/lib/server/classify";
import { ProviderError } from "@/lib/server/provider";
import { STT_TIMEOUT_MS, STT_URL, transcribe } from "@/lib/server/stt";
import { talkConfigFromEnv } from "@/lib/server/talk-config";
import type { ChatMessage } from "@/lib/talk/prompt";
import { toneWav } from "./helpers/wav";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

const MESSAGES: ChatMessage[] = [
  { role: "system", content: "system" },
  { role: "user", content: 'Player said: "Pourquoi tu refuses ?"' },
];
const LLM = { baseUrl: "https://api.mistral.ai/v1", apiKey: "llm-key", model: "small-model" };
const STT = { apiKey: "stt-key", model: "voxtral-model" };

function completion(content: string, extra: Record<string, unknown> = {}): Response {
  return Response.json({ model: "small-model-2512", choices: [{ message: { role: "assistant", content } }], ...extra });
}

/** A fetch that never answers on its own, but rejects when its request is aborted. */
function hangingFetch() {
  return vi.fn(
    (_url: RequestInfo | URL, init?: RequestInit) =>
      new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      }),
  );
}

async function expectProviderError(promise: Promise<unknown>, reason: string, status: number | null = null) {
  const error = await promise.then(
    () => null,
    (caught: unknown) => caught,
  );
  expect(error).toBeInstanceOf(ProviderError);
  expect(error).toMatchObject({ reason, status });
}

describe("classify", () => {
  it("posts one chat completion in JSON mode, temperature 0, max_tokens 150", async () => {
    const fetch = vi.fn(async () => completion('{"intent":"open_question","confidence":0.9,"quote":"Pourquoi tu refuses"}'));
    const result = await classify(MESSAGES, LLM, { fetch });
    expect(fetch).toHaveBeenCalledOnce();
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://api.mistral.ai/v1/chat/completions");
    expect(init.method).toBe("POST");
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer llm-key");
    expect(JSON.parse(String(init.body))).toEqual({
      model: "small-model",
      messages: MESSAGES,
      temperature: 0,
      max_tokens: 150,
      response_format: { type: "json_object" },
    });
    expect(result).toEqual({ answer: { intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" } });
  });

  it("returns the token counts the provider reports", async () => {
    const fetch = vi.fn(async () =>
      completion('{"intent":"order","confidence":1,"quote":"Ouvre"}', { usage: { prompt_tokens: 812, completion_tokens: 21, total_tokens: 833 } }),
    );
    const result = await classify(MESSAGES, LLM, { fetch });
    expect(result.usage).toEqual({ model: "small-model-2512", prompt_tokens: 812, completion_tokens: 21 });
  });

  it("works with another OpenAI-compatible API, such as OpenRouter", async () => {
    const fetch = vi.fn(async () => completion('{"intent":"order","confidence":1,"quote":"Ouvre"}'));
    await classify(MESSAGES, { baseUrl: "https://openrouter.ai/api/v1", apiKey: "or-key", model: "mistralai/ministral-8b-2512" }, { fetch });
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("https://openrouter.ai/api/v1/chat/completions");
    expect(JSON.parse(String(init.body)).model).toBe("mistralai/ministral-8b-2512");
  });

  it("fails with ProviderError on an HTTP error, a network error or an unreadable answer", async () => {
    await expectProviderError(classify(MESSAGES, LLM, { fetch: vi.fn(async () => new Response("quota", { status: 429 })) }), "http_error", 429);
    await expectProviderError(classify(MESSAGES, LLM, { fetch: vi.fn(async () => Promise.reject(new TypeError("fetch failed"))) }), "network");
    await expectProviderError(classify(MESSAGES, LLM, { fetch: vi.fn(async () => new Response("<html>")) }), "invalid_response");
    await expectProviderError(classify(MESSAGES, LLM, { fetch: vi.fn(async () => Response.json({ choices: [] })) }), "invalid_response");
    await expectProviderError(classify(MESSAGES, LLM, { fetch: vi.fn(async () => completion("I think it is order.")) }), "invalid_response");
    await expectProviderError(classify(MESSAGES, LLM, { fetch: vi.fn(async () => completion('["order"]')) }), "invalid_response");
  });

  it("gives up after 6 seconds", async () => {
    vi.useFakeTimers();
    const fetch = hangingFetch();
    const pending = classify(MESSAGES, LLM, { fetch });
    const settled = vi.fn();
    pending.then(settled, settled);
    await vi.advanceTimersByTimeAsync(LLM_TIMEOUT_MS - 1);
    expect(settled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    await expectProviderError(pending, "timeout");
    expect((fetch.mock.calls[0]?.[1] as RequestInit).signal?.aborted).toBe(true);
    expect(LLM_TIMEOUT_MS).toBe(6000);
  });

  it("also gives up when the provider ignores the abort signal", async () => {
    vi.useFakeTimers();
    const pending = classify(MESSAGES, LLM, { fetch: vi.fn(() => new Promise<Response>(() => {})) });
    const check = expectProviderError(pending, "timeout");
    await vi.advanceTimersByTimeAsync(LLM_TIMEOUT_MS);
    await check;
  });

  it("reads JSON wrapped in a code fence", () => {
    expect(parseAnswer('```json\n{"intent":"order"}\n```')).toEqual({ intent: "order" });
    expect(parseAnswer("not json")).toBeNull();
    expect(chatRequest(MESSAGES, "m").temperature).toBe(0);
  });
});

describe("transcribe", () => {
  it("posts the WAV file to Mistral's transcription API in French", async () => {
    const fetch = vi.fn(async () => Response.json({ text: "  Pourquoi tu\nrefuses ?  ", language: "fr" }));
    const wav = toneWav(1);
    expect(await transcribe(wav, STT, { fetch })).toBe("Pourquoi tu refuses ?");
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(STT_URL);
    expect(url).toBe("https://api.mistral.ai/v1/audio/transcriptions");
    expect(new Headers(init.headers).get("authorization")).toBe("Bearer stt-key");
    const form = init.body as FormData;
    expect(form.get("model")).toBe("voxtral-model");
    expect(form.get("language")).toBe("fr");
    const file = form.get("file") as File;
    expect(file.type).toBe("audio/wav");
    expect(new Uint8Array(await file.arrayBuffer())).toEqual(wav);
  });

  it("removes characters the database refuses", async () => {
    const fetch = vi.fn(async () => Response.json({ text: "a\u0000b \ud800c" }));
    expect(await transcribe(toneWav(0.5), STT, { fetch })).toBe("ab �c");
  });

  it("fails with ProviderError on an error or an answer without text", async () => {
    await expectProviderError(transcribe(toneWav(0.5), STT, { fetch: vi.fn(async () => new Response("", { status: 500 })) }), "http_error", 500);
    await expectProviderError(transcribe(toneWav(0.5), STT, { fetch: vi.fn(async () => Response.json({ segments: [] })) }), "invalid_response");
  });

  it("gives up after 8 seconds", async () => {
    vi.useFakeTimers();
    const pending = transcribe(toneWav(0.5), STT, { fetch: hangingFetch() });
    const settled = vi.fn();
    pending.then(settled, settled);
    await vi.advanceTimersByTimeAsync(STT_TIMEOUT_MS - 1);
    expect(settled).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    await expectProviderError(pending, "timeout");
    expect(STT_TIMEOUT_MS).toBe(8000);
  });
});

describe("talkConfigFromEnv", () => {
  it("uses Mistral for both calls with one key", () => {
    const config = talkConfigFromEnv({ MISTRAL_API_KEY: "k", TALK_STT_MODEL: "stt", TALK_LLM_MODEL: "llm" });
    expect(config.stt).toEqual({ apiKey: "k", model: "stt" });
    expect(config.llm).toEqual({ baseUrl: "https://api.mistral.ai/v1", apiKey: "k", model: "llm" });
    expect(config.problems).toEqual({ voice: [], text: [] });
  });

  it("lets the classifier use another API and key", () => {
    const config = talkConfigFromEnv({
      TALK_LLM_BASE_URL: "https://openrouter.ai/api/v1/",
      TALK_LLM_API_KEY: "or",
      TALK_LLM_MODEL: "mistralai/ministral-8b-2512",
    });
    expect(config.llm).toEqual({ baseUrl: "https://openrouter.ai/api/v1", apiKey: "or", model: "mistralai/ministral-8b-2512" });
    expect(config.stt).toBeNull();
    expect(config.problems.voice).toEqual(["MISTRAL_API_KEY", "TALK_STT_MODEL"]);
    expect(config.problems.text).toEqual([]);
  });

  it("turns the classifier off without a model, a key or a valid https URL", () => {
    expect(talkConfigFromEnv({}).llm).toBeNull();
    expect(talkConfigFromEnv({}).problems.text).toEqual(["TALK_LLM_API_KEY or MISTRAL_API_KEY", "TALK_LLM_MODEL"]);
    expect(talkConfigFromEnv({ MISTRAL_API_KEY: "k" }).llm).toBeNull();
    expect(talkConfigFromEnv({ MISTRAL_API_KEY: "k", TALK_LLM_MODEL: "m", TALK_LLM_BASE_URL: "http://example.com/v1" }).llm).toBeNull();
    expect(talkConfigFromEnv({ MISTRAL_API_KEY: "k", TALK_LLM_MODEL: "m", TALK_LLM_BASE_URL: "not a url" }).problems.text).toEqual([
      "TALK_LLM_BASE_URL",
    ]);
    expect(talkConfigFromEnv({ MISTRAL_API_KEY: "k", TALK_LLM_MODEL: "m", TALK_LLM_BASE_URL: "http://localhost:4000/v1" }).llm?.baseUrl).toBe(
      "http://localhost:4000/v1",
    );
  });
});
