/**
 * Intent classifier for talk scenes (PRD 15.1 step 3): one call to an OpenAI-compatible chat
 * completions API, JSON mode, temperature 0, at most 150 tokens, 6 seconds at most.
 *
 * Provider settings come from the environment (lib/server/talk-config.ts): Mistral by default, or
 * any compatible API such as OpenRouter for the golden set (PRD 15.5). The answer is parsed here;
 * the guards of PRD 15.3 are in lib/talk/guards.ts.
 */

import type { TalkUsage } from "./contract";
import type { ChatMessage } from "../talk/prompt";
import type { ClassifierAnswer } from "../talk/guards";
import { postForJson, ProviderError } from "./provider";

export const LLM_TIMEOUT_MS = 6000;
export const LLM_MAX_TOKENS = 150;

export interface LlmConfig {
  /** For example https://api.mistral.ai/v1 or https://openrouter.ai/api/v1, without a final slash. */
  baseUrl: string;
  apiKey: string;
  model: string;
}

export interface Classification {
  answer: ClassifierAnswer;
  usage?: TalkUsage;
}

/** The request body. Exported for the tests. */
export function chatRequest(messages: ChatMessage[], model: string): Record<string, unknown> {
  return {
    model,
    messages,
    temperature: 0,
    max_tokens: LLM_MAX_TOKENS,
    response_format: { type: "json_object" },
  };
}

/** Ask the chat model. Throws ProviderError on any failure, an answer that is not a JSON object included. */
export async function classify(
  messages: ChatMessage[],
  config: LlmConfig,
  options: { fetch?: typeof fetch; timeoutMs?: number } = {},
): Promise<Classification> {
  const body = await postForJson(
    options.fetch ?? fetch,
    `${config.baseUrl}/chat/completions`,
    {
      headers: { Authorization: `Bearer ${config.apiKey}`, "Content-Type": "application/json" },
      body: JSON.stringify(chatRequest(messages, config.model)),
    },
    options.timeoutMs ?? LLM_TIMEOUT_MS,
  );
  const completion = (typeof body === "object" && body !== null ? body : {}) as {
    model?: unknown;
    choices?: { message?: { content?: unknown } }[];
    usage?: { prompt_tokens?: unknown; completion_tokens?: unknown };
  };
  const content = Array.isArray(completion.choices) ? completion.choices[0]?.message?.content : undefined;
  if (typeof content !== "string") throw new ProviderError("invalid_response");
  const answer = parseAnswer(content);
  if (answer === null) throw new ProviderError("invalid_response");

  const usage = completion.usage;
  const result: Classification = { answer };
  if (usage !== undefined && typeof usage.prompt_tokens === "number" && typeof usage.completion_tokens === "number") {
    const model = typeof completion.model === "string" && completion.model !== "" ? completion.model : config.model;
    result.usage = { model, prompt_tokens: usage.prompt_tokens, completion_tokens: usage.completion_tokens };
  }
  return result;
}

/**
 * The JSON object of the answer, or null. Some providers wrap JSON mode answers in a ``` fence:
 * the fence is removed first.
 */
export function parseAnswer(content: string): ClassifierAnswer | null {
  const text = content
    .trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/, "");
  try {
    const value = JSON.parse(text) as unknown;
    return typeof value === "object" && value !== null && !Array.isArray(value) ? (value as ClassifierAnswer) : null;
  } catch {
    return null;
  }
}
