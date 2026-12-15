/**
 * Speech-to-text for talk scenes (PRD 15.1 step 1): Mistral's transcription API (Voxtral), French,
 * 8 seconds at most. The model id comes from TALK_STT_MODEL (PRD 15.5).
 *
 * The audio is sent once and never stored or logged (PRD 17.4).
 */

import { postForJson, ProviderError } from "./provider";

export const STT_URL = "https://api.mistral.ai/v1/audio/transcriptions";
export const STT_TIMEOUT_MS = 8000;
export const STT_LANGUAGE = "fr";

export interface SttConfig {
  apiKey: string;
  model: string;
}

/** The transcript, without characters the database refuses. Throws ProviderError. */
export async function transcribe(
  wav: Uint8Array,
  config: SttConfig,
  options: { fetch?: typeof fetch; timeoutMs?: number } = {},
): Promise<string> {
  const form = new FormData();
  form.set("model", config.model);
  form.set("language", STT_LANGUAGE);
  form.set("file", new Blob([new Uint8Array(wav)], { type: "audio/wav" }), "speech.wav");
  const body = await postForJson(
    options.fetch ?? fetch,
    STT_URL,
    { headers: { Authorization: `Bearer ${config.apiKey}` }, body: form },
    options.timeoutMs ?? STT_TIMEOUT_MS,
  );
  const text = typeof body === "object" && body !== null ? (body as { text?: unknown }).text : undefined;
  if (typeof text !== "string") throw new ProviderError("invalid_response");
  return cleanText(text);
}

/** Trimmed, one space between words, valid Unicode, no U+0000 (Postgres refuses it in text). */
export function cleanText(text: string): string {
  return text.toWellFormed().replace(/\u0000/g, "").replace(/\s+/gu, " ").trim();
}
