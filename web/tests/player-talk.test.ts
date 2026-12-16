/**
 * lib/player/session.ts, talk scenes in phase 2 (PRD 8.2, 14.4, 14.6, M5): the microphone, the text
 * field and the tap options; the thinking clip; the /api/talk call with its meta; the reply; the
 * 6 second limit and the other fallbacks; a refused microphone; the talk events. The player's
 * requests go through the real API routes (memory store), so every event is checked by the server.
 * Most tests answer /api/talk with a fixed classification; one sends the recorder's WAV to the real
 * route with fake AI providers.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { encodeWav, RecorderError, type RecorderErrorCode, type RecorderPort, type Recording } from "@/lib/audio/recorder";
import { PlayerApi } from "@/lib/player/api";
import { EventQueue } from "@/lib/player/events";
import { storyFromManifest } from "@/lib/player/load";
import { PlayerSession, RECORDER_MAX_SECONDS, TALK_TIMEOUT_MS, type SessionView, type TalkView } from "@/lib/player/session";
import type { Phase } from "@/lib/player/survey";
import type { Manifest } from "@/lib/runtime/manifest";
import type { TalkResponse } from "@/lib/server/contract";
import { setStoreForTests, type MemoryStore } from "@/lib/server/db";
import { clearManifestCache } from "@/lib/server/story";
import type { ReportEvent } from "@/lib/report/types";
import { freshManifest } from "./fixtures/ep00-mini.manifest";
import { useMemoryStore } from "./helpers/api";
import { FakeAudioPort, settle } from "./helpers/fake-audio";
import { readTalkForm, routeFetch, type RoutedCall, type TalkForm } from "./helpers/route-fetch";
import { chatAnswer, fakeNetwork, MANIFEST_URL, useTalkEnv } from "./helpers/talk";

const NOW = Date.UTC(2026, 11, 15, 10, 0, 0);

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});

afterEach(() => {
  vi.useRealTimers();
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

/** A recorder that records a fixed second of sound, or refuses as the browser would. */
class FakeRecorder implements RecorderPort {
  supported = true;
  readonly log: string[] = [];
  refuse: RecorderErrorCode | null = null;
  level: ((level: number) => void) | undefined;
  readonly wav = encodeWav(new Float32Array(16_000).fill(0.1));

  start(onLevel?: (level: number) => void): Promise<void> {
    this.log.push("start");
    if (this.refuse !== null) return Promise.reject(new RecorderError(this.refuse, `${this.refuse} by the fake`));
    this.level = onLevel;
    return Promise.resolve();
  }

  stop(): Promise<Recording> {
    this.log.push("stop");
    return Promise.resolve({ wav: this.wav, seconds: 1 });
  }

  cancel(): void {
    this.log.push("cancel");
  }
}

/** What the fake /api/talk answers: a response, or a failure. */
type TalkReply = Response | "network" | "hang" | { delayMs: number; response: Response };

interface TalkCall {
  form: TalkForm;
  headers: Record<string, string>;
  signal: AbortSignal | null;
}

interface Harness {
  session: PlayerSession;
  audio: FakeAudioPort;
  recorder: FakeRecorder;
  store: MemoryStore;
  calls: RoutedCall[];
  talkCalls: TalkCall[];
  events: EventQueue;
}

interface HarnessOptions {
  phase?: Phase;
  recorder?: FakeRecorder | null;
  /** Answer of /api/talk for each call; without it, calls go to the real route. */
  talk?: (form: TalkForm, call: number) => TalkReply;
  /** The published manifest; the fixture by default. */
  manifest?: Manifest;
}

function answer(fields: Partial<TalkResponse>): Response {
  const body: TalkResponse = {
    transcript: "",
    intent: null,
    confidence: 0,
    quote: "",
    latency_ms: { stt: null, llm: 300, total: 320 },
    fallback: false,
    reason: null,
    guards: [],
    ...fields,
  };
  return Response.json(body);
}

function harness(options: HarnessOptions = {}): Harness {
  const store = useMemoryStore();
  const routes = routeFetch();
  const talkCalls: TalkCall[] = [];
  const fetchImpl = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const path = new URL(String(input), "http://localhost").pathname;
    if (path !== "/api/talk" || options.talk === undefined) return routes.fetch(input, init);
    const form = await readTalkForm(init.body as FormData);
    talkCalls.push({ form, headers: { ...(init.headers as Record<string, string>) }, signal: init.signal ?? null });
    const reply = options.talk(form, talkCalls.length);
    if (reply === "network") throw new TypeError("Failed to fetch");
    if (reply === "hang") return new Promise<Response>(() => undefined);
    if (reply instanceof Response) return reply;
    await new Promise((resolve) => setTimeout(resolve, reply.delayMs));
    return reply.response;
  }) as typeof fetch;
  const api = new PlayerApi({ token: "k7f3", fetch: fetchImpl });
  const events = new EventQueue({ send: (batch) => api.postEvents(batch) });
  const audio = new FakeAudioPort();
  const recorder = options.recorder === undefined ? new FakeRecorder() : options.recorder;
  const session = new PlayerSession({
    loadStory: async () => storyFromManifest(options.manifest ?? freshManifest(), MANIFEST_URL),
    audio,
    api,
    events,
    phase: options.phase ?? 2,
    platform: "android",
    abOrder: "plain-rich",
    random: () => 0.2,
    recorder: recorder ?? undefined,
  });
  return { session, audio, recorder: recorder ?? new FakeRecorder(), store, calls: routes.calls, talkCalls, events };
}

function talkView(h: Harness): TalkView {
  const current: SessionView = h.session.view;
  if (current.screen !== "talk") throw new Error(`expected the talk screen, got ${current.screen}`);
  return current;
}

/** Accueil to the talk scene of Version 1 (plain), by the bridge: flags clue_lantern. Bastien has spoken. */
async function toTalk(h: Harness, transcripts = true): Promise<void> {
  await h.session.load();
  await h.session.begin();
  await settle();
  h.session.answerHeadphones("left");
  await settle();
  h.session.answerHeadphones("right");
  h.session.acceptConsent(transcripts);
  await settle();
  await h.audio.finishSegment(); // intro
  h.session.choose(0);
  await settle();
  await h.audio.finishSegment(); // bridge
  await h.audio.finishSegment(); // lock: the talk starts
}

function tap(h: Harness, intent: string): void {
  const option = talkView(h).options.find((candidate) => candidate.intent === intent);
  if (option === undefined) throw new Error(`no visible option for ${intent}`);
  expect(h.session.tapOption(option.index)).toBe(true);
}

async function events(h: Harness): Promise<ReportEvent[]> {
  await h.events.flush();
  await settle();
  return (await h.store.readReportRows()).events;
}

const ofType = (rows: ReportEvent[], type: string) => rows.filter((event) => event.type === type).map((event) => event.data);

describe("PlayerSession phase 2: voice and text in the talk scene", () => {
  it("records, plays the thinking clip at once, sends the WAV with the talk's state, then plays the reply", async () => {
    const h = harness({
      talk: (form, call) =>
        call === 1
          ? { delayMs: 1200, response: answer({ transcript: "Pourquoi tu refuses ? Il s'est passé quelque chose ?", intent: "open_question", confidence: 0.92 }) }
          : answer({ transcript: form.text ?? "", intent: "fit_proposal", confidence: 0.81 }),
    });
    await toTalk(h);
    expect(talkView(h)).toMatchObject({
      modes: ["voice", "text", "tap"],
      panel: "voice",
      voice: "idle",
      waiting: false,
      thinking: false,
      notice: null,
    });

    expect(h.session.startRecording()).toBe(true);
    expect(talkView(h).voice).toBe("starting");
    await settle();
    expect(talkView(h).voice).toBe("recording");
    expect(h.audio.log.at(-1)).toBe("duck -6");
    h.recorder.level?.(0.7);
    await vi.advanceTimersByTimeAsync(3000);
    expect(h.session.recordingStatus()).toEqual({ seconds: 3, maxSeconds: 20, level: 0.7 });
    expect(h.session.tapOption(0)).toBe(false); // the options are not on screen
    expect(h.session.handleKey("1")).toBe(false);

    expect(h.session.stopRecording()).toBe(true);
    // The loop comes back up and the thinking clip starts before the server answers.
    expect(h.audio.log.slice(-2)).toEqual(["duck 0", "clip bastien.thinking.plain"]);
    expect(talkView(h)).toMatchObject({ voice: "idle", waiting: true, thinking: true });
    expect(h.session.recordingStatus()).toBeNull();
    await settle();
    expect(h.talkCalls).toHaveLength(1);
    const first = h.talkCalls[0] as TalkCall;
    expect(first.form.meta).toEqual({ story_id: "ep00-la-crue", node: "bastien", turn: 0, flags: ["clue_lantern"], history: [] });
    expect(first.form.audio).toEqual(h.recorder.wav);
    expect(first.form.text).toBeUndefined();
    expect(first.headers).toMatchObject({ "x-earscape-token": "k7f3", "x-earscape-session": expect.any(String) });
    expect(first.headers["content-type"]).toBeUndefined(); // fetch adds the multipart boundary

    await vi.advanceTimersByTimeAsync(1200);
    // The reply cuts the thinking clip as soon as the answer is there.
    expect(h.audio.pendingClips).toEqual(["bastien.thinking.plain", "bastien.r_reveal.plain"]);
    expect(talkView(h)).toMatchObject({ waiting: true, thinking: false, caption: { who: "Bastien", text: "Ce qui me retient ? Lise. Ma fille." } });
    await h.audio.finishClip();
    await h.audio.finishClip();
    expect(talkView(h)).toMatchObject({ panel: "voice", waiting: false, voice: "idle" });

    // Turn 2, typed: the history carries what was said and the reply it got.
    expect(h.session.showTalkInput("text")).toBe(true);
    expect(talkView(h).panel).toBe("text");
    expect(h.session.sendText("   ")).toBe(false);
    expect(h.session.sendText("  On sonne la cloche du moulin pour prévenir Lise, et après tu ouvres.  ")).toBe(true);
    expect(h.audio.log.at(-1)).toBe("clip bastien.thinking.plain");
    await settle();
    expect(h.talkCalls[1]?.form).toEqual({
      meta: {
        story_id: "ep00-la-crue",
        node: "bastien",
        turn: 1,
        flags: ["clue_lantern", "need_found"],
        history: [{ input: "Pourquoi tu refuses ? Il s'est passé quelque chose ?", reply: "r_reveal" }],
      },
      text: "On sonne la cloche du moulin pour prévenir Lise, et après tu ouvres.",
    });
    expect(h.audio.pendingClips.at(-1)).toBe("bastien.r_accept.plain");
    await h.audio.finishClip();
    await h.audio.finishClip();
    expect(h.session.view).toMatchObject({ screen: "listen", node: "end-success" });

    const rows = await events(h);
    expect(h.calls.filter((call) => call.status >= 300)).toEqual([]);
    expect(ofType(rows, "talk_turn")).toEqual([
      { mode: "voice", input: "open_question", intent: "open_question", else_applied: false, turn: 1, confidence: 0.92, latency_ms: 1200 },
      { mode: "text", input: "fit_proposal", intent: "fit_proposal", else_applied: false, turn: 1, confidence: 0.81, latency_ms: 0 },
    ]);
    expect(ofType(rows, "talk_outcome")).toEqual([{ outcome: "success", turns: 1 }]);
    expect(ofType(rows, "talk_fallback")).toEqual([]);
    // Nothing the listener said or typed is in the events (PRD 17.4).
    expect(JSON.stringify(rows)).not.toContain("cloche");
    expect(JSON.stringify(rows)).not.toContain("refuses");
  });

  it("keeps the input the listener picked for the next turns of the talk, and starts the next talk with the microphone", async () => {
    const h = harness({ talk: (form) => answer({ transcript: form.text ?? "", intent: "order", confidence: 0.9 }) });
    await toTalk(h);
    expect(h.session.showTalkInput("tap")).toBe(true);
    tap(h, "order");
    await settle();
    await h.audio.finishClip();
    expect(talkView(h)).toMatchObject({ panel: "tap", waiting: false });
    expect(h.session.handleKey("1")).toBe(true); // keys pick options when they are on screen
    await settle();
    await h.audio.finishClip();
    expect(h.session.showTalkInput("text")).toBe(true);
    expect(h.session.sendText("Ouvre, je te dis.")).toBe(true);
    await settle();
    await h.audio.finishClip(); // thinking
    await h.audio.finishClip(); // r_order: the third turn ends the talk
    await h.audio.finishSegment(); // end-failure
    h.session.continueAfterEnding();
    h.session.answer(3);
    h.session.answer(3);
    await settle();
    await h.audio.finishSegment();
    h.session.choose(0);
    await settle();
    await h.audio.finishSegment();
    await h.audio.finishSegment();
    expect(talkView(h)).toMatchObject({ version: 2, panel: "voice", modes: ["voice", "text", "tap"] });
    const rows = await events(h);
    expect(ofType(rows, "talk_turn").map((data) => data.mode)).toEqual(["tap", "tap", "text"]);
    expect(h.talkCalls.map((call) => (call.form.meta as { history: unknown[] }).history)).toEqual([
      [
        { input: "Lui ordonner d'ouvrir la vanne", reply: "r_order" },
        { input: "Lui ordonner d'ouvrir la vanne", reply: "r_order" },
      ],
    ]);
  });

  it("shows the tap options for this turn after 6 seconds without an answer, and ignores the late answer", async () => {
    const h = harness({ talk: () => ({ delayMs: 10_000, response: answer({ transcript: "Ouvre", intent: "fit_proposal", confidence: 0.9 }) }) });
    await toTalk(h);
    h.session.showTalkInput("text");
    h.session.sendText("Je vais chercher ta fille au moulin.");
    await vi.advanceTimersByTimeAsync(TALK_TIMEOUT_MS - 1);
    expect(talkView(h)).toMatchObject({ thinking: true, panel: "text" });
    await vi.advanceTimersByTimeAsync(1);
    expect(talkView(h)).toMatchObject({ panel: "tap", notice: "fallback", waiting: false, thinking: false });
    expect(h.talkCalls[0]?.signal?.aborted).toBe(true);
    // This turn stays on the tap options.
    expect(h.session.showTalkInput("text")).toBe(false);
    expect(h.session.showTalkInput("voice")).toBe(false);
    await vi.advanceTimersByTimeAsync(10_000);
    expect(h.audio.pendingClips).toEqual(["bastien.thinking.plain"]); // the late fit_proposal is not played
    await h.audio.finishClip();
    tap(h, "open_question");
    await settle();
    await h.audio.finishClip();
    // The next turn is back to the field the listener chose.
    expect(talkView(h)).toMatchObject({ panel: "text", notice: null });

    const rows = await events(h);
    expect(ofType(rows, "talk_fallback")).toEqual([{ mode: "text", reason: "timeout", turn: 0, latency_ms: 6000 }]);
    expect(ofType(rows, "talk_turn").map((data) => [data.mode, data.intent])).toEqual([["tap", "open_question"]]);
  });

  it.each([
    ["fallback: true from the server", () => answer({ fallback: true, reason: "not_configured" }), { reason: "not_configured", status: 200 }],
    ["fallback: true after a provider error", () => answer({ fallback: true, reason: "llm_failed" }), { reason: "llm_failed", status: 200 }],
    ["a server error", () => new Response("{}", { status: 500 }), { reason: "http_error", status: 500 }],
    ["the rate limit", () => new Response("{}", { status: 429 }), { reason: "rate_limited", status: 429 }],
    ["no network", () => "network" as const, { reason: "network_error" }],
    ["an answer that is not a TalkResponse", () => Response.json({ intent: 3 }), { reason: "bad_answer", status: 200 }],
    ["an intent the talk does not know", () => answer({ intent: "dance", confidence: 0.9 }), { reason: "bad_answer", status: 200 }],
  ])("shows the tap options after %s, and logs why", async (_name, reply, logged) => {
    const h = harness({ talk: reply });
    await toTalk(h);
    h.session.startRecording();
    await settle();
    h.session.stopRecording();
    await settle();
    expect(talkView(h)).toMatchObject({ panel: "tap", notice: "fallback", waiting: false });
    const rows = await events(h);
    expect(ofType(rows, "talk_fallback")).toEqual([{ mode: "voice", turn: 0, latency_ms: 0, ...logged }]);
    expect(ofType(rows, "talk_turn")).toEqual([]);
  });

  it("plays the not_understood line without using a turn, and logs the server's reason", async () => {
    const h = harness({ talk: () => answer({ transcript: "Euh", intent: "not_understood", confidence: 0, reason: "too_short" }) });
    await toTalk(h);
    h.session.startRecording();
    await settle();
    h.session.stopRecording();
    await settle();
    expect(h.audio.pendingClips.at(-1)).toBe("bastien.not_understood.plain");
    await h.audio.finishClip();
    await h.audio.finishClip();
    expect(talkView(h)).toMatchObject({ panel: "voice", waiting: false });
    const rows = await events(h);
    expect(ofType(rows, "talk_turn")).toEqual([
      { mode: "voice", input: "not_understood", intent: "not_understood", else_applied: false, turn: 0, confidence: 0, latency_ms: 0, reason: "too_short" },
    ]);
  });

  it("sends the built-in not_understood line in the history, but never mixes it up with a reply of that name", async () => {
    const said = (form: TalkForm, call: number): Response =>
      call === 1
        ? answer({ transcript: "Euh", intent: "not_understood", confidence: 0, reason: "too_short" })
        : answer({ transcript: form.text ?? "", intent: "village", confidence: 0.9 });
    const play = async (h: Harness): Promise<unknown[]> => {
      await toTalk(h);
      h.session.startRecording();
      await settle();
      h.session.stopRecording();
      await settle();
      await h.audio.finishClip();
      await h.audio.finishClip();
      expect(h.session.showTalkInput("tap")).toBe(true);
      tap(h, "order");
      await settle();
      await h.audio.finishClip();
      expect(h.session.showTalkInput("text")).toBe(true);
      expect(h.session.sendText("Le village va être noyé")).toBe(true);
      await settle();
      return (h.talkCalls[1]?.form.meta as { history: unknown[] }).history;
    };

    const usual = harness({ talk: said });
    expect(await play(usual)).toEqual([
      { input: "Euh", reply: "not_understood" },
      { input: "Lui ordonner d'ouvrir la vanne", reply: "r_order" },
    ]);

    // A reply id may be not_understood (only intent ids reserve it, PRD 11.9).
    const manifest = JSON.parse(JSON.stringify(freshManifest()).replaceAll('"r_order"', '"not_understood"')) as Manifest;
    const named = harness({ talk: said, manifest });
    const history = await play(named);
    expect(named.audio.log).toContain("clip bastien.r_order.plain"); // the author's reply, not the built-in line
    // The server reads "not_understood" as the author's reply, so the built-in line is left out.
    expect(history).toEqual([{ input: "Lui ordonner d'ouvrir la vanne", reply: "not_understood" }]);
  });

  it("stops the recording by itself after 20 seconds and sends it", async () => {
    const h = harness({ talk: () => answer({ transcript: "Le village va être noyé", intent: "village", confidence: 0.9 }) });
    await toTalk(h);
    h.session.startRecording();
    await settle();
    await vi.advanceTimersByTimeAsync(RECORDER_MAX_SECONDS * 1000 - 1);
    expect(talkView(h).voice).toBe("recording");
    await vi.advanceTimersByTimeAsync(1);
    expect(h.recorder.log).toEqual(["start", "stop"]);
    expect(h.audio.log).toContain("clip bastien.thinking.plain");
    await settle();
    expect(h.audio.pendingClips.at(-1)).toBe("bastien.r_village.plain");
  });

  it("drops the recording when the listener pauses: microphone released, loop back up, no call", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    await toTalk(h);
    h.session.startRecording();
    await settle();
    await h.session.pause();
    expect(h.recorder.log).toEqual(["start", "cancel"]);
    expect(h.audio.log).toContain("duck 0");
    expect(talkView(h)).toMatchObject({ voice: "idle", paused: true });
    await vi.advanceTimersByTimeAsync(30_000);
    expect(h.talkCalls).toEqual([]);
    await h.session.resume();
    expect(h.session.startRecording()).toBe(true);
  });

  it("drops the recording when the page is hidden: microphone released, loop back up, no call", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    await toTalk(h);
    h.session.startRecording();
    await settle();
    expect(talkView(h).voice).toBe("recording");
    h.session.pageHidden();
    expect(h.recorder.log).toEqual(["start", "cancel"]);
    expect(h.audio.log.at(-1)).toBe("duck 0");
    expect(talkView(h)).toMatchObject({ voice: "idle", waiting: false, panel: "voice" });
    // The 20 second limit does not send anything later.
    await vi.advanceTimersByTimeAsync(30_000);
    expect(h.talkCalls).toEqual([]);
    expect(h.recorder.log).toEqual(["start", "cancel"]);
    // Back on the page, the listener can speak again.
    expect(h.session.startRecording()).toBe(true);
  });

  it("drops a microphone that is still opening when the page is hidden", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    let open: () => void = () => undefined;
    h.recorder.start = () => {
      h.recorder.log.push("start");
      return new Promise((resolve) => (open = resolve));
    };
    await toTalk(h);
    h.session.startRecording();
    expect(talkView(h).voice).toBe("starting");
    h.session.pageHidden();
    expect(talkView(h).voice).toBe("idle");
    open();
    await settle();
    expect(talkView(h).voice).toBe("idle");
    expect(h.recorder.log).toEqual(["start", "cancel", "cancel"]);
    expect(h.audio.log.filter((entry) => entry === "duck -6")).toEqual([]);
  });

  it("lets the listener switch to the text field or the tap options while the microphone permission is still pending", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    let open: () => void = () => undefined;
    h.recorder.start = () => {
      h.recorder.log.push("start");
      return new Promise((resolve) => (open = resolve));
    };
    await toTalk(h);
    expect(h.session.startRecording()).toBe(true);
    expect(talkView(h).voice).toBe("starting");
    // « Je ne peux pas parler »: the pending microphone is dropped, the tap options show.
    expect(h.session.showTalkInput("tap")).toBe(true);
    expect(talkView(h)).toMatchObject({ panel: "tap", voice: "idle", waiting: false });
    expect(h.recorder.log).toEqual(["start", "cancel"]);
    // The permission comes later: the microphone is released at once and nothing records.
    open();
    await settle();
    expect(talkView(h)).toMatchObject({ panel: "tap", voice: "idle" });
    expect(h.recorder.log).toEqual(["start", "cancel", "cancel"]);
    expect(h.audio.log.filter((entry) => entry === "duck -6")).toEqual([]);
    tap(h, "order");
    await settle();
    expect(h.audio.pendingClips.at(-1)).toBe("bastien.r_order.plain");
    // Still not while the microphone records.
    await h.audio.finishClip();
    h.recorder.start = () => Promise.resolve();
    expect(h.session.showTalkInput("voice")).toBe(true);
    expect(h.session.startRecording()).toBe(true);
    await settle();
    expect(talkView(h).voice).toBe("recording");
    expect(h.session.showTalkInput("text")).toBe(false);
  });

  it.each([
    [
      "a pause",
      async (h: Harness) => {
        await h.session.pause();
        await h.session.resume();
      },
    ],
    ["the page being hidden", async (h: Harness) => h.session.pageHidden()],
    [
      "an interruption",
      async (h: Harness) => {
        h.audio.emit({ type: "state", state: "interrupted" });
        h.audio.emit({ type: "state", state: "running" });
      },
    ],
  ])("plays the idle line after a recording dropped by %s (PRD 11.9 step 7)", async (_why, drop) => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    await toTalk(h);
    expect(h.session.startRecording()).toBe(true);
    await settle();
    await vi.advanceTimersByTimeAsync(5_000);
    await drop(h);
    expect(talkView(h)).toMatchObject({ voice: "idle", waiting: false, paused: false });
    await vi.advanceTimersByTimeAsync(24_000); // idle.after is 25 s in the fixture
    expect(h.audio.log).not.toContain("clip bastien.idle.plain");
    await vi.advanceTimersByTimeAsync(2_000);
    expect(h.audio.log).toContain("clip bastien.idle.plain");
  });

  it("keeps a talk call in progress when the page is hidden", async () => {
    const h = harness({ talk: () => ({ delayMs: 1000, response: answer({ transcript: "Ouvre la vanne", intent: "order", confidence: 0.9 }) }) });
    await toTalk(h);
    h.session.showTalkInput("text");
    h.session.sendText("Ouvre la vanne");
    h.session.pageHidden();
    await vi.advanceTimersByTimeAsync(1000);
    expect(h.audio.pendingClips.at(-1)).toBe("bastien.r_order.plain");
  });

  it("drops a recording that opens after an interruption", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    let open: () => void = () => undefined;
    h.recorder.start = () => {
      h.recorder.log.push("start");
      return new Promise((resolve) => (open = resolve));
    };
    await toTalk(h);
    h.session.startRecording();
    h.audio.emit({ type: "state", state: "interrupted" });
    expect(talkView(h)).toMatchObject({ voice: "idle", interrupted: true });
    open();
    await settle();
    expect(talkView(h).voice).toBe("idle");
    expect(h.recorder.log).toEqual(["start", "cancel", "cancel"]);
    expect(h.audio.log.filter((entry) => entry.startsWith("duck"))).toEqual(["duck 0"]);
  });

  it.each([
    ["denied", "mic_denied"],
    ["unavailable", "mic_unavailable"],
  ] as const)("remembers a microphone that is %s for the rest of the session: tap options and text only", async (code, reason) => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    h.recorder.refuse = code;
    await toTalk(h);
    expect(h.session.startRecording()).toBe(true);
    await settle();
    expect(talkView(h)).toMatchObject({ modes: ["tap", "text"], panel: "tap", notice: "mic_blocked", voice: "idle", waiting: false });
    expect(h.session.startRecording()).toBe(false);
    expect(h.session.showTalkInput("voice")).toBe(false);
    expect(h.session.showTalkInput("text")).toBe(true);
    expect(h.session.showTalkInput("tap")).toBe(true);
    for (let turn = 0; turn < 3; turn += 1) {
      tap(h, "order");
      await settle();
      await h.audio.finishClip();
    }
    await h.audio.finishSegment();
    h.session.continueAfterEnding();
    h.session.answer(3);
    h.session.answer(3);
    await settle();
    await h.audio.finishSegment();
    h.session.choose(1);
    await settle();
    await h.audio.finishSegment();
    await h.audio.finishSegment();
    expect(talkView(h)).toMatchObject({ version: 2, modes: ["tap", "text"], panel: "tap", notice: null });
    expect(h.recorder.log.filter((entry) => entry === "start")).toEqual(["start"]);
    const rows = await events(h);
    expect(ofType(rows, "talk_fallback")).toEqual([{ mode: "voice", reason, turn: 0 }]);
  });

  it("shows the tap options for this turn when the recorder fails for another reason", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    h.recorder.refuse = "failed";
    await toTalk(h);
    h.session.startRecording();
    await settle();
    expect(talkView(h)).toMatchObject({ modes: ["voice", "text", "tap"], panel: "tap", notice: "fallback" });
    tap(h, "order");
    await settle();
    await h.audio.finishClip();
    expect(talkView(h)).toMatchObject({ panel: "voice", notice: null });
  });

  it("offers text and taps from the start when this browser cannot record, and says so once", async () => {
    const recorder = new FakeRecorder();
    recorder.supported = false;
    const h = harness({ recorder });
    await toTalk(h);
    expect(talkView(h)).toMatchObject({ modes: ["tap", "text"], panel: "tap", notice: null });
    const rows = await events(h);
    expect(ofType(rows, "talk_fallback")).toEqual([{ mode: "voice", reason: "mic_unavailable", turn: 0 }]);
  });

  it("refuses inputs while Bastien speaks, and keeps the idle line away while the listener records", async () => {
    const h = harness({ talk: () => answer({ intent: "order", confidence: 1 }) });
    await h.session.load();
    await h.session.begin();
    await settle();
    h.session.answerHeadphones("left");
    await settle();
    h.session.answerHeadphones("right");
    h.session.acceptConsent(false);
    await settle();
    await h.audio.finishSegment();
    h.session.choose(0);
    await settle();
    await h.audio.finishSegment();
    // lock still playing: the talk is not on screen yet
    expect(h.session.startRecording()).toBe(false);
    await h.audio.finishSegment();
    h.session.startRecording();
    await settle();
    await vi.advanceTimersByTimeAsync(19_000); // idle.after is 25 s in the fixture
    h.session.stopRecording();
    expect(h.session.startRecording()).toBe(false); // waiting for the answer
    expect(h.session.sendText("Ouvre")).toBe(false);
    await settle();
    await h.audio.finishClip();
    await h.audio.finishClip();
    await vi.advanceTimersByTimeAsync(24_000);
    expect(h.audio.pendingClips).toEqual([]);
  });

  it("phase 1 never offers the microphone, even with a recorder", async () => {
    const h = harness({ phase: 1 });
    await toTalk(h, false);
    expect(talkView(h)).toMatchObject({ modes: ["tap"], panel: "tap" });
    expect(h.session.startRecording()).toBe(false);
    expect(h.session.showTalkInput("text")).toBe(false);
    expect(h.session.sendText("Ouvre")).toBe(false);
    expect(h.recorder.log).toEqual([]);
  });
});

describe("PlayerSession phase 2 through the real /api/talk route", () => {
  it("sends the recorder's WAV and the typed text to the route, which maps them with the providers", async () => {
    clearManifestCache();
    useTalkEnv();
    const network = fakeNetwork();
    network.stt = () => Response.json({ text: "Pourquoi tu refuses ? Il s'est passé quelque chose ?" });
    let chats = 0;
    network.chat = () => {
      chats += 1;
      return chats === 1
        ? chatAnswer({ intent: "open_question", confidence: 0.9, quote: "Pourquoi tu refuses" })
        : chatAnswer({ intent: "fit_proposal", confidence: 0.85, quote: "prévenir Lise" });
    };
    const h = harness();
    await toTalk(h, true);
    h.session.startRecording();
    await settle();
    h.session.stopRecording();
    await vi.waitFor(() => expect(h.audio.pendingClips.at(-1)).toBe("bastien.r_reveal.plain"));
    await h.audio.finishClip();
    await h.audio.finishClip();
    h.session.showTalkInput("text");
    h.session.sendText("On sonne la cloche du moulin pour prévenir Lise.");
    await vi.waitFor(() => expect(h.audio.pendingClips.at(-1)).toBe("bastien.r_accept.plain"));

    const talk = h.calls.filter((call) => call.path === "/api/talk");
    expect(talk.map((call) => call.status)).toEqual([200, 200]);
    expect((talk[0]?.body as TalkForm).audio?.length).toBe(44 + 32_000);
    const rows = await events(h);
    expect(ofType(rows, "talk_turn").map((data) => [data.mode, data.intent])).toEqual([
      ["voice", "open_question"],
      ["text", "fit_proposal"],
    ]);
    // The server keeps the transcripts because the listener ticked the box.
    const stored = await h.store.readReportRows();
    expect(stored.sessions[0]?.consent_transcripts).toBe(true);
    expect(rows.filter((event) => event.type === "talk_call")).toHaveLength(2);
  });
});
