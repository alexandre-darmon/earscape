/**
 * Helpers for the /api/talk tests: a fake network that serves the published story (current.json
 * and the fixture manifest) and answers the two AI providers with handlers each test chooses.
 * Nothing leaves the process.
 */

import { vi } from "vitest";
import type { Manifest } from "@/lib/runtime/manifest";
import { freshManifest } from "../fixtures/ep00-mini.manifest";

export const BLOB = "https://blob.example.test";
export const CURRENT_URL = `${BLOB}/stories/ep00-la-crue/current.json`;
export const MANIFEST_URL = `${BLOB}/stories/ep00-la-crue/0.1.0/manifest.json`;
export const STT_HOST_URL = "https://api.mistral.ai/v1/audio/transcriptions";
export const CHAT_URL = "https://api.mistral.ai/v1/chat/completions";

export const CURRENT = {
  schema: "earscape.current/1",
  id: "ep00-la-crue",
  version: "0.1.0",
  manifest: "0.1.0/manifest.json",
  published_at: "2026-12-15T10:00:00Z",
};

export type Handler = (init: RequestInit) => Response | Promise<Response>;

export interface FakeNetwork {
  fetch: ReturnType<typeof vi.fn>;
  /** URLs requested, in order. */
  urls: () => string[];
  /** The JSON bodies sent to the chat API. */
  chatBodies: () => { model: string; messages: { role: string; content: string }[] }[];
  manifest: Manifest;
  stt: Handler;
  chat: Handler;
}

/** A chat completion whose message is `answer` as JSON. */
export function chatAnswer(answer: unknown, usage = { prompt_tokens: 900, completion_tokens: 20 }): Response {
  return Response.json({ model: "test-model", choices: [{ message: { role: "assistant", content: JSON.stringify(answer) } }], usage });
}

/** Install a fake global fetch. By default the providers fail loudly, so a test names what it expects. */
export function fakeNetwork(): FakeNetwork {
  const network: FakeNetwork = {
    fetch: vi.fn(),
    urls: () => network.fetch.mock.calls.map((call) => String(call[0])),
    chatBodies: () =>
      network.fetch.mock.calls.filter((call) => String(call[0]) === CHAT_URL).map((call) => JSON.parse(String((call[1] as RequestInit).body))),
    manifest: freshManifest(),
    stt: () => {
      throw new Error("unexpected call to the transcription API");
    },
    chat: () => {
      throw new Error("unexpected call to the chat API");
    },
  };
  network.fetch.mockImplementation(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    if (url === CURRENT_URL) return Response.json(CURRENT);
    if (url === MANIFEST_URL) return Response.json(network.manifest);
    if (url === STT_HOST_URL) return network.stt(init);
    if (url === CHAT_URL) return network.chat(init);
    return new Response("not found", { status: 404 });
  });
  vi.stubGlobal("fetch", network.fetch);
  return network;
}

/** Settings of a configured phase 2 server: story on the fake blob host, Mistral for both calls. */
export function useTalkEnv(overrides: Record<string, string> = {}): void {
  const env: Record<string, string> = {
    TEST_PHASE: "2",
    STORY_BASE_URL: BLOB,
    STORY_ID: "ep00-la-crue",
    MISTRAL_API_KEY: "test-mistral-key",
    TALK_STT_MODEL: "test-stt-model",
    TALK_LLM_MODEL: "test-llm-model",
    TALK_LLM_BASE_URL: "",
    TALK_LLM_API_KEY: "",
    ...overrides,
  };
  for (const [name, value] of Object.entries(env)) vi.stubEnv(name, value);
}

export interface TalkFields {
  meta?: unknown;
  text?: string;
  audio?: Uint8Array;
  extra?: Record<string, string>;
}

export const META = { story_id: "ep00-la-crue", node: "bastien", turn: 0, flags: ["clue_lantern"], history: [] };

/** A multipart request to /api/talk. `meta` defaults to META; pass a string to send it as is. */
export function talkRequest(fields: TalkFields, headers: Record<string, string>): Request {
  const form = new FormData();
  const meta = fields.meta === undefined ? META : fields.meta;
  if (meta !== null) form.set("meta", typeof meta === "string" ? meta : JSON.stringify(meta));
  if (fields.text !== undefined) form.set("text", fields.text);
  if (fields.audio !== undefined) form.set("audio", new Blob([new Uint8Array(fields.audio)], { type: "audio/wav" }), "speech.wav");
  for (const [name, value] of Object.entries(fields.extra ?? {})) form.append(name, value);
  return new Request("http://localhost/api/talk", { method: "POST", headers, body: form });
}
