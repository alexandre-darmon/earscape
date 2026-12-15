/**
 * lib/audio/engine.ts with a fake AudioContext: the scheduling math of PRD 14.3 (loop start time,
 * crossfades, ramps), pause and interruptions, the wake lock, loading, caching and decode errors.
 */

import { describe, expect, it } from "vitest";
import {
  AudioEngine,
  BufferCache,
  dbToGain,
  fadeCurve,
  LEAD_S,
  LOOP_CROSSFADE_S,
  LOOP_FADE_OUT_S,
  PAUSE_FADE_S,
  SEGMENT_CROSSFADE_S,
  SEGMENT_FADE_IN_S,
  shortenBuffer,
  STOP_FADE_S,
  tailPlan,
  TEST_SOUND,
  testSoundSamples,
  type EngineEvent,
  type NavigatorLike,
} from "@/lib/audio/engine";
import { fakeAudioFetch, FakeAudioContext, FakeBuffer, gainsAfter, settle, type FakeFile } from "./helpers/fake-audio";

class FakeDocument {
  visibilityState = "visible";
  private readonly listeners = new Set<() => void>();
  addEventListener(_type: "visibilitychange", listener: () => void): void {
    this.listeners.add(listener);
  }
  removeEventListener(_type: "visibilitychange", listener: () => void): void {
    this.listeners.delete(listener);
  }
  set(state: "visible" | "hidden"): void {
    this.visibilityState = state;
    for (const listener of [...this.listeners]) listener();
  }
}

function fakeNavigator() {
  const sentinels: { released: boolean; release: () => Promise<void>; fire: () => void }[] = [];
  const nav: NavigatorLike & { audioSession: { type: string } } = {
    audioSession: { type: "auto" },
    wakeLock: {
      request: async () => {
        let onRelease: (() => void) | null = null;
        const sentinel = {
          released: false,
          release: async () => {
            sentinel.released = true;
            onRelease?.();
          },
          addEventListener: (_type: "release", listener: () => void) => {
            onRelease = listener;
          },
          /** The browser released it (page hidden). */
          fire: () => {
            sentinel.released = true;
            onRelease?.();
          },
        };
        sentinels.push(sentinel);
        return sentinel;
      },
    },
  };
  return { nav, sentinels };
}

const FILES: Record<string, FakeFile> = {
  "intro.m4a": 10,
  "intro.loop.flac": 20,
  "bridge.m4a": 30,
  "lock.m4a": 8,
  "reply.m4a": 2,
  "idle.m4a": 3,
  "broken.m4a": "corrupt",
  "missing.m4a": 404,
  "flaky.m4a": 500,
  "short.m4a": 1,
};

function setup(files: Record<string, FakeFile> = FILES) {
  const ctx = new FakeAudioContext();
  const fetch = fakeAudioFetch(files);
  const { nav, sentinels } = fakeNavigator();
  const doc = new FakeDocument();
  const events: EngineEvent[] = [];
  const engine = new AudioEngine({
    createContext: () => ctx as unknown as AudioContext,
    fetch,
    navigator: nav,
    document: doc,
    sleep: () => Promise.resolve(),
  });
  engine.subscribe((event) => events.push(event));
  return { ctx, fetch, nav, sentinels, doc, engine, events };
}

/** The [fade in, fade out] gains of a source; the loop adds its duck gain. */
const gainsOf = (ctx: FakeAudioContext, name: string) => gainsAfter(ctx.sourceOf(name));

describe("pure scheduling helpers", () => {
  it("makes equal-power curves from 0 to 1 and from 1 to 0", () => {
    const fadeIn = fadeCurve("in");
    const fadeOut = fadeCurve("out");
    expect(fadeIn[0]).toBe(0);
    expect(fadeIn.at(-1)).toBe(1);
    expect(fadeOut[0]).toBe(1);
    expect(fadeOut.at(-1)).toBe(0);
    for (let i = 0; i < fadeIn.length; i += 1) {
      expect((fadeIn[i] as number) ** 2 + (fadeOut[i] as number) ** 2).toBeCloseTo(1, 5);
    }
  });

  it("starts the takeover crossfade seconds before the end, so it ends on the last sample", () => {
    expect(tailPlan(0, 1, 11, 1.5)).toEqual({ start: 9.5, fade: 1.5, late: false });
  });

  it("fades over a whole segment shorter than the crossfade", () => {
    expect(tailPlan(0, 1, 2, 1.5)).toEqual({ start: 1, fade: 1, late: false });
  });

  it("starts as soon as possible and fades over what is left when it is late", () => {
    const plan = tailPlan(10, 1, 11, 1.5);
    expect(plan.start).toBeCloseTo(10 + LEAD_S);
    expect(plan.fade).toBeCloseTo(1 - LEAD_S);
    expect(plan.late).toBe(false);
  });

  it("reports a segment that is already over", () => {
    expect(tailPlan(12, 1, 11, 1.5)).toEqual({ start: 12 + LEAD_S, fade: 0, late: true });
  });

  it("converts decibels to gain", () => {
    expect(dbToGain(0)).toBe(1);
    expect(dbToGain(-6)).toBeCloseTo(0.501, 3);
  });

  it("keeps the cache under its size by dropping the least recently used entries", () => {
    const cache = new BufferCache<number>(100, (value) => value);
    cache.set("a", 40);
    cache.set("b", 40);
    expect(cache.get("a")).toBe(40); // "a" is now the most recent
    cache.set("c", 40);
    expect(cache.has("b")).toBe(false);
    expect(cache.has("a")).toBe(true);
    expect(cache.bytes).toBe(80);
    cache.set("huge", 500);
    expect(cache.has("huge")).toBe(true);
    expect(cache.bytes).toBe(500);
  });

  it("makes a short, soft noise burst for the headphone check", () => {
    const samples = testSoundSamples(48_000);
    const expected = TEST_SOUND.bursts * TEST_SOUND.burstS + (TEST_SOUND.bursts - 1) * TEST_SOUND.gapS;
    expect(samples.length / 48_000).toBeCloseTo(expected, 2);
    const peak = samples.reduce((max, value) => Math.max(max, Math.abs(value)), 0);
    expect(peak).toBeCloseTo(TEST_SOUND.peak, 5);
    expect(samples[0]).toBe(0);
    expect(testSoundSamples(48_000)).toEqual(samples);
  });
});

describe("AudioEngine: unlock and session settings", () => {
  it("creates one context on the first tap, resumes it and sets the iOS audio session to playback", async () => {
    const { ctx, nav, engine } = setup();
    expect(engine.state).toBe("locked");
    await engine.unlock();
    expect(ctx.resumeCalls).toBe(1);
    expect(ctx.state).toBe("running");
    expect(engine.state).toBe("running");
    expect(nav.audioSession.type).toBe("playback");
    // A silent one-frame buffer is started inside the tap.
    expect(ctx.sources[0]?.startedAt).toBe(0);
    await engine.unlock();
    expect(ctx.resumeCalls).toBe(1);
  });

  it("reports audio_unavailable when Web Audio cannot start", async () => {
    const events: EngineEvent[] = [];
    const engine = new AudioEngine({
      createContext: () => {
        throw new Error("no AudioContext");
      },
      navigator: {},
      sleep: () => Promise.resolve(),
    });
    engine.subscribe((event) => events.push(event));
    await expect(engine.unlock()).rejects.toThrow("no AudioContext");
    expect(events).toEqual([{ type: "error", code: "audio_unavailable", message: "no AudioContext", url: null }]);
  });
});

describe("AudioEngine: segments and loops (PRD 14.3)", () => {
  it("starts a segment just ahead of the current time and resolves at its end", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    ctx.currentTime = 2;
    let done = false;
    const playing = engine.playSegment("https://cdn.test/intro.m4a").then(() => {
      done = true;
    });
    await settle();
    const source = ctx.sourceOf("intro.m4a");
    expect(source.startedAt).toBeCloseTo(2 + LEAD_S);
    expect(source.loop).toBe(false);
    expect(done).toBe(false);
    source.end();
    await playing;
    expect(done).toBe(true);
  });

  it("starts the loop exactly LOOP_CROSSFADE_S before the end of the segment, with an equal-power crossfade", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    ctx.currentTime = 1;
    void engine.playSegment("https://cdn.test/intro.m4a");
    await engine.startLoop("https://cdn.test/intro.loop.flac");

    const segment = ctx.sourceOf("intro.m4a");
    const loop = ctx.sourceOf("intro.loop.flac");
    const segmentStart = 1 + LEAD_S;
    const segmentEnd = segmentStart + 10;
    expect(segment.startedAt).toBeCloseTo(segmentStart);
    // Sample-accurate: computed from the segment's start and decoded length.
    expect(loop.startedAt).toBeCloseTo(segmentEnd - LOOP_CROSSFADE_S, 9);
    expect(loop.loop).toBe(true);

    const [loopFadeIn, , duck] = gainsOf(ctx, "intro.loop.flac");
    expect(loopFadeIn?.gain.value).toBe(0);
    expect(loopFadeIn?.gain.curves()).toEqual([
      { type: "curve", time: segmentEnd - LOOP_CROSSFADE_S, duration: LOOP_CROSSFADE_S, curve: Array.from(fadeCurve("in")) },
    ]);
    expect(duck?.gain.events).toEqual([]);

    const [, segmentFadeOut] = gainsOf(ctx, "intro.m4a");
    expect(segmentFadeOut?.gain.curves()).toEqual([
      { type: "curve", time: segmentEnd - LOOP_CROSSFADE_S, duration: LOOP_CROSSFADE_S, curve: Array.from(fadeCurve("out")) },
    ]);
    // The segment stops on its own last sample, when the crossfade is complete.
    expect(segment.stoppedAt).toBeCloseTo(segmentEnd, 9);
  });

  it("places the loop after its segment even when the loop file is ready first", async () => {
    // Both loads resolve in the same tick; the serial queue keeps the order of the calls.
    const { ctx, engine } = setup();
    await engine.unlock();
    const segment = engine.playSegment("https://cdn.test/intro.m4a");
    const loop = engine.startLoop("https://cdn.test/intro.loop.flac");
    await loop;
    expect(ctx.sourceOf("intro.loop.flac").startedAt).toBeCloseTo(LEAD_S + 10 - LOOP_CROSSFADE_S);
    void segment;
  });

  it("fades the loop out over 1.5 s and the next segment in over 0.5 s after a choice", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    const first = engine.playSegment("https://cdn.test/intro.m4a");
    await engine.startLoop("https://cdn.test/intro.loop.flac");
    ctx.currentTime = 10.05;
    ctx.sourceOf("intro.m4a").end();
    await first;

    ctx.currentTime = 24; // the listener taps after 14 s
    void engine.playSegment("https://cdn.test/bridge.m4a");
    await settle();
    const start = 24 + LEAD_S;
    const next = ctx.sourceOf("bridge.m4a");
    expect(next.startedAt).toBeCloseTo(start);
    const [nextFadeIn] = gainsOf(ctx, "bridge.m4a");
    expect(nextFadeIn?.gain.curves()).toEqual([
      { type: "curve", time: start, duration: SEGMENT_FADE_IN_S, curve: Array.from(fadeCurve("in")) },
    ]);
    const [, loopFadeOut] = gainsOf(ctx, "intro.loop.flac");
    expect(loopFadeOut?.gain.curves()).toEqual([
      { type: "curve", time: start, duration: LOOP_FADE_OUT_S, curve: Array.from(fadeCurve("out")) },
    ]);
    expect(ctx.sourceOf("intro.loop.flac").stoppedAt).toBeCloseTo(start + LOOP_FADE_OUT_S);
  });

  it("chains a following scene into the tail of the segment, at full level", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    void engine.playSegment("https://cdn.test/bridge.m4a", { chain: true });
    await settle();
    const firstEnd = LEAD_S + 10;
    expect(ctx.sourceOf("bridge.m4a").startedAt).toBeCloseTo(firstEnd - SEGMENT_CROSSFADE_S, 9);
    const [bridgeFadeIn] = gainsOf(ctx, "bridge.m4a");
    expect(bridgeFadeIn?.gain.events).toEqual([]);
    const [, introFadeOut] = gainsOf(ctx, "intro.m4a");
    expect(introFadeOut?.gain.curves()[0]).toMatchObject({ time: firstEnd - SEGMENT_CROSSFADE_S, duration: SEGMENT_CROSSFADE_S });
  });

  it("starts a late loop at once and crossfades over what is left of the tail", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    ctx.currentTime = 9.55; // 0.5 s before the end: the loop file arrived late
    await engine.startLoop("https://cdn.test/intro.loop.flac");
    const loop = ctx.sourceOf("intro.loop.flac");
    expect(loop.startedAt).toBeCloseTo(9.55 + LEAD_S);
    const [fadeIn] = gainsOf(ctx, "intro.loop.flac");
    expect(fadeIn?.gain.curves()[0]?.duration).toBeCloseTo(10.05 - 9.6);
  });

  it("fades a loop in over 1.5 s when its segment has already ended", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    const first = engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    ctx.currentTime = 12;
    ctx.sourceOf("intro.m4a").end();
    await first;
    await engine.startLoop("https://cdn.test/intro.loop.flac");
    expect(ctx.sourceOf("intro.loop.flac").startedAt).toBeCloseTo(12 + LEAD_S);
    const [fadeIn] = gainsOf(ctx, "intro.loop.flac");
    expect(fadeIn?.gain.curves()[0]).toMatchObject({ time: 12 + LEAD_S, duration: LOOP_CROSSFADE_S });
  });

  it("plays a clip over the loop and cuts the previous clip with a short fade", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await engine.startLoop("https://cdn.test/intro.loop.flac");
    ctx.currentTime = 15;
    const idle = engine.playClip("https://cdn.test/idle.m4a");
    await settle();
    expect(ctx.sourceOf("idle.m4a").startedAt).toBeCloseTo(15 + LEAD_S);
    ctx.currentTime = 16;
    const reply = engine.playClip("https://cdn.test/reply.m4a");
    await settle();
    const [, idleFadeOut] = gainsOf(ctx, "idle.m4a");
    expect(idleFadeOut?.gain.curves()[0]).toMatchObject({ time: 16 + LEAD_S, duration: STOP_FADE_S });
    // The loop keeps playing under the clip (PRD 14.3: only the microphone lowers it).
    expect(ctx.sourceOf("intro.loop.flac").stoppedAt).toBeNull();
    ctx.sourceOf("idle.m4a").end();
    ctx.sourceOf("reply.m4a").end();
    await Promise.all([idle, reply]);
  });

  it("ducks the loop by a number of decibels and brings it back (M5)", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    await engine.startLoop("https://cdn.test/intro.loop.flac");
    ctx.currentTime = 30;
    engine.duckLoop(-6);
    const [, , duck] = gainsOf(ctx, "intro.loop.flac");
    expect(duck?.gain.events.at(-1)).toEqual({ type: "linear", value: dbToGain(-6), time: 30.1 });
    engine.duckLoop(0);
    expect(duck?.gain.events.at(-1)).toEqual({ type: "linear", value: 1, time: 30.1 });
  });

  it("reports the position in the audible segment", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    expect(engine.progress()).toBeNull();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    ctx.currentTime = 4.05;
    expect(engine.progress()).toEqual({ position: 4, duration: 10 });
  });

  it("reports the position in a given segment while the next one starts in its tail", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    void engine.playSegment("https://cdn.test/bridge.m4a", { chain: true });
    await settle();
    ctx.currentTime = LEAD_S + 9;
    const newest = engine.progress();
    expect(newest?.position).toBeCloseTo(9 - (10 - SEGMENT_CROSSFADE_S), 9);
    expect(newest?.duration).toBeCloseTo(30, 9);
    const older = engine.progress("https://cdn.test/intro.m4a");
    expect(older?.position).toBeCloseTo(9, 9);
    expect(older?.duration).toBeCloseTo(10, 9);
    expect(engine.progress("https://cdn.test/lock.m4a")).toBeNull();
  });

  it("stops everything with a short fade and resolves what was playing", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    const playing = engine.playSegment("https://cdn.test/intro.m4a");
    await engine.startLoop("https://cdn.test/intro.loop.flac");
    ctx.currentTime = 3;
    engine.stopAll();
    expect(ctx.sourceOf("intro.m4a").stoppedAt).toBeCloseTo(3 + LEAD_S + STOP_FADE_S);
    expect(ctx.sourceOf("intro.loop.flac").stoppedAt).toBeCloseTo(3 + LEAD_S + STOP_FADE_S);
    ctx.sourceOf("intro.m4a").end();
    await playing;
    expect(engine.progress()).toBeNull();
  });
});

describe("AudioEngine: headphone check sound", () => {
  it.each([
    ["left", 0],
    ["right", 1],
  ] as const)("plays the noise burst in the %s ear only", async (side, channel) => {
    const { ctx, engine } = setup();
    await engine.unlock();
    const done = engine.playTestSound(side);
    const source = ctx.sources.at(-1);
    expect(source?.buffer?.numberOfChannels).toBe(1);
    expect(source?.connections[0]).toMatchObject({ node: ctx.mergers[0], output: 0, input: channel });
    source?.end();
    await done;
    expect(ctx.mergers[0]?.disconnected).toBe(true);
  });
});

describe("AudioEngine: pause, interruptions and the wake lock", () => {
  it("fades the master out and suspends the context on pause, and back on resume", async () => {
    const { ctx, engine, sentinels } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    expect(sentinels).toHaveLength(1);
    const master = ctx.gains[0];
    ctx.currentTime = 5;
    await engine.pause();
    expect(engine.state).toBe("paused");
    expect(master?.gain.events.slice(-1)).toEqual([{ type: "linear", value: 0, time: 5 + PAUSE_FADE_S }]);
    expect(ctx.suspendCalls).toBe(1);
    expect(sentinels[0]?.released).toBe(true);

    await engine.resume();
    expect(engine.state).toBe("running");
    expect(ctx.state).toBe("running");
    expect(master?.gain.events.slice(-1)).toEqual([{ type: "linear", value: 1, time: 5 + PAUSE_FADE_S }]);
    await settle();
    expect(sentinels).toHaveLength(2);
    expect(sentinels[1]?.released).toBe(false);
  });

  it("does not suspend when resume comes during the pause fade", async () => {
    const ctx = new FakeAudioContext();
    let wake: () => void = () => undefined;
    const engine = new AudioEngine({
      createContext: () => ctx as unknown as AudioContext,
      fetch: fakeAudioFetch(FILES),
      navigator: {},
      sleep: () => new Promise((resolve) => (wake = resolve)),
    });
    await engine.unlock();
    const pausing = engine.pause();
    void engine.resume();
    wake();
    await pausing;
    expect(ctx.suspendCalls).toBe(0);
    expect(engine.state).toBe("running");
  });

  it("reports an interruption by the system, and its end", async () => {
    const { ctx, engine, events, sentinels } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    ctx.setState("interrupted"); // Safari during a phone call
    expect(engine.state).toBe("interrupted");
    expect(sentinels[0]?.released).toBe(true);
    ctx.setState("running");
    expect(engine.state).toBe("running");
    expect(events.filter((event) => event.type === "state")).toEqual([
      { type: "state", state: "running" },
      { type: "state", state: "interrupted" },
      { type: "state", state: "running" },
    ]);
  });

  it("treats a suspension it did not ask for as an interruption", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    ctx.setState("suspended");
    expect(engine.state).toBe("interrupted");
    await engine.resume();
    expect(engine.state).toBe("running");
  });

  it("stays interrupted when the system refuses to resume, so « Reprendre » shows again", async () => {
    const { ctx, engine, events } = setup();
    await engine.unlock();
    ctx.setState("interrupted"); // a phone call
    ctx.resume = async () => {
      ctx.resumeCalls += 1;
      throw new Error("InvalidStateError: the call is still going on");
    };
    await expect(engine.resume()).resolves.toBeUndefined();
    expect(engine.state).toBe("interrupted");
    expect(events.filter((event) => event.type === "state").map((event) => (event.type === "state" ? event.state : null))).toEqual([
      "running",
      "interrupted",
      "running",
      "interrupted",
    ]);
  });

  it("reports an interruption when a new version cannot wake the audio", async () => {
    const { ctx, engine } = setup();
    await engine.unlock();
    ctx.setState("interrupted");
    ctx.resume = async () => {
      throw new Error("InvalidStateError");
    };
    await expect(engine.unlock()).rejects.toThrow("InvalidStateError");
    expect(engine.state).toBe("interrupted");
  });

  it("asks for the wake lock again when the page is visible again", async () => {
    const { engine, sentinels, doc } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    expect(sentinels).toHaveLength(1);
    doc.set("hidden");
    sentinels[0]?.fire(); // the browser drops it when the page is hidden
    doc.set("visible");
    await settle();
    expect(sentinels).toHaveLength(2);
  });

  it("releases the wake lock at the end and does not ask again", async () => {
    const { engine, sentinels, doc } = setup();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    engine.stopAll();
    expect(sentinels[0]?.released).toBe(true);
    doc.set("visible");
    await settle();
    expect(sentinels).toHaveLength(1);
  });
});

describe("AudioEngine: loading", () => {
  it("fetches and decodes a file once, then serves it from the cache", async () => {
    const { engine, fetch } = setup();
    engine.prefetch(["https://cdn.test/intro.m4a", "https://cdn.test/intro.m4a"]);
    await settle();
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    expect(fetch.calls.get("intro.m4a")).toBe(1);
  });

  it("evicts decoded buffers beyond its size and loads them again when needed", async () => {
    const ctx = new FakeAudioContext();
    const fetch = fakeAudioFetch(FILES);
    // 10 s of stereo float32 at 48 kHz is 3.84 MB; allow about one of them.
    const engine = new AudioEngine({
      createContext: () => ctx as unknown as AudioContext,
      fetch,
      navigator: {},
      cacheBytes: 5_000_000,
      sleep: () => Promise.resolve(),
    });
    await engine.load("https://cdn.test/intro.m4a");
    await engine.load("https://cdn.test/lock.m4a");
    await engine.load("https://cdn.test/intro.m4a");
    expect(fetch.calls.get("intro.m4a")).toBe(2);
  });

  it("skips a file that cannot be decoded: error event, and the segment resolves at once", async () => {
    const { engine, events } = setup();
    await engine.unlock();
    await engine.playSegment("https://cdn.test/broken.m4a");
    expect(events.filter((event) => event.type === "error")).toEqual([
      {
        type: "error",
        code: "decode_failed",
        message: "broken.m4a: EncodingError: unable to decode audio data",
        url: "https://cdn.test/broken.m4a",
      },
    ]);
  });

  it("does not retry a 404, and retries a 5xx once", async () => {
    const { engine, events, fetch } = setup();
    await engine.unlock();
    await engine.playClip("https://cdn.test/missing.m4a");
    await engine.startLoop("https://cdn.test/flaky.m4a");
    expect(fetch.calls.get("missing.m4a")).toBe(1);
    expect(fetch.calls.get("flaky.m4a")).toBe(2);
    expect(events.filter((event) => event.type === "error").map((event) => event.type === "error" && event.message)).toEqual([
      "missing.m4a: HTTP 404",
      "flaky.m4a: HTTP 500",
    ]);
  });

  it("cuts every decoded file to maxBufferSeconds in end-to-end test builds", async () => {
    const ctx = new FakeAudioContext();
    const engine = new AudioEngine({
      createContext: () => ctx as unknown as AudioContext,
      fetch: fakeAudioFetch(FILES),
      navigator: {},
      sleep: () => Promise.resolve(),
      maxBufferSeconds: 1.5,
    });
    const long = await engine.load("https://cdn.test/intro.m4a");
    expect(long.duration).toBeCloseTo(1.5, 9);
    expect(long.numberOfChannels).toBe(2);
    expect((await engine.load("https://cdn.test/short.m4a")).duration).toBe(1);

    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    ctx.currentTime = 0.5;
    expect(engine.progress()?.duration).toBeCloseTo(1.5, 9);
  });

  it("copies the start of every channel when it shortens a buffer", () => {
    const ctx = new FakeAudioContext();
    const buffer = new FakeBuffer(2, 48_000, 48_000);
    buffer.getChannelData(0).set([0.1, 0.2, 0.3]);
    buffer.getChannelData(1).set([-0.1, -0.2, -0.3]);
    const short = shortenBuffer(ctx as unknown as AudioContext, buffer as unknown as AudioBuffer, 0.5);
    expect(short.length).toBe(24_000);
    expect(Array.from(short.getChannelData(0).subarray(0, 3))).toEqual([0.1, 0.2, 0.3].map(Math.fround));
    expect(Array.from(short.getChannelData(1).subarray(0, 3))).toEqual([-0.1, -0.2, -0.3].map(Math.fround));
    expect(shortenBuffer(ctx as unknown as AudioContext, buffer as unknown as AudioBuffer, 2)).toBe(buffer);
  });

  it("tries a failed prefetch again when the file is needed", async () => {
    let fail = true;
    const ctx = new FakeAudioContext();
    const calls: string[] = [];
    const engine = new AudioEngine({
      createContext: () => ctx as unknown as AudioContext,
      fetch: (async (input: RequestInfo | URL) => {
        calls.push(String(input));
        if (fail) throw new TypeError("network down");
        return new Response(JSON.stringify({ name: "intro.m4a", duration: 10 }));
      }) as typeof fetch,
      navigator: {},
      sleep: () => Promise.resolve(),
    });
    engine.prefetch(["https://cdn.test/intro.m4a"]);
    await settle();
    expect(calls).toHaveLength(2);
    fail = false;
    await engine.unlock();
    void engine.playSegment("https://cdn.test/intro.m4a");
    await settle();
    expect(calls).toHaveLength(3);
    expect(ctx.sourceOf("intro.m4a").startedAt).not.toBeNull();
  });
});
