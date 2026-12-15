/**
 * lib/audio/recorder.ts: downsampling to 16 kHz, the WAV file the browser sends to /api/talk, the
 * input meter, and the recorder itself with a fake microphone, AudioContext and worklet. The WAV
 * is also read back with the server's own reader (lib/talk/wav.ts), so both sides agree.
 */

import { describe, expect, it } from "vitest";
import {
  downsample,
  encodeWav,
  joinChunks,
  meterLevel,
  MIC_CONSTRAINTS,
  MicRecorder,
  RecorderError,
  recorderErrorOf,
  toInt16,
  WORKLET_URL,
} from "@/lib/audio/recorder";
import { readWav } from "@/lib/talk/wav";
import { TALK_AUDIO_SAMPLE_RATE, TALK_MAX_BODY_BYTES } from "@/lib/server/contract";
import { settle } from "./helpers/fake-audio";

const sine = (frequency: number, rate: number, seconds: number, amplitude = 0.8): Float32Array => {
  const samples = new Float32Array(Math.round(rate * seconds));
  for (let i = 0; i < samples.length; i += 1) samples[i] = amplitude * Math.sin((2 * Math.PI * frequency * i) / rate);
  return samples;
};

const rms = (samples: Float32Array): number => Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length);

/** The middle of a signal, away from the filter's edges. */
const middle = (samples: Float32Array, margin = 200): Float32Array => samples.subarray(margin, samples.length - margin);

describe("downsample", () => {
  it("gives floor(length * 16000 / rate) samples from 48 kHz and 44.1 kHz", () => {
    expect(downsample(new Float32Array(48_000), 48_000)).toHaveLength(16_000);
    expect(downsample(new Float32Array(44_100), 44_100)).toHaveLength(16_000);
    expect(downsample(new Float32Array(48_001), 48_000)).toHaveLength(16_000);
    expect(downsample(new Float32Array(1000), 44_100)).toHaveLength(362);
    expect(downsample(new Float32Array(0), 48_000)).toHaveLength(0);
  });

  it("keeps a constant signal constant, edges included", () => {
    const out = downsample(new Float32Array(4800).fill(0.5), 48_000);
    expect(out).toHaveLength(1600);
    for (const value of out) expect(value).toBeCloseTo(0.5, 5);
  });

  it.each([48_000, 44_100])("keeps a 1 kHz tone from %i Hz: same amplitude and phase at 16 kHz", (rate) => {
    const out = downsample(sine(1000, rate, 0.5), rate);
    const expected = sine(1000, TALK_AUDIO_SAMPLE_RATE, 0.5);
    let worst = 0;
    for (let i = 100; i < out.length - 100; i += 1) worst = Math.max(worst, Math.abs((out[i] as number) - (expected[i] as number)));
    expect(worst).toBeLessThan(0.01);
    expect(rms(middle(out))).toBeCloseTo(0.8 / Math.SQRT2, 2);
  });

  it.each([48_000, 44_100])("removes a 12 kHz tone from %i Hz instead of folding it into the speech band", (rate) => {
    const out = downsample(sine(12_000, rate, 0.5), rate);
    // A plain decimation would turn it into a 4 kHz tone at full level.
    expect(rms(middle(out))).toBeLessThan(0.001);
  });

  it("copies the signal when the rate is already 16 kHz, and refuses to upsample", () => {
    const input = Float32Array.from([0.1, -0.2, 0.3]);
    const out = downsample(input, 16_000);
    expect(Array.from(out)).toEqual(Array.from(input));
    expect(out).not.toBe(input);
    expect(() => downsample(input, 8000)).toThrow(RangeError);
    expect(() => downsample(input, 0)).toThrow(RangeError);
    expect(() => downsample(input, Number.NaN)).toThrow(RangeError);
  });
});

describe("encodeWav", () => {
  const ascii = (bytes: Uint8Array, at: number) => String.fromCharCode(...bytes.subarray(at, at + 4));

  it("writes the 44-byte PCM header of a 16 kHz, mono, 16-bit file", () => {
    const wav = encodeWav(new Float32Array(1600));
    const view = new DataView(wav.buffer);
    expect(wav).toHaveLength(44 + 3200);
    expect(ascii(wav, 0)).toBe("RIFF");
    expect(view.getUint32(4, true)).toBe(36 + 3200);
    expect(ascii(wav, 8)).toBe("WAVE");
    expect(ascii(wav, 12)).toBe("fmt ");
    expect(view.getUint32(16, true)).toBe(16);
    expect(view.getUint16(20, true)).toBe(1); // PCM
    expect(view.getUint16(22, true)).toBe(1); // mono
    expect(view.getUint32(24, true)).toBe(16_000);
    expect(view.getUint32(28, true)).toBe(32_000);
    expect(view.getUint16(32, true)).toBe(2);
    expect(view.getUint16(34, true)).toBe(16);
    expect(ascii(wav, 36)).toBe("data");
    expect(view.getUint32(40, true)).toBe(3200);
  });

  it("writes each sample as a clipped, rounded 16-bit little-endian integer", () => {
    const values = [0, 1, -1, 0.5, -0.5, 2, -2, Number.NaN, 0.25];
    const wav = encodeWav(Float32Array.from(values));
    const view = new DataView(wav.buffer);
    const read = values.map((_, i) => view.getInt16(44 + 2 * i, true));
    expect(read).toEqual([0, 32767, -32768, 16384, -16384, 32767, -32768, 0, 8192]);
    expect(wav[44 + 2]).toBe(0xff); // 32767 = 0x7fff, low byte first
    expect(wav[44 + 3]).toBe(0x7f);
    expect(toInt16(Number.POSITIVE_INFINITY)).toBe(32767);
    expect(toInt16(-0.000001)).toBe(0);
  });

  it("is read by the server as 16 kHz mono PCM, and 20 seconds fit in one /api/talk call", () => {
    const wav = encodeWav(new Float32Array(20 * 16_000));
    expect(readWav(wav)).toEqual({ sampleRate: 16_000, channels: 1, bitsPerSample: 16, dataBytes: 640_000, seconds: 20 });
    expect(wav.length).toBeLessThan(TALK_MAX_BODY_BYTES - 16_000);
    expect(readWav(encodeWav(new Float32Array(0)))).toMatchObject({ dataBytes: 0, seconds: 0 });
  });
});

describe("meterLevel and joinChunks", () => {
  it("maps the RMS level from -60 dBFS (0) to 0 dBFS (1)", () => {
    expect(meterLevel(new Float32Array(128))).toBe(0);
    expect(meterLevel(new Float32Array(0))).toBe(0);
    expect(meterLevel(new Float32Array(128).fill(1))).toBe(1);
    expect(meterLevel(new Float32Array(128).fill(10 ** (-30 / 20)))).toBeCloseTo(0.5, 5);
    expect(meterLevel(new Float32Array(128).fill(1e-5))).toBe(0);
  });

  it("joins chunks and cuts them at the frame count", () => {
    const joined = joinChunks([Float32Array.from([1, 2]), Float32Array.from([3, 4, 5])], 4);
    expect(Array.from(joined)).toEqual([1, 2, 3, 4]);
  });
});

// ---------------------------------------------------------------------------------------------
// MicRecorder with fakes
// ---------------------------------------------------------------------------------------------

class FakeTrack {
  stopped = false;
  stop(): void {
    this.stopped = true;
  }
}

class FakeStream {
  readonly track = new FakeTrack();
  getTracks(): FakeTrack[] {
    return [this.track];
  }
}

class FakeNode {
  readonly connections: unknown[] = [];
  disconnected = false;
  connect(node: unknown): unknown {
    this.connections.push(node);
    return node;
  }
  disconnect(): void {
    this.disconnected = true;
  }
}

/** The page side of the worklet: the test plays the worklet by posting chunks and "done". */
class FakeWorkletNode extends FakeNode {
  readonly received: unknown[] = [];
  /** Answer "stop" with the last chunk and "done", as public/recorder-worklet.js does. */
  answersStop = true;
  readonly port = {
    onmessage: null as ((event: MessageEvent) => void) | null,
    postMessage: (message: unknown) => {
      this.received.push(message);
      if (message === "stop" && this.answersStop) {
        queueMicrotask(() => {
          this.post(new Float32Array(480).fill(0.1));
          this.post("done");
        });
      }
    },
  };

  post(data: unknown): void {
    this.port.onmessage?.({ data } as MessageEvent);
  }
}

class FakeRecordingContext {
  readonly sampleRate: number;
  state = "suspended";
  closed = false;
  resumed = 0;
  readonly destination = new FakeNode();
  readonly modules: string[] = [];
  readonly sources: FakeNode[] = [];
  moduleError: Error | null = null;
  readonly audioWorklet = {
    addModule: async (url: string) => {
      this.modules.push(url);
      if (this.moduleError !== null) throw this.moduleError;
    },
  };

  constructor(sampleRate = 48_000) {
    this.sampleRate = sampleRate;
  }

  async resume(): Promise<void> {
    this.resumed += 1;
    this.state = "running";
  }

  async close(): Promise<void> {
    this.closed = true;
    this.state = "closed";
  }

  createMediaStreamSource(stream: FakeStream): FakeNode {
    const node = Object.assign(new FakeNode(), { stream });
    this.sources.push(node);
    return node;
  }
}

interface Rig {
  recorder: MicRecorder;
  contexts: FakeRecordingContext[];
  nodes: FakeWorkletNode[];
  streams: FakeStream[];
  requests: MediaStreamConstraints[];
  session: { type: string };
  /** What getUserMedia does next: grant, or reject with this error name. */
  mic: { refuse: string | null; hold: boolean; release: (() => void) | null };
}

function rig(options: { rate?: number; mediaDevices?: boolean } = {}): Rig {
  const contexts: FakeRecordingContext[] = [];
  const nodes: FakeWorkletNode[] = [];
  const streams: FakeStream[] = [];
  const requests: MediaStreamConstraints[] = [];
  const session = { type: "playback" };
  const mic: Rig["mic"] = { refuse: null, hold: false, release: null };
  const getUserMedia = (constraints: MediaStreamConstraints): Promise<MediaStream> => {
    requests.push(constraints);
    if (mic.refuse !== null) return Promise.reject(Object.assign(new Error(`${mic.refuse} from the fake`), { name: mic.refuse }));
    const stream = new FakeStream();
    streams.push(stream);
    if (!mic.hold) return Promise.resolve(stream as unknown as MediaStream);
    return new Promise((resolve) => {
      mic.release = () => resolve(stream as unknown as MediaStream);
    });
  };
  const recorder = new MicRecorder({
    navigator: { mediaDevices: options.mediaDevices === false ? undefined : { getUserMedia }, audioSession: session },
    createContext: () => {
      const ctx = new FakeRecordingContext(options.rate);
      contexts.push(ctx);
      return ctx as unknown as AudioContext;
    },
    createWorklet: () => {
      const node = new FakeWorkletNode();
      nodes.push(node);
      return node as unknown as AudioWorkletNode;
    },
    sleep: () => Promise.resolve(),
  });
  return { recorder, contexts, nodes, streams, requests, session, mic };
}

describe("MicRecorder", () => {
  it("opens the microphone with echo cancellation and noise suppression, mono, and the worklet", async () => {
    const r = rig();
    expect(r.recorder.supported).toBe(true);
    await r.recorder.start();
    expect(r.requests).toEqual([MIC_CONSTRAINTS]);
    expect(r.requests[0]?.audio).toEqual({ echoCancellation: true, noiseSuppression: true, channelCount: 1 });
    const ctx = r.contexts[0] as FakeRecordingContext;
    expect(ctx.resumed).toBe(1);
    expect(ctx.modules).toEqual([WORKLET_URL]);
    // microphone -> worklet -> destination (silent: it keeps the worklet running)
    expect(ctx.sources[0]?.connections).toEqual([r.nodes[0]]);
    expect(r.nodes[0]?.connections).toEqual([ctx.destination]);
    expect(r.session.type).toBe("play-and-record");
  });

  it("returns a 16 kHz WAV of what was said, reports levels, and releases the microphone", async () => {
    const r = rig();
    const levels: number[] = [];
    await r.recorder.start((level) => levels.push(level));
    const node = r.nodes[0] as FakeWorkletNode;
    node.post(new Float32Array(2048).fill(10 ** (-30 / 20)));
    node.post(new Float32Array(2048));
    node.post("not audio");
    expect(levels).toHaveLength(2);
    expect(levels[0]).toBeCloseTo(0.5, 5);

    const { wav, seconds } = await r.recorder.stop();
    expect(node.received).toEqual(["stop"]);
    // 2048 + 2048 + 480 (the last chunk the worklet sends on stop) frames at 48 kHz
    const frames = Math.floor(((2048 * 2 + 480) * 16_000) / 48_000);
    expect(wav).toHaveLength(44 + frames * 2);
    expect(seconds).toBeCloseTo(frames / 16_000, 6);
    expect(readWav(wav)).toMatchObject({ sampleRate: 16_000, channels: 1, bitsPerSample: 16 });
    const view = new DataView(wav.buffer);
    expect(view.getInt16(44 + 2 * 300, true)).toBe(toInt16(10 ** (-30 / 20)));

    expect(r.streams[0]?.track.stopped).toBe(true);
    expect(r.contexts[0]?.closed).toBe(true);
    expect(node.disconnected).toBe(true);
    expect(r.session.type).toBe("playback");
    expect(r.recorder.recording).toBe(false);
    await expect(r.recorder.stop()).rejects.toMatchObject({ code: "failed" });
  });

  it("keeps at most 20 seconds", async () => {
    const r = rig({ rate: 44_100 });
    await r.recorder.start();
    const node = r.nodes[0] as FakeWorkletNode;
    for (let i = 0; i < 25; i += 1) node.post(new Float32Array(44_100).fill(0.2));
    const { seconds, wav } = await r.recorder.stop();
    expect(seconds).toBe(20);
    expect(readWav(wav)).toMatchObject({ seconds: 20 });
  });

  it("stops even when the worklet does not answer (suspended audio)", async () => {
    const r = rig();
    await r.recorder.start();
    const node = r.nodes[0] as FakeWorkletNode;
    node.answersStop = false;
    node.post(new Float32Array(4800));
    const { seconds } = await r.recorder.stop();
    expect(seconds).toBeCloseTo(0.1, 6);
    expect(r.streams[0]?.track.stopped).toBe(true);
  });

  it.each([
    ["NotAllowedError", "denied"],
    ["SecurityError", "denied"],
    ["NotFoundError", "unavailable"],
    ["NotReadableError", "unavailable"],
    ["AbortError", "failed"],
  ])("turns %s into a RecorderError '%s' and releases everything", async (name, code) => {
    const r = rig();
    r.mic.refuse = name;
    const error = await r.recorder.start().catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(RecorderError);
    expect(error).toMatchObject({ code });
    expect(r.contexts[0]?.closed).toBe(true);
    expect(r.session.type).toBe("playback");
    expect(r.recorder.recording).toBe(false);
  });

  it("releases a microphone that opened when the worklet module failed to load", async () => {
    const r = rig();
    const ctx = new FakeRecordingContext();
    ctx.moduleError = new Error("404");
    const recorder = new MicRecorder({
      navigator: { mediaDevices: { getUserMedia: async () => r.streams[r.streams.push(new FakeStream()) - 1] as unknown as MediaStream } },
      createContext: () => ctx as unknown as AudioContext,
      createWorklet: () => new FakeWorkletNode() as unknown as AudioWorkletNode,
    });
    await expect(recorder.start()).rejects.toMatchObject({ code: "unavailable" });
    expect(r.streams[0]?.track.stopped).toBe(true);
    expect(ctx.closed).toBe(true);
  });

  it("cancels while the browser asks for the microphone: the stream that comes later is stopped", async () => {
    const r = rig();
    r.mic.hold = true;
    const starting = r.recorder.start().catch((reason: unknown) => reason);
    await settle();
    r.recorder.cancel();
    expect(r.contexts[0]?.closed).toBe(true);
    r.mic.release?.();
    expect(await starting).toMatchObject({ code: "cancelled" });
    expect(r.streams[0]?.track.stopped).toBe(true);
    expect(r.nodes).toHaveLength(0);
  });

  it("is not supported without getUserMedia, and says so without asking", async () => {
    const r = rig({ mediaDevices: false });
    expect(r.recorder.supported).toBe(false);
    await expect(r.recorder.start()).rejects.toMatchObject({ code: "unavailable" });
    expect(r.contexts).toHaveLength(0);
  });

  it("refuses a second start while recording", async () => {
    const r = rig();
    await r.recorder.start();
    await expect(r.recorder.start()).rejects.toMatchObject({ code: "failed" });
    r.recorder.cancel();
    expect(r.streams[0]?.track.stopped).toBe(true);
  });

  it("maps unknown errors to 'failed'", () => {
    expect(recorderErrorOf("boom")).toMatchObject({ code: "failed", message: "boom" });
    expect(recorderErrorOf(null)).toMatchObject({ code: "failed" });
  });
});
