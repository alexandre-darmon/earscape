/**
 * Audio engine of the player (PRD 14.3). The only module of the web app that touches Web Audio.
 *
 *   const engine = new AudioEngine();
 *   button.onclick = () => engine.unlock();       // first tap: creates and resumes the AudioContext
 *   engine.prefetch([url1, url2]);                 // fetch and decode ahead (PRD 17.1)
 *   await engine.playSegment(url);                 // resolves when the segment has played to its end
 *   engine.startLoop(loopUrl);                     // while that segment plays: loop takes over its tail
 *   await engine.playClip(replyUrl);               // talk reply or reprompt over the loop
 *   engine.subscribe((event) => ...);              // "state" (interrupted, ...) and "error" events
 *
 * One AudioContext for the session. Every sound goes through one master gain, used to fade for
 * pause and resume. Each fade has its own gain node, so two automation curves never overlap on
 * one parameter (browsers throw when they do):
 *
 *   segment  source -> fade in -> fade out -> master
 *   loop     source (loop = true) -> fade in -> fade out -> duck -> master
 *   clip     source -> fade in (unused) -> fade out -> master
 *   test     noise burst -> channel merger, one ear only -> master
 *
 * Timing is in AudioContext seconds and sample-accurate: every start is computed from the start of
 * the segment before it plus its decoded length, never from a JavaScript timer.
 *   - Segment followed by a choice or a talk node: startLoop() starts the loop LOOP_CROSSFADE_S
 *     before the segment's end. The equal-power crossfade covers the segment's 1.5 s tail (PRD 11.7)
 *     and ends exactly on its last sample (loops are rendered from the scene's beds, not as a
 *     continuation of the segment, so they need a crossfade; see docs/decisions.md).
 *   - Segment followed by a scene: playSegment(next, { chain: true }) starts the next segment
 *     SEGMENT_CROSSFADE_S before the end, at full level, while the tail fades out (PRD 11.5:
 *     a bed restated in the next scene sounds continuous).
 *   - After a choice, or when a talk ends: playSegment() fades the loop out over 1.5 s while the
 *     new segment fades in over 0.5 s.
 *
 * Methods that play never reject. A file that cannot be fetched or decoded emits an "error" event
 * and is skipped: a segment then resolves at once, so the story goes on (decision of 2026-12-15).
 *
 * Tests inject a fake AudioContext (createContext) and check the scheduled times and ramps.
 */

export type Side = "left" | "right";

/**
 * locked       no AudioContext yet, or not resumed by a tap
 * running      playing or ready to play
 * paused       paused by the listener (pause())
 * interrupted  suspended by the system: a phone call, another app. The screen shows « Reprendre »
 * closed       close() was called
 */
export type EngineState = "locked" | "running" | "paused" | "interrupted" | "closed";

export type EngineErrorCode = "load_failed" | "decode_failed" | "audio_unavailable";

export type EngineEvent =
  | { type: "state"; state: EngineState }
  | { type: "error"; code: EngineErrorCode; message: string; url: string | null };

export interface SegmentProgress {
  /** Seconds since the start of the audible segment. */
  position: number;
  duration: number;
}

/** What the session flow (lib/player/session.ts) needs. AudioEngine implements it; tests fake it. */
export interface AudioPort {
  readonly state: EngineState;
  subscribe(listener: (event: EngineEvent) => void): () => void;
  /** Call synchronously inside a tap handler (iOS needs the gesture). Rejects only when Web Audio is missing. */
  unlock(): Promise<void>;
  prefetch(urls: readonly string[]): void;
  /**
   * Play a segment; resolves when it has played to its end. With `chain`, it starts in the tail of
   * the segment that is playing, so it must be called while that one plays. stopAll() also resolves it.
   */
  playSegment(url: string, options?: { chain?: boolean }): Promise<void>;
  /** Start the loop of the choice or talk that follows the playing segment. Resolves once scheduled. */
  startLoop(url: string): Promise<void>;
  stopLoop(fadeSeconds?: number): void;
  /** Play a talk clip or reprompt over the loop, stopping any clip still playing. Resolves at its end. */
  playClip(url: string): Promise<void>;
  /** Headphone check sound: a short noise burst in one ear only. Resolves at its end. */
  playTestSound(side: Side): Promise<void>;
  /** Lower the loop while the microphone records (M5): duckLoop(-6), then duckLoop(0). */
  duckLoop(db: number): void;
  pause(): Promise<void>;
  /**
   * Call synchronously inside the tap on « Reprendre » (or any tap that plays a sound). Never
   * rejects; when the system keeps the audio, the state goes back to "interrupted".
   */
  resume(): Promise<void>;
  /** Stop every sound with a short fade and release the wake lock (end of a version). */
  stopAll(): void;
  /**
   * Position in the audible segment, for the progress line and captions; null between segments.
   * With `url`, the position in that segment only: while a chained scene starts in the tail of the
   * one before, the screen still shows the older one.
   */
  progress(url?: string): SegmentProgress | null;
  close(): Promise<void>;
}

export const LOOP_CROSSFADE_S = 1.5;
export const LOOP_FADE_OUT_S = 1.5;
export const SEGMENT_FADE_IN_S = 0.5;
export const SEGMENT_CROSSFADE_S = 1.5;
export const PAUSE_FADE_S = 0.08;
export const STOP_FADE_S = 0.2;
export const DUCK_RAMP_S = 0.1;
/** Starts are scheduled this far ahead of currentTime, so they are never in the past. */
export const LEAD_S = 0.05;
export const MIN_FADE_S = 0.01;
/** Decoded audio is about 384 KB per second (48 kHz, stereo, float32): 128 MB is about 5.5 minutes. */
export const DEFAULT_CACHE_BYTES = 128 * 1024 * 1024;
export const FETCH_TIMEOUT_MS = 20_000;
const FETCH_RETRY_DELAY_MS = 500;
const CURVE_POINTS = 64;

// ---------------------------------------------------------------------------------------------
// Pure helpers (unit-tested)
// ---------------------------------------------------------------------------------------------

/** Equal-power fade: sine from 0 to 1 for "in", cosine from 1 to 0 for "out". */
export function fadeCurve(direction: "in" | "out", points = CURVE_POINTS): Float32Array<ArrayBuffer> {
  const curve = new Float32Array(Math.max(2, points));
  const last = curve.length - 1;
  for (let i = 0; i <= last; i += 1) {
    const angle = 0.5 * Math.PI * (i / last);
    curve[i] = direction === "in" ? Math.sin(angle) : Math.cos(angle);
  }
  curve[0] = direction === "in" ? 0 : 1;
  curve[last] = direction === "in" ? 1 : 0;
  return curve;
}

export function dbToGain(db: number): number {
  return 10 ** (db / 20);
}

export interface TailPlan {
  /** When the next sound starts. */
  start: number;
  /** Length of the crossfade, ending on the segment's last sample. 0 when the segment is over. */
  fade: number;
  /** True when the segment already ended: the next sound starts as soon as possible. */
  late: boolean;
}

/**
 * When a sound must take over from a segment that plays from `segmentStart` to `end`: `crossfade`
 * seconds before the end, so the fade covers the tail and finishes on the segment's last sample.
 * A segment shorter than the crossfade fades over its whole length. When that moment has passed
 * (the file loaded late), start as soon as possible and fade over what is left of the segment.
 */
export function tailPlan(now: number, segmentStart: number, end: number, crossfade: number): TailPlan {
  const earliest = now + LEAD_S;
  const fade = Math.max(0, Math.min(crossfade, end - segmentStart));
  const ideal = end - fade;
  if (ideal >= earliest) return { start: ideal, fade, late: false };
  if (end - earliest >= MIN_FADE_S) return { start: earliest, fade: end - earliest, late: false };
  return { start: earliest, fade: 0, late: true };
}

/** A least-recently-used cache bounded by size: decoded audio is large (about 20 MB per minute). */
export class BufferCache<T> {
  private readonly entries = new Map<string, { value: T; bytes: number }>();
  private total = 0;

  constructor(
    private readonly maxBytes: number,
    private readonly sizeOf: (value: T) => number,
  ) {}

  get bytes(): number {
    return this.total;
  }

  has(key: string): boolean {
    return this.entries.has(key);
  }

  get(key: string): T | undefined {
    const entry = this.entries.get(key);
    if (entry === undefined) return undefined;
    this.entries.delete(key);
    this.entries.set(key, entry);
    return entry.value;
  }

  /** Add a value, then drop the least recently used ones until under the limit (never the new one). */
  set(key: string, value: T): void {
    const old = this.entries.get(key);
    if (old !== undefined) {
      this.total -= old.bytes;
      this.entries.delete(key);
    }
    const bytes = this.sizeOf(value);
    this.entries.set(key, { value, bytes });
    this.total += bytes;
    for (const [oldest, entry] of this.entries) {
      if (this.total <= this.maxBytes || oldest === key) break;
      this.entries.delete(oldest);
      this.total -= entry.bytes;
    }
  }
}

export function bufferBytes(buffer: Pick<AudioBuffer, "length" | "numberOfChannels">): number {
  return buffer.length * buffer.numberOfChannels * 4;
}

/**
 * The first `seconds` of a decoded buffer, or the buffer itself when it is not longer. Used only by
 * the end-to-end test build (EngineOptions.maxBufferSeconds): every file then plays in about a
 * second, with the same scheduling code as a real session.
 */
export function shortenBuffer(ctx: Pick<BaseAudioContext, "createBuffer">, buffer: AudioBuffer, seconds: number): AudioBuffer {
  const length = Math.max(1, Math.round(seconds * buffer.sampleRate));
  if (buffer.length <= length) return buffer;
  const short = ctx.createBuffer(buffer.numberOfChannels, length, buffer.sampleRate);
  for (let channel = 0; channel < buffer.numberOfChannels; channel += 1) {
    short.getChannelData(channel).set(buffer.getChannelData(channel).subarray(0, length));
  }
  return short;
}

/** The headphone check sound: three short noise bursts, about 0.8 s in all, peak at -8 dBFS. */
export const TEST_SOUND = { bursts: 3, burstS: 0.18, gapS: 0.12, rampS: 0.01, peak: 0.4 } as const;

/**
 * Samples of the headphone check sound, mono, made in the browser (no file). Soft noise (white
 * noise through a one-pole low-pass at 4 kHz) is easy to place in one ear and is not unpleasant.
 * The noise comes from a fixed seed, so every listener hears the same sound.
 */
export function testSoundSamples(sampleRate: number): Float32Array<ArrayBuffer> {
  const { bursts, burstS, gapS, rampS, peak } = TEST_SOUND;
  const burst = Math.round(burstS * sampleRate);
  const gap = Math.round(gapS * sampleRate);
  const ramp = Math.max(1, Math.round(rampS * sampleRate));
  const samples = new Float32Array(bursts * burst + (bursts - 1) * gap);
  const smoothing = 1 - Math.exp((-2 * Math.PI * 4000) / sampleRate);
  let seed = 0x2545f491;
  let low = 0;
  let max = 0;
  for (let b = 0; b < bursts; b += 1) {
    const offset = b * (burst + gap);
    for (let i = 0; i < burst; i += 1) {
      // xorshift32: integer arithmetic only, the same on every browser.
      seed ^= seed << 13;
      seed ^= seed >>> 17;
      seed ^= seed << 5;
      const white = (seed >>> 0) / 2_147_483_648 - 1;
      low += smoothing * (white - low);
      const edge = Math.max(0, Math.min(1, i / ramp, (burst - 1 - i) / ramp));
      const value = low * 0.5 * (1 - Math.cos(Math.PI * edge));
      samples[offset + i] = value;
      max = Math.max(max, Math.abs(value));
    }
  }
  if (max > 0) for (let i = 0; i < samples.length; i += 1) samples[i] = ((samples[i] as number) * peak) / max;
  return samples;
}

// ---------------------------------------------------------------------------------------------
// Engine
// ---------------------------------------------------------------------------------------------

export interface WakeLockSentinelLike {
  release(): Promise<void>;
  addEventListener?(type: "release", listener: () => void): void;
}

/** The parts of `navigator` the engine uses. `audioSession` exists on Safari 16.4 and later. */
export interface NavigatorLike {
  wakeLock?: { request(type: "screen"): Promise<WakeLockSentinelLike> };
  audioSession?: { type: string };
}

export interface DocumentLike {
  readonly visibilityState: string;
  addEventListener(type: "visibilitychange", listener: () => void): void;
  removeEventListener(type: "visibilitychange", listener: () => void): void;
}

export interface EngineOptions {
  /** Defaults to `new AudioContext({ latencyHint: "playback" })`. Tests pass a fake. */
  createContext?: () => AudioContext;
  fetch?: typeof fetch;
  navigator?: NavigatorLike;
  document?: DocumentLike;
  cacheBytes?: number;
  /** Waits that are not audio timing (fade before suspend, fetch retry). Tests may make it instant. */
  sleep?: (ms: number) => Promise<void>;
  /**
   * Test builds only: cut every decoded file to this many seconds, so the end-to-end test plays a
   * whole session in a minute (components/Player.tsx sets it when NEXT_PUBLIC_E2E is 1 at build
   * time). Never set in production.
   */
  maxBufferSeconds?: number;
}

interface Voice {
  url: string;
  source: AudioBufferSourceNode;
  fadeIn: GainNode;
  fadeOut: GainNode;
  start: number;
  /** Infinity for a loop. */
  end: number;
  ended: Promise<void>;
  fading: boolean;
}

interface LoopVoice extends Voice {
  duck: GainNode;
}

class LoadError extends Error {
  constructor(
    readonly code: "load_failed" | "decode_failed",
    message: string,
  ) {
    super(message);
  }
}

/** Last part of a URL, for error messages: content-hashed names carry no personal data. */
function fileName(url: string): string {
  return url.split("?")[0]?.split("/").pop() ?? url;
}

export class AudioEngine implements AudioPort {
  private ctx: AudioContext | null = null;
  private master: GainNode | null = null;
  private current: EngineState = "locked";
  private readonly listeners = new Set<(event: EngineEvent) => void>();
  private readonly cache: BufferCache<AudioBuffer>;
  private readonly loading = new Map<string, Promise<AudioBuffer>>();
  /** Scheduled or playing segments, oldest first. */
  private segments: Voice[] = [];
  private loop: LoopVoice | null = null;
  private clip: Voice | null = null;
  /** Scheduling steps run one after the other, so a loop is always placed after its segment. */
  private serial: Promise<unknown> = Promise.resolve();
  private wakeLock: WakeLockSentinelLike | null = null;
  private wakeLockPending = false;
  private wantsWakeLock = false;

  private readonly createContext: () => AudioContext;
  private readonly fetchImpl: typeof fetch;
  private readonly nav: NavigatorLike | undefined;
  private readonly doc: DocumentLike | undefined;
  private readonly sleep: (ms: number) => Promise<void>;
  private readonly maxBufferSeconds: number | undefined;

  constructor(options: EngineOptions = {}) {
    this.createContext = options.createContext ?? (() => new AudioContext({ latencyHint: "playback" }));
    this.fetchImpl = options.fetch ?? ((input, init) => fetch(input, init));
    this.nav = options.navigator ?? (typeof navigator === "undefined" ? undefined : (navigator as unknown as NavigatorLike));
    this.doc = options.document ?? (typeof document === "undefined" ? undefined : document);
    this.cache = new BufferCache<AudioBuffer>(options.cacheBytes ?? DEFAULT_CACHE_BYTES, bufferBytes);
    this.sleep = options.sleep ?? ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
    this.maxBufferSeconds = options.maxBufferSeconds;
  }

  get state(): EngineState {
    return this.current;
  }

  subscribe(listener: (event: EngineEvent) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  unlock(): Promise<void> {
    if (this.current === "closed") return Promise.reject(new Error("the audio engine is closed"));
    let ctx: AudioContext;
    try {
      ctx = this.context();
    } catch (error) {
      this.emit({ type: "error", code: "audio_unavailable", message: (error as Error).message, url: null });
      return Promise.reject(error);
    }
    // iOS: a one-frame silent buffer started inside the tap unlocks output on older versions.
    const silence = ctx.createBufferSource();
    silence.buffer = ctx.createBuffer(1, 1, ctx.sampleRate);
    silence.connect(ctx.destination);
    silence.start(0);
    return this.wake(ctx);
  }

  /** Never rejects: when the system keeps the audio (a call still going on), the state goes back to "interrupted". */
  resume(): Promise<void> {
    if (this.ctx === null || this.current === "closed") return Promise.resolve();
    return this.wake(this.ctx).catch(() => undefined);
  }

  async pause(): Promise<void> {
    const ctx = this.ctx;
    if (ctx === null || this.master === null || this.current !== "running") return;
    this.setState("paused");
    this.dropWakeLock();
    ramp(this.master.gain, 0, ctx.currentTime, PAUSE_FADE_S);
    await this.sleep(PAUSE_FADE_S * 1000 + 20);
    // resume() may have been called during the fade: then stay running.
    if (this.state === "paused") await ctx.suspend().catch(() => undefined);
  }

  prefetch(urls: readonly string[]): void {
    for (const url of urls) void this.load(url).catch(() => undefined);
  }

  playSegment(url: string, options: { chain?: boolean } = {}): Promise<void> {
    const loading = this.load(url);
    this.holdWakeLock();
    return this.serially(async () => {
      const buffer = await this.loaded(loading, url);
      return buffer === null ? null : this.scheduleSegment(url, buffer, options.chain === true);
    }).then((voice) => voice?.ended);
  }

  startLoop(url: string): Promise<void> {
    const loading = this.load(url);
    this.holdWakeLock();
    return this.serially(async () => {
      const buffer = await this.loaded(loading, url);
      if (buffer !== null) this.scheduleLoop(url, buffer);
      return null;
    }).then(() => undefined);
  }

  stopLoop(fadeSeconds = LOOP_FADE_OUT_S): void {
    if (this.ctx === null || this.loop === null) return;
    this.fadeOut(this.loop, this.ctx.currentTime + LEAD_S, fadeSeconds);
    this.loop = null;
  }

  playClip(url: string): Promise<void> {
    const loading = this.load(url);
    this.holdWakeLock();
    return this.serially(async () => {
      const buffer = await this.loaded(loading, url);
      if (buffer === null || this.ctx === null || this.master === null) return null;
      const start = this.ctx.currentTime + LEAD_S;
      if (this.clip !== null) this.fadeOut(this.clip, start, STOP_FADE_S);
      const voice = this.startVoice(url, buffer, start, this.master, 0, false);
      this.clip = voice;
      void voice.ended.then(() => {
        if (this.clip === voice) this.clip = null;
      });
      return voice;
    }).then((voice) => voice?.ended);
  }

  playTestSound(side: Side): Promise<void> {
    let ctx: AudioContext;
    try {
      ctx = this.context();
    } catch {
      return Promise.resolve();
    }
    const master = this.master as GainNode;
    const samples = testSoundSamples(ctx.sampleRate);
    const buffer = ctx.createBuffer(1, samples.length, ctx.sampleRate);
    buffer.getChannelData(0).set(samples);
    const merger = ctx.createChannelMerger(2);
    merger.connect(master);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(merger, 0, side === "left" ? 0 : 1);
    return new Promise((resolve) => {
      source.onended = () => {
        source.disconnect();
        merger.disconnect();
        resolve();
      };
      source.start(ctx.currentTime + LEAD_S);
    });
  }

  duckLoop(db: number): void {
    if (this.ctx === null || this.loop === null) return;
    ramp(this.loop.duck.gain, dbToGain(db), this.ctx.currentTime, DUCK_RAMP_S);
  }

  stopAll(): void {
    this.wantsWakeLock = false;
    this.dropWakeLock();
    if (this.ctx === null) return;
    const at = this.ctx.currentTime + LEAD_S;
    for (const voice of this.segments) this.fadeOut(voice, at, STOP_FADE_S);
    if (this.loop !== null) this.fadeOut(this.loop, at, STOP_FADE_S);
    if (this.clip !== null) this.fadeOut(this.clip, at, STOP_FADE_S);
    this.segments = [];
    this.loop = null;
    this.clip = null;
  }

  progress(url?: string): SegmentProgress | null {
    if (this.ctx === null) return null;
    const now = this.ctx.currentTime;
    for (let i = this.segments.length - 1; i >= 0; i -= 1) {
      const voice = this.segments[i] as Voice;
      if (url !== undefined && voice.url !== url) continue;
      if (voice.start <= now && now < voice.end) {
        return { position: now - voice.start, duration: voice.end - voice.start };
      }
    }
    return null;
  }

  async close(): Promise<void> {
    this.stopAll();
    this.doc?.removeEventListener("visibilitychange", this.onVisibility);
    const ctx = this.ctx;
    this.setState("closed");
    if (ctx !== null) await ctx.close().catch(() => undefined);
  }

  /** Fetch and decode a file, or take it from the cache. Rejects with a LoadError. */
  load(url: string): Promise<AudioBuffer> {
    const cached = this.cache.get(url);
    if (cached !== undefined) return Promise.resolve(cached);
    const pending = this.loading.get(url);
    if (pending !== undefined) return pending;
    const promise = this.fetchAndDecode(url)
      .then((buffer) => {
        this.cache.set(url, buffer);
        return buffer;
      })
      .finally(() => this.loading.delete(url));
    this.loading.set(url, promise);
    return promise;
  }

  // -------------------------------------------------------------------------------------------

  private context(): AudioContext {
    if (this.ctx !== null) return this.ctx;
    // Before the context exists, so iOS treats the page as media playback (not ambient sound),
    // which plays with the silent switch on.
    if (this.nav?.audioSession !== undefined) {
      try {
        this.nav.audioSession.type = "playback";
      } catch {
        // Not settable on this browser: keep the default.
      }
    }
    const ctx = this.createContext();
    const master = ctx.createGain();
    master.connect(ctx.destination);
    ctx.addEventListener("statechange", () => this.onContextState());
    this.doc?.addEventListener("visibilitychange", this.onVisibility);
    this.ctx = ctx;
    this.master = master;
    return ctx;
  }

  /**
   * Resume the context (inside a tap), bring the master back and hold the wake lock. When the
   * system refuses (iOS during a phone call), the state goes back to "interrupted", so the screen
   * shows « Reprendre » again instead of a silent story; the promise still rejects.
   */
  private wake(ctx: AudioContext): Promise<void> {
    let resumed: Promise<void>;
    try {
      resumed = ctx.state === "running" ? Promise.resolve() : ctx.resume();
    } catch (error) {
      resumed = Promise.reject(error);
    }
    if (this.master !== null && (this.current === "paused" || this.current === "interrupted")) {
      ramp(this.master.gain, 1, ctx.currentTime, PAUSE_FADE_S);
    }
    this.setState("running");
    if (this.wantsWakeLock) void this.requestWakeLock();
    return resumed.then(
      () => undefined,
      (error: unknown) => {
        if ((ctx.state as string) !== "running" && this.ctx === ctx && this.current === "running") {
          this.setState("interrupted");
          this.dropWakeLock();
        }
        throw error;
      },
    );
  }

  private onContextState(): void {
    const state = this.ctx?.state as string | undefined;
    if (state === "running") {
      if (this.current === "interrupted" || this.current === "locked") {
        this.setState("running");
        if (this.wantsWakeLock) void this.requestWakeLock();
      }
    } else if (state === "suspended" || state === "interrupted") {
      // Our own pause() suspends while `current` is "paused"; anything else comes from the system.
      if (this.current === "running") {
        this.setState("interrupted");
        this.dropWakeLock();
      }
    } else if (state === "closed") {
      this.setState("closed");
    }
  }

  private readonly onVisibility = (): void => {
    if (this.doc?.visibilityState === "visible" && this.wantsWakeLock && this.current === "running") {
      void this.requestWakeLock();
    }
  };

  private setState(state: EngineState): void {
    if (state === this.current) return;
    this.current = state;
    this.emit({ type: "state", state });
  }

  private emit(event: EngineEvent): void {
    for (const listener of [...this.listeners]) {
      try {
        listener(event);
      } catch (error) {
        console.error(error);
      }
    }
  }

  private serially<T>(step: () => Promise<T | null>): Promise<T | null> {
    const run = this.serial.then(step).catch((error: unknown) => {
      console.error(error);
      return null;
    });
    this.serial = run;
    return run;
  }

  /** Wait for a load; on failure emit an "error" event and return null. */
  private async loaded(loading: Promise<AudioBuffer>, url: string): Promise<AudioBuffer | null> {
    try {
      const buffer = await loading;
      return this.ctx === null || this.current === "closed" ? null : buffer;
    } catch (error) {
      const code = error instanceof LoadError ? error.code : "load_failed";
      this.emit({ type: "error", code, message: `${fileName(url)}: ${(error as Error).message}`.slice(0, 300), url });
      return null;
    }
  }

  private async fetchAndDecode(url: string): Promise<AudioBuffer> {
    const bytes = await this.fetchBytes(url);
    const ctx = this.context();
    let buffer: AudioBuffer;
    try {
      buffer = await ctx.decodeAudioData(bytes);
    } catch (error) {
      throw new LoadError("decode_failed", (error as Error)?.message ?? "decodeAudioData failed");
    }
    return this.maxBufferSeconds === undefined ? buffer : shortenBuffer(ctx, buffer, this.maxBufferSeconds);
  }

  /** Fetch with a timeout; a network error or a 5xx is tried once more. */
  private async fetchBytes(url: string): Promise<ArrayBuffer> {
    for (let attempt = 1; ; attempt += 1) {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
      let problem: string;
      try {
        const response = await this.fetchImpl(url, { signal: controller.signal });
        if (response.ok) return await response.arrayBuffer();
        problem = `HTTP ${response.status}`;
        if (response.status < 500) throw new LoadError("load_failed", problem);
      } catch (error) {
        if (error instanceof LoadError) throw error;
        problem = (error as Error)?.message ?? "network error";
      } finally {
        clearTimeout(timer);
      }
      if (attempt >= 2) throw new LoadError("load_failed", problem);
      await this.sleep(FETCH_RETRY_DELAY_MS);
    }
  }

  private scheduleSegment(url: string, buffer: AudioBuffer, chain: boolean): Voice | null {
    const ctx = this.ctx;
    if (ctx === null || this.master === null) return null;
    const now = ctx.currentTime;
    const previous = this.segments.at(-1);
    let start = now + LEAD_S;
    let fadeIn = 0;
    const plan = previous === undefined ? null : tailPlan(now, previous.start, previous.end, SEGMENT_CROSSFADE_S);
    if (chain && previous !== undefined && plan !== null && !plan.late) {
      start = plan.start;
      this.fadeOut(previous, plan.start, plan.fade);
    } else {
      if (this.loop !== null) {
        this.fadeOut(this.loop, start, LOOP_FADE_OUT_S);
        this.loop = null;
        fadeIn = SEGMENT_FADE_IN_S;
      }
      for (const voice of this.segments) this.fadeOut(voice, start, STOP_FADE_S);
      if (this.clip !== null) this.fadeOut(this.clip, start, STOP_FADE_S);
    }
    const voice = this.startVoice(url, buffer, start, this.master, fadeIn, false);
    this.segments.push(voice);
    void voice.ended.then(() => {
      this.segments = this.segments.filter((candidate) => candidate !== voice);
    });
    return voice;
  }

  private scheduleLoop(url: string, buffer: AudioBuffer): void {
    const ctx = this.ctx;
    if (ctx === null || this.master === null) return;
    const now = ctx.currentTime;
    const previous = this.segments.at(-1);
    const plan = previous === undefined ? null : tailPlan(now, previous.start, previous.end, LOOP_CROSSFADE_S);
    let start = now + LEAD_S;
    let fade = LOOP_CROSSFADE_S;
    if (previous !== undefined && plan !== null && !plan.late) {
      start = plan.start;
      fade = plan.fade;
      this.fadeOut(previous, start, fade);
    }
    if (this.loop !== null) this.fadeOut(this.loop, start, fade);
    const duck = ctx.createGain();
    duck.connect(this.master);
    const voice = this.startVoice(url, buffer, start, duck, fade, true);
    this.loop = { ...voice, duck };
    void voice.ended.then(() => duck.disconnect());
  }

  private startVoice(url: string, buffer: AudioBuffer, start: number, output: AudioNode, fadeIn: number, loop: boolean): Voice {
    const ctx = this.ctx as AudioContext;
    const fadeInNode = ctx.createGain();
    const fadeOutNode = ctx.createGain();
    fadeInNode.connect(fadeOutNode);
    fadeOutNode.connect(output);
    if (fadeIn > 0) {
      fadeInNode.gain.value = 0;
      fadeInNode.gain.setValueCurveAtTime(fadeCurve("in"), start, Math.max(MIN_FADE_S, fadeIn));
    }
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.loop = loop;
    source.connect(fadeInNode);
    const ended = new Promise<void>((resolve) => {
      source.onended = () => {
        source.disconnect();
        fadeOutNode.disconnect();
        resolve();
      };
    });
    source.start(start);
    return {
      url,
      source,
      fadeIn: fadeInNode,
      fadeOut: fadeOutNode,
      start,
      end: loop ? Number.POSITIVE_INFINITY : start + buffer.duration,
      ended,
      fading: false,
    };
  }

  /** Fade a voice out from `at` over `duration` seconds, then stop it. A voice fades out once. */
  private fadeOut(voice: Voice, at: number, duration: number): void {
    const length = Math.max(MIN_FADE_S, duration);
    if (!voice.fading) {
      voice.fading = true;
      voice.fadeOut.gain.setValueCurveAtTime(fadeCurve("out"), at, length);
    }
    try {
      voice.source.stop(Math.min(voice.end, at + length));
    } catch {
      // Some browsers refuse a second stop(): the first one already ends the voice.
    }
  }

  private holdWakeLock(): void {
    this.wantsWakeLock = true;
    if (this.current === "running" || this.current === "locked") void this.requestWakeLock();
  }

  /** Keep the screen on while the story plays (PRD 14.3). Failures are ignored: it is a comfort. */
  private async requestWakeLock(): Promise<void> {
    const api = this.nav?.wakeLock;
    if (api === undefined || this.wakeLock !== null || this.wakeLockPending) return;
    if (this.doc !== undefined && this.doc.visibilityState !== "visible") return;
    this.wakeLockPending = true;
    try {
      const sentinel = await api.request("screen");
      if (!this.wantsWakeLock || this.current === "paused" || this.current === "interrupted" || this.current === "closed") {
        await sentinel.release().catch(() => undefined);
        return;
      }
      this.wakeLock = sentinel;
      sentinel.addEventListener?.("release", () => {
        if (this.wakeLock === sentinel) this.wakeLock = null;
      });
    } catch {
      // Not allowed (page hidden, battery saver): playback goes on without it.
    } finally {
      this.wakeLockPending = false;
    }
  }

  private dropWakeLock(): void {
    const sentinel = this.wakeLock;
    this.wakeLock = null;
    if (sentinel !== null) void sentinel.release().catch(() => undefined);
  }
}

/** Move a parameter from its current value to `target` over `duration`, from `now`. */
function ramp(param: AudioParam, target: number, now: number, duration: number): void {
  param.cancelScheduledValues(now);
  param.setValueAtTime(param.value, now);
  param.linearRampToValueAtTime(target, now + duration);
}
