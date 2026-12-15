/**
 * Fakes for the audio layer.
 *
 * FakeAudioContext: just enough of Web Audio for lib/audio/engine.ts. Time stands still until a test
 * moves `currentTime`; sources end when a test calls `end()`. Every automation call is recorded,
 * and a curve that overlaps another curve on the same parameter throws, as Chrome does.
 *
 * FakeAudioPort: stands in for the whole engine in session tests. It records commands as short
 * strings ("segment intro.rich", "loop intro.loop.rich") and lets the test end segments and clips.
 */

import type { AudioPort, EngineEvent, EngineState, SegmentProgress, Side } from "@/lib/audio/engine";

export interface ParamEvent {
  type: "set" | "linear" | "curve" | "cancel";
  time: number;
  value?: number;
  duration?: number;
  curve?: number[];
}

export class FakeParam {
  readonly events: ParamEvent[] = [];
  constructor(public value = 1) {}

  setValueAtTime(value: number, time: number): this {
    this.events.push({ type: "set", value, time });
    return this;
  }

  linearRampToValueAtTime(value: number, time: number): this {
    this.events.push({ type: "linear", value, time });
    return this;
  }

  setValueCurveAtTime(values: ArrayLike<number>, time: number, duration: number): this {
    for (const event of this.events) {
      if (event.type === "curve" && time < event.time + (event.duration ?? 0) && event.time < time + duration) {
        throw new Error("NotSupportedError: setValueCurveAtTime overlaps another curve");
      }
    }
    this.events.push({ type: "curve", time, duration, curve: Array.from(values) });
    return this;
  }

  cancelScheduledValues(time: number): this {
    this.events.push({ type: "cancel", time });
    return this;
  }

  curves(): ParamEvent[] {
    return this.events.filter((event) => event.type === "curve");
  }
}

export class FakeNode {
  readonly connections: { node: FakeNode; output?: number; input?: number }[] = [];
  disconnected = false;

  connect(node: FakeNode, output?: number, input?: number): FakeNode {
    this.connections.push({ node, output, input });
    return node;
  }

  disconnect(): void {
    this.disconnected = true;
  }
}

export class FakeGain extends FakeNode {
  readonly gain = new FakeParam(1);
}

export class FakeBuffer {
  readonly channels: Float32Array[];
  constructor(
    readonly numberOfChannels: number,
    readonly length: number,
    readonly sampleRate: number,
    readonly name = "",
  ) {
    this.channels = Array.from({ length: numberOfChannels }, () => new Float32Array(Math.min(length, 1_000_000)));
  }

  get duration(): number {
    return this.length / this.sampleRate;
  }

  getChannelData(channel: number): Float32Array {
    return this.channels[channel] as Float32Array;
  }
}

export class FakeSource extends FakeNode {
  buffer: FakeBuffer | null = null;
  loop = false;
  startedAt: number | null = null;
  stoppedAt: number | null = null;
  onended: (() => void) | null = null;

  start(when = 0): void {
    this.startedAt = when;
  }

  stop(when = 0): void {
    this.stoppedAt = when;
  }

  /** The source reached its end (or its stop time). */
  end(): void {
    this.onended?.();
  }
}

/** Audio "files" for the fake fetch: a duration in seconds, or a failure. */
export type FakeFile = number | "corrupt" | 404 | 500;

export class FakeAudioContext {
  currentTime = 0;
  readonly sampleRate = 48_000;
  state: string = "suspended";
  readonly destination = new FakeNode();
  readonly sources: FakeSource[] = [];
  readonly gains: FakeGain[] = [];
  readonly mergers: FakeNode[] = [];
  suspendCalls = 0;
  resumeCalls = 0;
  private readonly listeners = new Set<() => void>();

  createGain(): FakeGain {
    const gain = new FakeGain();
    this.gains.push(gain);
    return gain;
  }

  createBufferSource(): FakeSource {
    const source = new FakeSource();
    this.sources.push(source);
    return source;
  }

  createBuffer(channels: number, length: number, sampleRate: number): FakeBuffer {
    return new FakeBuffer(channels, length, sampleRate);
  }

  createChannelMerger(): FakeNode {
    const merger = new FakeNode();
    this.mergers.push(merger);
    return merger;
  }

  /** The fake fetch sends `{"name":..., "duration":...}`, or the text "corrupt". */
  async decodeAudioData(bytes: ArrayBuffer): Promise<FakeBuffer> {
    const text = new TextDecoder().decode(bytes);
    if (text === "corrupt") throw new Error("EncodingError: unable to decode audio data");
    const { name, duration } = JSON.parse(text) as { name: string; duration: number };
    return new FakeBuffer(2, Math.round(duration * this.sampleRate), this.sampleRate, name);
  }

  async resume(): Promise<void> {
    this.resumeCalls += 1;
    this.setState("running");
  }

  async suspend(): Promise<void> {
    this.suspendCalls += 1;
    this.setState("suspended");
  }

  async close(): Promise<void> {
    this.setState("closed");
  }

  addEventListener(type: string, listener: () => void): void {
    if (type === "statechange") this.listeners.add(listener);
  }

  removeEventListener(type: string, listener: () => void): void {
    if (type === "statechange") this.listeners.delete(listener);
  }

  /** Change the state as the browser would (phone call: "interrupted"), and fire statechange. */
  setState(state: string): void {
    if (state === this.state) return;
    this.state = state;
    for (const listener of [...this.listeners]) listener();
  }

  /** Sources that play a file of this name (the unlock and test sounds have no name). */
  sourcesOf(name: string): FakeSource[] {
    return this.sources.filter((source) => source.buffer?.name === name);
  }

  sourceOf(name: string): FakeSource {
    const found = this.sourcesOf(name);
    if (found.length !== 1) throw new Error(`expected one source for ${name}, found ${found.length}`);
    return found[0] as FakeSource;
  }
}

/** Gain nodes after a source, in order: fade in, fade out, then (for a loop) duck. */
export function gainsAfter(source: FakeNode): FakeGain[] {
  const chain: FakeGain[] = [];
  let node: FakeNode | undefined = source.connections[0]?.node;
  while (node instanceof FakeGain) {
    chain.push(node);
    node = node.connections[0]?.node;
  }
  return chain;
}

/** A fetch that serves FakeFiles by the last part of the URL, and counts calls per file. */
export function fakeAudioFetch(files: Record<string, FakeFile>): typeof fetch & { calls: Map<string, number> } {
  const calls = new Map<string, number>();
  const impl = async (input: RequestInfo | URL): Promise<Response> => {
    const name = String(input).split("/").pop() ?? "";
    calls.set(name, (calls.get(name) ?? 0) + 1);
    const file = files[name];
    if (file === undefined || file === 404) return new Response("not found", { status: 404 });
    if (file === 500) return new Response("error", { status: 500 });
    if (file === "corrupt") return new Response("corrupt");
    return new Response(JSON.stringify({ name, duration: file }));
  };
  return Object.assign(impl as typeof fetch, { calls });
}

/** Let promise chains settle (several hops of async functions). */
export async function settle(turns = 50): Promise<void> {
  for (let i = 0; i < turns; i += 1) await Promise.resolve();
}

// ---------------------------------------------------------------------------------------------

interface Pending {
  name: string;
  resolve: () => void;
}

/** File name of a URL, for short logs. */
export function fileOf(url: string): string {
  return (url.split("/").pop() ?? url).replace(/\.000000\.(m4a|flac)$/, "");
}

export class FakeAudioPort implements AudioPort {
  state: EngineState = "locked";
  /** Commands in order: "unlock", "segment intro.rich", "chain bridge.rich", "loop intro.loop.rich", "clip ...". */
  readonly log: string[] = [];
  readonly prefetched: string[] = [];
  private readonly segments: Pending[] = [];
  private readonly clips: Pending[] = [];
  private readonly listeners = new Set<(event: EngineEvent) => void>();

  subscribe(listener: (event: EngineEvent) => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  unlock(): Promise<void> {
    this.log.push("unlock");
    this.state = "running";
    return Promise.resolve();
  }

  prefetch(urls: readonly string[]): void {
    this.prefetched.push(...urls);
  }

  playSegment(url: string, options: { chain?: boolean } = {}): Promise<void> {
    const name = fileOf(url);
    this.log.push(`${options.chain === true ? "chain" : "segment"} ${name}`);
    return new Promise((resolve) => this.segments.push({ name, resolve }));
  }

  startLoop(url: string): Promise<void> {
    this.log.push(`loop ${fileOf(url)}`);
    return Promise.resolve();
  }

  stopLoop(): void {
    this.log.push("stopLoop");
  }

  playClip(url: string): Promise<void> {
    const name = fileOf(url);
    this.log.push(`clip ${name}`);
    return new Promise((resolve) => this.clips.push({ name, resolve }));
  }

  playTestSound(side: Side): Promise<void> {
    this.log.push(`test ${side}`);
    return Promise.resolve();
  }

  duckLoop(db: number): void {
    this.log.push(`duck ${db}`);
  }

  pause(): Promise<void> {
    this.log.push("pause");
    this.state = "paused";
    return Promise.resolve();
  }

  resume(): Promise<void> {
    this.log.push("resume");
    this.state = "running";
    this.emit({ type: "state", state: "running" });
    return Promise.resolve();
  }

  stopAll(): void {
    this.log.push("stopAll");
  }

  /** Calls of progress(), with the URL asked for. */
  readonly progressCalls: (string | undefined)[] = [];
  /** What progress() answers. */
  progressValue: SegmentProgress | null = null;

  progress(url?: string): SegmentProgress | null {
    this.progressCalls.push(url);
    return this.progressValue;
  }

  close(): Promise<void> {
    return Promise.resolve();
  }

  // Test controls ------------------------------------------------------------------------------

  emit(event: EngineEvent): void {
    if (event.type === "state") this.state = event.state;
    for (const listener of [...this.listeners]) listener(event);
  }

  /** Names of the segments waiting to end, oldest first. */
  get pendingSegments(): string[] {
    return this.segments.map((segment) => segment.name);
  }

  get pendingClips(): string[] {
    return this.clips.map((clip) => clip.name);
  }

  /** End the oldest playing segment and let the flow react. Returns its name. */
  async finishSegment(): Promise<string> {
    const segment = this.segments.shift();
    if (segment === undefined) throw new Error("no segment is playing");
    segment.resolve();
    await settle();
    return segment.name;
  }

  async finishClip(): Promise<string> {
    const clip = this.clips.shift();
    if (clip === undefined) throw new Error("no clip is playing");
    clip.resolve();
    await settle();
    return clip.name;
  }
}
