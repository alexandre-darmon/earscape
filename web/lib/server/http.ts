/**
 * Shared request handling for the API routes (PRD 14.7, 17.4, 17.5).
 *
 * Every route: check the token, then (except /api/session) the session, then read a JSON body of
 * limited size. Errors are JSON `{ error, message }`:
 *   401 invalid_token     the x-earscape-token header is missing or not in TEST_TOKENS
 *   403 invalid_session   the x-earscape-session header is missing, unknown, or belongs to another tester
 *   413 body_too_large    the body is over the route's limit
 *   400 invalid_body      the body is not JSON, holds text Postgres cannot store, is nested too deep, or does
 *                         not match the contract (lib/server/contract.ts)
 *   429 rate_limited      /api/talk only: too many calls (PRD 14.7)
 *   503 story_unavailable /api/talk only: the published manifest could not be loaded
 *   500 server_error      anything else (logged with the route name and the error message only)
 *
 * Privacy: request bodies are never logged, and nothing reads the IP address or the user agent.
 */

import { isPlainObject, isUuid } from "./contract";
import { getStore, type SessionRow, type Store } from "./db";
import { testerForToken } from "./tokens";

export const TOKEN_HEADER = "x-earscape-token";
export const SESSION_HEADER = "x-earscape-session";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

export function jsonError(status: number, code: string, message: string): Response {
  return Response.json({ error: code, message }, { status, headers: { "Cache-Control": "no-store" } });
}

export function noContent(): Response {
  return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
}

/** The tester label of the request's token. */
export function requireTester(request: Request): string {
  const token = request.headers.get(TOKEN_HEADER) ?? "";
  const tester = token === "" ? null : testerForToken(token);
  if (tester === null) throw new ApiError(401, "invalid_token", "missing or unknown test token");
  return tester;
}

/** The request's session, which must belong to the token's tester. */
export async function requireSession(request: Request, store: Store, tester: string): Promise<SessionRow> {
  const id = request.headers.get(SESSION_HEADER) ?? "";
  const session = isUuid(id) ? await store.getSession(id.toLowerCase()) : null;
  if (session === null || session.tester !== tester) {
    throw new ApiError(403, "invalid_session", "missing or unknown session for this token");
  }
  return session;
}

/** Read the raw body, stopping as soon as it is larger than `maxBytes`. */
export async function readBytes(request: Request, maxBytes: number): Promise<Buffer> {
  const declared = Number(request.headers.get("content-length") ?? "0");
  if (declared > maxBytes) throw new ApiError(413, "body_too_large", `body is over ${maxBytes} bytes`);

  const chunks: Uint8Array[] = [];
  let size = 0;
  if (request.body !== null) {
    const reader = request.body.getReader();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) {
        await reader.cancel();
        throw new ApiError(413, "body_too_large", `body is over ${maxBytes} bytes`);
      }
      chunks.push(value);
    }
  }
  return Buffer.concat(chunks);
}

/** Read the body as JSON, stopping as soon as it is larger than `maxBytes`. */
export async function readJson(request: Request, maxBytes: number): Promise<unknown> {
  const text = new TextDecoder().decode(await readBytes(request, maxBytes));
  let value: unknown;
  try {
    value = JSON.parse(text) as unknown;
  } catch {
    throw new ApiError(400, "invalid_body", "body is not valid JSON");
  }
  const problem = unstorableValue(value);
  if (problem !== null) throw new ApiError(400, "invalid_body", problem);
  return value;
}

/** Deepest nesting of objects and arrays in a body. Real bodies use 4 levels. */
export const MAX_JSON_DEPTH = 20;

/**
 * The first part of a parsed body that would make the database or the report fail, or null.
 * Postgres refuses the character U+0000 in text and JSON, and half of a UTF-16 surrogate pair in
 * JSON; deep nesting overflows the stack of JSON.stringify. Each would otherwise answer 500.
 */
export function unstorableValue(value: unknown, depth = 0): string | null {
  if (typeof value === "string") {
    if (value.includes("\u0000")) return "text must not contain the character U+0000";
    return value.isWellFormed() ? null : "text must be valid Unicode (half of a surrogate pair found)";
  }
  if (!Array.isArray(value) && !isPlainObject(value)) return null;
  if (depth >= MAX_JSON_DEPTH) return `body is nested deeper than ${MAX_JSON_DEPTH} levels`;
  const items = Array.isArray(value) ? value : Object.entries(value).flat();
  for (const item of items) {
    const problem = unstorableValue(item, depth + 1);
    if (problem !== null) return problem;
  }
  return null;
}

export interface ApiContext {
  request: Request;
  store: Store;
  tester: string;
  /** Null on routes that do not need a session (/api/session). */
  session: SessionRow | null;
  /** The parsed JSON body; undefined when the route reads its body itself (`body: "raw"`). */
  body: unknown;
}

export interface ApiOptions {
  /** Route name for logs, for example "api/events". */
  name: string;
  maxBytes: number;
  needsSession: boolean;
  /** "json" (default): the body is read and parsed before the handler. "raw": the handler reads it (multipart). */
  body?: "json" | "raw";
}

/** Wrap a route handler with the token, session and body checks, and uniform JSON errors. */
export function apiRoute(options: ApiOptions, handler: (context: ApiContext) => Promise<Response>) {
  return async function POST(request: Request): Promise<Response> {
    try {
      const tester = requireTester(request);
      const store = getStore();
      const session = options.needsSession ? await requireSession(request, store, tester) : null;
      const body = options.body === "raw" ? undefined : await readJson(request, options.maxBytes);
      return await handler({ request, store, tester, session, body });
    } catch (error) {
      if (error instanceof ApiError) return jsonError(error.status, error.code, error.message);
      console.error(`[${options.name}] ${describeError(error)}`);
      return jsonError(500, "server_error", "the server could not handle this request");
    }
  };
}

/**
 * A log line for an unexpected error. Database errors can quote a value from the request, so only
 * their name and Postgres code are logged.
 */
export function describeError(error: unknown): string {
  if (!(error instanceof Error)) return "unknown error";
  const code = (error as { code?: unknown }).code;
  if (error.name === "NeonDbError" || typeof code === "string") {
    return `${error.name}${typeof code === "string" ? ` (code ${code})` : ""}: database error`;
  }
  return `${error.name}: ${error.message}`;
}

/** A 400 for a body that does not match the contract. */
export function invalidBody(message: string): ApiError {
  return new ApiError(400, "invalid_body", message);
}
