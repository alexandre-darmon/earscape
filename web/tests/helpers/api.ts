/** Helpers to call the route handlers with Request objects and a MemoryStore. */

import { vi } from "vitest";
import { MemoryStore, setStoreForTests, type Store } from "@/lib/server/db";
import { POST as postSession } from "@/app/api/session/route";

export const TOKENS = { k7f3: "T01", p2m9: "T02", q4r8: "T03", e0v1: "EVAL01", e2v2: "EVAL02" } as const;

/** Configure TEST_TOKENS and a fresh MemoryStore for the routes. */
export function useMemoryStore(): MemoryStore {
  vi.stubEnv("TEST_TOKENS", JSON.stringify(TOKENS));
  const store = new MemoryStore();
  setStoreForTests(store);
  return store;
}

/** Configure TEST_TOKENS and route every API call to `store`. */
export function useStore<T extends Store>(store: T): T {
  vi.stubEnv("TEST_TOKENS", JSON.stringify(TOKENS));
  setStoreForTests(store);
  return store;
}

export function request(body: unknown, headers: Record<string, string> = {}): Request {
  return new Request("http://localhost/api/test", {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: typeof body === "string" ? body : JSON.stringify(body),
  });
}

/** Create a session through the route and return the headers for the next calls. */
export async function startSession(token = "k7f3", platform = "ios"): Promise<{ id: string; headers: Record<string, string> }> {
  const response = await postSession(request({ platform }, { "x-earscape-token": token }));
  if (response.status !== 201) throw new Error(`session failed: ${response.status}`);
  const { session_id } = (await response.json()) as { session_id: string };
  return { id: session_id, headers: { "x-earscape-token": token, "x-earscape-session": session_id } };
}

export async function errorOf(response: Response): Promise<{ status: number; error: string; message: string }> {
  const body = (await response.json()) as { error: string; message: string };
  return { status: response.status, ...body };
}
