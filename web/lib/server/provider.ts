/**
 * Calls to the AI providers of talk scenes (PRD 15): one request with a time limit, and errors that
 * can be logged safely.
 *
 * A ProviderError carries a short reason and, for an HTTP error, the status code. It never holds
 * the request, the response body, the transcript or the key, so logging it is safe (PRD 17.4).
 */

export type ProviderFailure = "timeout" | "network" | "http_error" | "invalid_response";

export class ProviderError extends Error {
  constructor(
    readonly reason: ProviderFailure,
    readonly status: number | null = null,
  ) {
    super(status === null ? reason : `${reason} ${status}`);
    this.name = "ProviderError";
  }
}

/**
 * Run `work` with an abort signal, and fail with ProviderError("timeout") after `timeoutMs`, even
 * if `work` ignores the signal. The timer uses setTimeout, so tests can drive it with fake timers.
 * Reading the response body must happen inside `work`, so a body that never ends also times out.
 */
export async function withTimeout<T>(timeoutMs: number, work: (signal: AbortSignal) => Promise<T>): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const expired = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new ProviderError("timeout"));
    }, timeoutMs);
  });
  try {
    return await Promise.race([work(controller.signal), expired]);
  } finally {
    clearTimeout(timer);
  }
}

/** POST to a provider and read its JSON answer. Network errors, HTTP errors and bad JSON become ProviderError. */
export async function postForJson(fetchImpl: typeof fetch, url: string, init: RequestInit, timeoutMs: number): Promise<unknown> {
  return withTimeout(timeoutMs, async (signal) => {
    let response: Response;
    try {
      response = await fetchImpl(url, { ...init, method: "POST", signal, cache: "no-store" });
    } catch (error) {
      if (signal.aborted) throw new ProviderError("timeout");
      if (error instanceof ProviderError) throw error;
      throw new ProviderError("network");
    }
    if (!response.ok) {
      // The body is not read: a provider may quote the request in its error message.
      await response.body?.cancel().catch(() => {});
      throw new ProviderError("http_error", response.status);
    }
    try {
      return (await response.json()) as unknown;
    } catch {
      if (signal.aborted) throw new ProviderError("timeout");
      throw new ProviderError("invalid_response");
    }
  });
}

/** Milliseconds since `start` (a performance.now() value), rounded. */
export function elapsedMs(start: number): number {
  return Math.round(performance.now() - start);
}
