/**
 * lib/player/events.ts and lib/player/api.ts: batching, flush triggers, retries, headers and
 * keepalive, checked against the real API routes.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStoreForTests } from "@/lib/server/db";
import { SESSION_HEADER as SERVER_SESSION_HEADER, TOKEN_HEADER as SERVER_TOKEN_HEADER } from "@/lib/server/http";
import type { EventInput } from "@/lib/server/contract";
import { ApiCallError, PlayerApi, RETRY_DELAY_MS, SESSION_HEADER, TOKEN_HEADER, type SendResult } from "@/lib/player/api";
import { EventQueue, FLUSH_DELAY_MS, FLUSH_SIZE, MAX_BATCH_BYTES, RETRY_LATER_MS, takeBatch } from "@/lib/player/events";
import { useMemoryStore } from "./helpers/api";
import { settle } from "./helpers/fake-audio";
import { routeFetch } from "./helpers/route-fetch";

const NOW = Date.UTC(2026, 11, 15, 10, 0, 0);

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});

afterEach(() => {
  vi.useRealTimers();
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

const event = (i: number, data: Record<string, unknown> = {}): EventInput => ({
  t_client: NOW + i,
  type: "segment_start",
  variant: "rich",
  node: "intro",
  data,
});

/** A queue whose sends are recorded and answered by `answer`. */
function recordingQueue(answer: (batch: EventInput[]) => SendResult = () => "ok") {
  const batches: EventInput[][] = [];
  const queue = new EventQueue({
    send: async (batch) => {
      batches.push(batch);
      return answer(batch);
    },
  });
  return { queue, batches };
}

describe("takeBatch", () => {
  it("takes at most 100 events", () => {
    const queue = Array.from({ length: 250 }, (_, i) => event(i));
    expect(takeBatch(queue)).toHaveLength(100);
    expect(queue).toHaveLength(150);
  });

  it("stays under the size limit the server accepts", () => {
    const big = "x".repeat(1900);
    const queue = Array.from({ length: 100 }, (_, i) => event(i, { message: big }));
    const batch = takeBatch(queue);
    expect(batch.length).toBeLessThan(100);
    expect(new TextEncoder().encode(JSON.stringify({ events: batch })).length).toBeLessThanOrEqual(MAX_BATCH_BYTES);
  });

  it("always takes at least one event", () => {
    expect(takeBatch([event(0, { message: "x".repeat(1900) })], 100)).toHaveLength(1);
  });
});

describe("EventQueue", () => {
  it("holds events until the session exists, then sends them", async () => {
    const { queue, batches } = recordingQueue();
    queue.log({ type: "session_start" });
    await vi.advanceTimersByTimeAsync(FLUSH_DELAY_MS * 2);
    expect(batches).toEqual([]);
    queue.enable();
    await settle();
    expect(batches).toEqual([[{ t_client: NOW, type: "session_start", variant: null, node: null, data: {} }]]);
  });

  it("sends a batch 5 seconds after the first waiting event", async () => {
    const { queue, batches } = recordingQueue();
    queue.enable();
    queue.log({ type: "pause", variant: "plain", node: "intro", data: { reason: "button" } });
    await vi.advanceTimersByTimeAsync(1000);
    queue.log({ type: "resume", variant: "plain", node: "intro" });
    await vi.advanceTimersByTimeAsync(FLUSH_DELAY_MS - 1001);
    expect(batches).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(1);
    expect(batches.map((batch) => batch.map((item) => item.type))).toEqual([["pause", "resume"]]);
  });

  it("sends at once when 50 events wait", async () => {
    const { queue, batches } = recordingQueue();
    queue.enable();
    for (let i = 0; i < FLUSH_SIZE; i += 1) queue.log({ type: "segment_start", variant: "rich", node: "intro" });
    await settle();
    expect(batches).toHaveLength(1);
    expect(batches[0]).toHaveLength(FLUSH_SIZE);
  });

  it("sends everything when the page is hidden or closed", async () => {
    const { queue, batches } = recordingQueue();
    const win = new EventTarget();
    const doc = Object.assign(new EventTarget(), { visibilityState: "visible" as DocumentVisibilityState });
    const detach = queue.attachPageLifecycle(win, doc);
    queue.enable();
    queue.log({ type: "pause", variant: "rich", node: "intro" });
    doc.visibilityState = "hidden";
    doc.dispatchEvent(new Event("visibilitychange"));
    expect(batches).toHaveLength(1);
    queue.log({ type: "resume", variant: "rich", node: "intro" });
    win.dispatchEvent(new Event("pagehide"));
    expect(batches).toHaveLength(2);
    detach();
    queue.log({ type: "pause", variant: "rich", node: "intro" });
    win.dispatchEvent(new Event("pagehide"));
    expect(batches).toHaveLength(2);
  });

  it("puts a failed batch back and tries again later, keeping the order", async () => {
    let fail = true;
    const { queue, batches } = recordingQueue(() => (fail ? "failed" : "ok"));
    queue.enable();
    queue.log({ type: "pause", variant: "rich", node: "intro" });
    await queue.flush();
    expect(queue.pending).toBe(1);
    queue.log({ type: "resume", variant: "rich", node: "intro" });
    fail = false;
    await vi.advanceTimersByTimeAsync(RETRY_LATER_MS);
    expect(batches.at(-1)?.map((item) => item.type)).toEqual(["pause", "resume"]);
    expect(queue.pending).toBe(0);
  });

  it("drops a batch the server refuses, which would be refused again", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    const { queue, batches } = recordingQueue(() => "rejected");
    queue.enable();
    queue.log({ type: "pause", variant: "rich", node: "intro" });
    await queue.flush();
    expect(batches).toHaveLength(1);
    expect(queue.pending).toBe(0);
    expect(warn).toHaveBeenCalledOnce();
  });

  it("never throws from log(), even when sending throws", async () => {
    const queue = new EventQueue({
      send: async () => {
        throw new Error("boom");
      },
    });
    queue.enable();
    expect(() => queue.log({ type: "pause", variant: "rich", node: "intro" })).not.toThrow();
    await queue.flush();
    expect(queue.pending).toBe(1);
  });
});

describe("PlayerApi against the real routes", () => {
  it("uses the server's header names", () => {
    expect(TOKEN_HEADER).toBe(SERVER_TOKEN_HEADER);
    expect(SESSION_HEADER).toBe(SERVER_SESSION_HEADER);
  });

  it("starts a session with the token and sends events and answers with the session header and keepalive", async () => {
    const store = useMemoryStore();
    const routes = routeFetch();
    const api = new PlayerApi({ token: "k7f3", fetch: routes.fetch });
    const started = await api.startSession("android", "rich-plain");
    expect(started.ab_order).toBe("rich-plain");
    expect(routes.calls[0]).toMatchObject({ path: "/api/session", status: 201, body: { platform: "android", ab_order: "rich-plain" } });
    expect(routes.calls[0]?.headers).toEqual({ "content-type": "application/json", [TOKEN_HEADER]: "k7f3" });

    const events = new EventQueue({ send: (batch) => api.postEvents(batch) });
    events.enable();
    events.log({ type: "headphone_check", data: { result: "retry_pass" } });
    events.log({ type: "consent", data: { transcripts: false } });
    await events.flush();
    expect(routes.calls[1]).toMatchObject({ path: "/api/events", status: 204, keepalive: true });
    expect(routes.calls[1]?.headers[SESSION_HEADER]).toBe(started.session_id);
    expect(await store.getSession(started.session_id)).toMatchObject({ platform: "android", headphone_check: "retry_pass" });

    expect(await api.postSurvey([{ variant: "rich", question: "q1", answer: 4 }])).toBe("ok");
    expect(await api.signup("Someone@Example.org")).toBe(true);
    expect(routes.calls.slice(2).map((call) => [call.path, call.status, call.keepalive])).toEqual([
      ["/api/survey", 204, true], // answers sent again while the page closes still arrive
      ["/api/signup", 204, false],
    ]);
  });

  it("throws when the token is not valid", async () => {
    useMemoryStore();
    const api = new PlayerApi({ token: "nope", fetch: routeFetch().fetch });
    await expect(api.startSession("ios")).rejects.toBeInstanceOf(ApiCallError);
    expect(api.sessionId).toBeNull();
  });

  it("does not send events before the session exists", async () => {
    const calls: string[] = [];
    const api = new PlayerApi({
      token: "k7f3",
      fetch: (async (input: RequestInfo | URL) => {
        calls.push(String(input));
        return new Response(null, { status: 204 });
      }) as typeof fetch,
    });
    expect(await api.postEvents([event(0)])).toBe("rejected");
    expect(calls).toEqual([]);
  });
});

describe("PlayerApi retries", () => {
  function scripted(statuses: (number | "network")[]) {
    const calls: number[] = [];
    const api = new PlayerApi({
      token: "k7f3",
      fetch: (async () => {
        const next = statuses[calls.length] ?? 204;
        calls.push(calls.length);
        if (next === "network") throw new TypeError("Failed to fetch");
        return new Response(null, { status: next });
      }) as typeof fetch,
    });
    api.sessionId = "00000000-0000-4000-8000-000000000000";
    return { api, calls };
  }

  it("retries once after a network error or a 5xx, one second later", async () => {
    const { api, calls } = scripted(["network", 204]);
    const result = api.postEvents([event(0)]);
    await settle();
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(RETRY_DELAY_MS);
    expect(await result).toBe("ok");
    expect(calls).toHaveLength(2);

    const twice = scripted([503, 502, 204]);
    const failed = twice.api.postSurvey([{ variant: null, question: "q3", answer: "none" }]);
    await vi.advanceTimersByTimeAsync(RETRY_DELAY_MS);
    expect(await failed).toBe("failed");
    expect(twice.calls).toHaveLength(2);
  });

  it("does not retry a 400", async () => {
    const { api, calls } = scripted([400]);
    expect(await api.postEvents([event(0)])).toBe("rejected");
    expect(calls).toHaveLength(1);
  });
});
