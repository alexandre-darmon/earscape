/**
 * Settings of /api/talk, read from the environment (PRD 14.7, 15.5). Server only.
 *
 *   MISTRAL_API_KEY      key for the transcription API (and the classifier by default)
 *   TALK_STT_MODEL       transcription model id, needed for voice input
 *   TALK_LLM_MODEL       chat model id of the classifier, needed for every input
 *   TALK_LLM_BASE_URL    OpenAI-compatible API of the classifier, default https://api.mistral.ai/v1
 *                        (https://openrouter.ai/api/v1 to compare models with the golden set)
 *   TALK_LLM_API_KEY     key of that API, default MISTRAL_API_KEY
 *
 * A missing value turns the feature off (the answer is a fallback to the tap options), and its name,
 * never its value, is logged once per process.
 */

import type { LlmConfig } from "./classify";
import type { SttConfig } from "./stt";

export const DEFAULT_LLM_BASE_URL = "https://api.mistral.ai/v1";

export interface TalkConfig {
  /** Null when voice input cannot be transcribed. */
  stt: SttConfig | null;
  /** Null when no input can be classified. */
  llm: LlmConfig | null;
  /** Names of the variables that are missing or invalid, for the log: what voice input needs, then text input. */
  problems: { voice: string[]; text: string[] };
}

type Env = Record<string, string | undefined>;

const read = (env: Env, name: string): string => env[name]?.trim() ?? "";

/** An https URL without a final slash (http only for this machine, for a local proxy). Null when invalid. */
function baseUrl(value: string): string | null {
  try {
    const url = new URL(value);
    const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
    if (url.protocol !== "https:" && !(url.protocol === "http:" && local)) return null;
    if (url.search !== "" || url.hash !== "") return null;
    return url.href.replace(/\/+$/, "");
  } catch {
    return null;
  }
}

export function talkConfigFromEnv(env: Env = process.env): TalkConfig {
  const mistralKey = read(env, "MISTRAL_API_KEY");
  const sttModel = read(env, "TALK_STT_MODEL");
  const sttProblems = [...(mistralKey === "" ? ["MISTRAL_API_KEY"] : []), ...(sttModel === "" ? ["TALK_STT_MODEL"] : [])];
  const stt = sttProblems.length === 0 ? { apiKey: mistralKey, model: sttModel } : null;

  const llmKey = read(env, "TALK_LLM_API_KEY") || mistralKey;
  const llmModel = read(env, "TALK_LLM_MODEL");
  const llmBase = baseUrl(read(env, "TALK_LLM_BASE_URL") || DEFAULT_LLM_BASE_URL);
  const llmProblems = [
    ...(llmKey === "" ? ["TALK_LLM_API_KEY or MISTRAL_API_KEY"] : []),
    ...(llmModel === "" ? ["TALK_LLM_MODEL"] : []),
    ...(llmBase === null ? ["TALK_LLM_BASE_URL"] : []),
  ];
  const llm = llmProblems.length === 0 && llmBase !== null ? { baseUrl: llmBase, apiKey: llmKey, model: llmModel } : null;

  return { stt, llm, problems: { voice: [...new Set([...sttProblems, ...llmProblems])], text: llmProblems } };
}

const logged = new Set<string>();

/** Log once per process which settings are missing, by name only. */
export function warnMissingConfig(problems: string[], mode: "voice" | "text"): void {
  const key = `${mode}:${problems.join(",")}`;
  if (problems.length === 0 || logged.has(key)) return;
  logged.add(key);
  console.warn(`[api/talk] ${mode} input answers fallback: missing or invalid ${problems.join(", ")}.`);
}
