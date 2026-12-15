/**
 * Client of the test API (PRD 14.7), for the player. Bodies and checks are in
 * lib/server/contract.ts; this file only sends them.
 *
 *   const api = new PlayerApi({ token });
 *   const { session_id, ab_order } = await api.startSession("ios");   // throws ApiCallError
 *   await api.postEvents(batch);    // "ok" | "failed" | "rejected", never throws
 *   await api.postSurvey(answers);  // "ok" | "failed" | "rejected", never throws
 *   await api.signup(email);        // true when stored, never throws
 *
 * Every call sends the token header; every call after startSession also sends the session header.
 * A network error, a 408, a 429 or a 5xx is retried once after one second. Other errors (400, 401,
 * 403, 413) are not retried: they are bugs or a closed link, and sending again would not help.
 */

import {
  AB_ORDERS,
  isOneOf,
  isUuid,
  type AbOrder,
  type EventInput,
  type Platform,
  type SurveyAnswerInput,
} from "@/lib/server/contract";
import { sleep, systemClock, type Clock } from "./clock";

/** Same names as lib/server/http.ts (a test checks they match). */
export const TOKEN_HEADER = "x-earscape-token";
export const SESSION_HEADER = "x-earscape-session";
export const RETRY_DELAY_MS = 1000;

export type SendResult = "ok" | "failed" | "rejected";

export class ApiCallError extends Error {
  constructor(
    readonly status: number | null,
    message: string,
  ) {
    super(message);
    this.name = "ApiCallError";
  }
}

/** What the session flow needs from the API (a fake can stand in for tests). */
export interface SessionApi {
  startSession(platform: Platform, abOrder?: AbOrder): Promise<{ session_id: string; ab_order: AbOrder }>;
  /** "failed" (network, 5xx) may be sent again later; "rejected" (4xx) would be refused again. */
  postSurvey(answers: SurveyAnswerInput[]): Promise<SendResult>;
  signup(email: string): Promise<boolean>;
}

export interface PlayerApiOptions {
  token: string;
  fetch?: typeof fetch;
  clock?: Clock;
  /** Prefix of the API paths. Empty on the site itself. */
  baseUrl?: string;
}

const retriable = (status: number): boolean => status === 408 || status === 429 || status >= 500;

export class PlayerApi implements SessionApi {
  sessionId: string | null = null;
  private readonly token: string;
  private readonly fetchImpl: typeof fetch;
  private readonly clock: Clock;
  private readonly baseUrl: string;

  constructor(options: PlayerApiOptions) {
    this.token = options.token;
    // Bound, so a window.fetch passed in keeps its `this`.
    this.fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
    this.clock = options.clock ?? systemClock;
    this.baseUrl = options.baseUrl ?? "";
  }

  /** POST /api/session. In development the server honors `abOrder`; in production it alternates. */
  async startSession(platform: Platform, abOrder?: AbOrder): Promise<{ session_id: string; ab_order: AbOrder }> {
    const body = abOrder === undefined ? { platform } : { platform, ab_order: abOrder };
    const { result, response } = await this.post("/api/session", body, { withSession: false });
    if (result !== "ok" || response === null) {
      throw new ApiCallError(response?.status ?? null, `session not started (${response?.status ?? "network error"})`);
    }
    const json = (await response.json().catch(() => null)) as { session_id?: unknown; ab_order?: unknown } | null;
    if (typeof json?.session_id !== "string" || !isUuid(json.session_id) || !isOneOf(AB_ORDERS, json.ab_order)) {
      throw new ApiCallError(response.status, "unexpected answer from /api/session");
    }
    this.sessionId = json.session_id;
    return { session_id: json.session_id, ab_order: json.ab_order };
  }

  /** POST /api/events with keepalive, so a batch sent while the page closes still arrives. */
  async postEvents(events: EventInput[]): Promise<SendResult> {
    return (await this.post("/api/events", { events }, { keepalive: true })).result;
  }

  /** With keepalive, like events: answers sent again while the page closes still arrive. */
  async postSurvey(answers: SurveyAnswerInput[]): Promise<SendResult> {
    return (await this.post("/api/survey", { answers }, { keepalive: true })).result;
  }

  async signup(email: string): Promise<boolean> {
    return (await this.post("/api/signup", { email })).result === "ok";
  }

  private async post(
    path: string,
    body: unknown,
    options: { keepalive?: boolean; withSession?: boolean } = {},
  ): Promise<{ result: SendResult; response: Response | null }> {
    const headers: Record<string, string> = { "content-type": "application/json", [TOKEN_HEADER]: this.token };
    if (options.withSession !== false) {
      if (this.sessionId === null) return { result: "rejected", response: null };
      headers[SESSION_HEADER] = this.sessionId;
    }
    const init: RequestInit = { method: "POST", headers, body: JSON.stringify(body), keepalive: options.keepalive === true };
    let last: Response | null = null;
    for (let attempt = 1; attempt <= 2; attempt += 1) {
      try {
        last = await this.fetchImpl(`${this.baseUrl}${path}`, init);
        if (last.ok) return { result: "ok", response: last };
        if (!retriable(last.status)) return { result: "rejected", response: last };
      } catch {
        last = null;
      }
      if (attempt === 1) await sleep(this.clock, RETRY_DELAY_MS);
    }
    return { result: "failed", response: last };
  }
}
