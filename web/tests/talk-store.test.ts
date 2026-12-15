/**
 * Rate limits of /api/talk (PRD 14.7) and talk transcripts (PRD 14.8, 17.4) in both stores: the
 * MemoryStore and the PgStore, whose SQL runs on PGlite through the Neon driver.
 */

import { neon } from "@neondatabase/serverless";
import { afterEach, describe, expect, it, vi } from "vitest";
import { POST as postTalk } from "@/app/api/talk/route";
import { MemoryStore, setStoreForTests, type Store, type TalkCallLimits, type TranscriptInput } from "@/lib/server/db";
import { clearManifestCache } from "@/lib/server/story";
import { startSession, useStore } from "./helpers/api";
import { FAKE_DATABASE_URL, storeBackends } from "./helpers/neon-pglite";
import { chatAnswer, fakeNetwork, META, talkRequest, useTalkEnv } from "./helpers/talk";

afterEach(() => {
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const T0 = new Date(Date.UTC(2026, 11, 20, 18, 0, 0));
const at = (seconds: number): Date => new Date(T0.getTime() + seconds * 1000);
const limits = (now: Date, extra: Partial<TalkCallLimits> = {}): TalkCallLimits => ({ perSession: 30, perMinute: 6, exempt: false, now, ...extra });
const call = { node: "bastien", data: { mode: "text", turn: 0, status: "pending" } };

/** The transcripts of a session, from either store (the PgStore through the Neon driver on PGlite). */
async function transcriptsOf(store: Store, sessionId: string): Promise<TranscriptInput[]> {
  if (store instanceof MemoryStore) return store.transcriptsOf(sessionId);
  const rows = await neon(FAKE_DATABASE_URL)`select node, turn, text, intent from transcripts where session_id = ${sessionId}::uuid`;
  return rows.map((row) => ({ node: String(row.node), turn: Number(row.turn), text: String(row.text), intent: String(row.intent) }));
}

describe.each(storeBackends())("$name", (backend) => {
  it("allows 6 calls a minute, then refuses with the seconds to wait", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    for (let i = 0; i < 6; i += 1) {
      expect((await store.reserveTalkCall(id, call, limits(at(i * 5)))).ok).toBe(true);
    }
    expect(await store.reserveTalkCall(id, call, limits(at(30)))).toEqual({ ok: false, limit: "minute", retryAfterSeconds: 30 });
    expect(await store.reserveTalkCall(id, call, limits(at(59.5)))).toEqual({ ok: false, limit: "minute", retryAfterSeconds: 1 });
    // The first call (at 0 s) leaves the window after 60 s.
    expect((await store.reserveTalkCall(id, call, limits(at(60)))).ok).toBe(true);
  });

  it("allows 30 calls per session", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    for (let i = 0; i < 30; i += 1) {
      expect((await store.reserveTalkCall(id, call, limits(at(i * 60)))).ok, `call ${i + 1}`).toBe(true);
    }
    expect(await store.reserveTalkCall(id, call, limits(at(3600)))).toEqual({ ok: false, limit: "session", retryAfterSeconds: null });
    // Another session of the same tester has its own count.
    const other = await store.createSession({ tester: "T01", platform: "ios" });
    expect((await store.reserveTalkCall(other.id, call, limits(at(3600)))).ok).toBe(true);
  });

  it("never lets calls sent together pass the limit", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    const results = await Promise.all(Array.from({ length: 10 }, () => store.reserveTalkCall(id, call, limits(T0))));
    expect(results.filter((result) => result.ok)).toHaveLength(6);
  });

  it("records every call of an exempt (EVAL) tester and refuses none", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "EVAL01", platform: "desktop" });
    for (let i = 0; i < 40; i += 1) {
      expect((await store.reserveTalkCall(id, call, limits(T0, { exempt: true }))).ok).toBe(true);
    }
    const rows = await store.readReportRows();
    expect(rows.events.filter((event) => event.type === "talk_call")).toHaveLength(40);
  });

  it("stores each call as a talk_call event, then replaces its data with the result", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "android" });
    const reservation = await store.reserveTalkCall(id, call, limits(T0));
    if (!reservation.ok) throw new Error("refused");
    const result = { mode: "text", turn: 0, intent: "order", confidence: 0.9, fallback: false, latency_ms: { stt: null, llm: 812, total: 840 } };
    await store.finishTalkCall(id, reservation.id, result);
    const other = await store.createSession({ tester: "T02", platform: "ios" });
    await store.finishTalkCall(other.id, reservation.id, { stolen: true });

    const [event] = (await store.readReportRows()).events;
    expect(event).toMatchObject({ session_id: id, type: "talk_call", node: "bastien", variant: null, t_client: null, data: result });
    expect(event?.t_server.getTime()).toBe(T0.getTime());
  });

  it("keeps a transcript only when the session opted in", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    const transcript = { node: "bastien", turn: 1, text: "Pourquoi tu refuses ?", intent: "open_question" };
    expect(await store.saveTranscript(id, transcript)).toBe(false);
    await store.recordEvents(id, [{ t_client: T0.getTime(), type: "consent", variant: null, node: null, data: { transcripts: true } }]);
    expect(await store.saveTranscript(id, transcript)).toBe(true);
  });

  it("records a call of /api/talk and its transcript through the route", async () => {
    const store = useStore(await backend.make());
    useTalkEnv();
    clearManifestCache();
    const network = fakeNetwork();
    network.chat = () => chatAnswer({ intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" });
    const { id, headers } = await startSession();
    await store.recordEvents(id, [{ t_client: T0.getTime(), type: "consent", variant: null, node: null, data: { transcripts: true } }]);

    const response = await postTalk(talkRequest({ meta: { ...META, turn: 2 }, text: "Pourquoi tu refuses ?" }, headers));
    expect(response.status).toBe(200);
    const events = (await store.readReportRows()).events.filter((event) => event.type === "talk_call");
    expect(events).toHaveLength(1);
    expect(events[0]?.data).toMatchObject({ mode: "text", turn: 2, intent: "open_question", fallback: false });
    expect(await transcriptsOf(store, id)).toEqual([{ node: "bastien", turn: 2, text: "Pourquoi tu refuses ?", intent: "open_question" }]);
  });
});
