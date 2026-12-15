/**
 * Microphone recorder of the talk scenes (PRD 14.6, M5): one spoken input as a WAV file.
 *
 *   const recorder = new MicRecorder();
 *   await recorder.start((level) => meter(level));  // call inside the tap: asks for the microphone
 *   const { wav, seconds } = await recorder.stop();  // WAV, 16 kHz, mono, 16-bit; microphone released
 *
 * getUserMedia asks for one channel with echo cancellation and noise suppression. An AudioWorklet
 * (public/recorder-worklet.js) copies the samples to the page; they are downsampled to 16 kHz and
 * written as a WAV file here, in the browser. WAV sounds the same from Safari and Chrome, where
 * their compressed formats differ (PRD 14.6). A recording keeps at most RECORDER_MAX_SECONDS.
 *
 * Each recording has its own AudioContext, created inside the tap and closed with the microphone at
 * the end of the turn, so nothing stays open between turns and the player's AudioContext
 * (lib/audio/engine.ts) keeps playing untouched. On Safari, the audio session type goes to
 * "play-and-record" while the microphone is open, then back to what it was ("playback").
 *
 * The pure parts (downsample, encodeWav, meterLevel) are unit-tested in Node; tests inject fakes
 * for the browser parts.
 */

import { TALK_AUDIO_SAMPLE_RATE } from "@/lib/server/contract";

/** Longest recording, in seconds (PRD 14.4). The server accepts up to 25 s. */
export const RECORDER_MAX_SECONDS = 20;
export const WORKLET_URL = "/recorder-worklet.js";
export const WORKLET_NAME = "earscape-recorder";
/** How long stop() waits for the worklet's last samples before it closes anyway (suspended audio). */
export const STOP_TIMEOUT_MS = 1000;

/** PRD 14.6: echo cancellation and noise suppression on, one channel. */
export const MIC_CONSTRAINTS: MediaStreamConstraints = {
  audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
  video: false,
};

// ---------------------------------------------------------------------------------------------
// Pure helpers (unit-tested)
// ---------------------------------------------------------------------------------------------

/** Half the length of the low-pass filter, in samples of the output rate. */
const FILTER_HALF_WIDTH = 12;
/** Cutoff of the low-pass filter, as a share of the output Nyquist frequency (7 kHz at 16 kHz). */
const FILTER_CUTOFF = 0.875;
/** Positions between two input samples that get their own row of weights. */
const FILTER_PHASES = 64;

const sinc = (x: number): number => (x === 0 ? 1 : Math.sin(Math.PI * x) / (Math.PI * x));
/** Blackman window on [-1, 1]: 1 in the middle, 0 at both ends. */
const blackman = (t: number): number => 0.42 + 0.5 * Math.cos(Math.PI * t) + 0.08 * Math.cos(2 * Math.PI * t);

/**
 * Weights of the low-pass filter for each phase (where the output instant falls between two input
 * samples). Each row sums to 1, so a constant signal keeps its value.
 */
function filterTable(ratio: number, half: number): Float32Array[] {
  const cutoff = (FILTER_CUTOFF * 0.5) / ratio; // cycles per input sample
  const rows: Float32Array[] = [];
  for (let phase = 0; phase < FILTER_PHASES; phase += 1) {
    const offset = phase / FILTER_PHASES;
    const row = new Float32Array(2 * half + 1);
    let total = 0;
    for (let k = -half; k <= half; k += 1) {
      const x = k - offset; // distance from the output instant to this input sample
      const weight = sinc(2 * cutoff * x) * blackman(x / (half + 1));
      row[k + half] = weight;
      total += weight;
    }
    for (let k = 0; k < row.length; k += 1) row[k] = (row[k] as number) / total;
    rows.push(row);
  }
  return rows;
}

/**
 * Lower the sample rate of a mono signal, for example from 48 kHz or 44.1 kHz to 16 kHz. A
 * windowed-sinc low-pass filter (Blackman) removes what the new rate cannot hold, so high
 * frequencies do not fold back into the speech band. Output sample i is the filtered input at
 * i / toRate seconds; the output has floor(length * toRate / fromRate) samples. Samples beyond the
 * edges count as the first and last sample. The same rate returns a copy.
 */
export function downsample(input: Float32Array, fromRate: number, toRate: number = TALK_AUDIO_SAMPLE_RATE): Float32Array<ArrayBuffer> {
  if (!Number.isFinite(fromRate) || !Number.isFinite(toRate) || fromRate <= 0 || toRate <= 0) {
    throw new RangeError("sample rates must be positive numbers");
  }
  if (fromRate < toRate) throw new RangeError(`cannot downsample from ${fromRate} Hz to ${toRate} Hz`);
  if (fromRate === toRate) return Float32Array.from(input);

  const ratio = fromRate / toRate;
  const length = Math.floor((input.length * toRate) / fromRate);
  const half = Math.ceil(FILTER_HALF_WIDTH * ratio);
  const table = filterTable(ratio, half);
  const output = new Float32Array(length);
  const last = input.length - 1;
  for (let i = 0; i < length; i += 1) {
    const center = i * ratio;
    let base = Math.floor(center);
    let phase = Math.round((center - base) * FILTER_PHASES);
    if (phase === FILTER_PHASES) {
      base += 1;
      phase = 0;
    }
    const weights = table[phase] as Float32Array;
    const first = base - half;
    let sum = 0;
    if (first >= 0 && base + half <= last) {
      for (let k = 0; k < weights.length; k += 1) sum += (weights[k] as number) * (input[first + k] as number);
    } else {
      for (let k = 0; k < weights.length; k += 1) {
        sum += (weights[k] as number) * (input[Math.min(last, Math.max(0, first + k))] as number);
      }
    }
    output[i] = sum;
  }
  return output;
}

/** One sample from -1..1 to 16-bit PCM: clipped, rounded; NaN gives 0. */
export function toInt16(sample: number): number {
  if (Number.isNaN(sample)) return 0;
  const clipped = Math.max(-1, Math.min(1, sample));
  // `| 0` turns -0 into 0.
  return (clipped < 0 ? Math.round(clipped * 32768) : Math.round(clipped * 32767)) | 0;
}

function writeAscii(view: DataView, at: number, text: string): void {
  for (let i = 0; i < text.length; i += 1) view.setUint8(at + i, text.charCodeAt(i));
}

/**
 * A WAV file of a mono signal: the 44-byte RIFF header (PCM, 1 channel, 16 bits), then the samples
 * as 16-bit little-endian integers. This is the format /api/talk accepts (lib/talk/wav.ts).
 */
export function encodeWav(samples: Float32Array, sampleRate: number = TALK_AUDIO_SAMPLE_RATE): Uint8Array<ArrayBuffer> {
  const dataBytes = samples.length * 2;
  const bytes = new Uint8Array(44 + dataBytes);
  const view = new DataView(bytes.buffer);
  writeAscii(view, 0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeAscii(view, 8, "WAVE");
  writeAscii(view, 12, "fmt ");
  view.setUint32(16, 16, true); // size of the fmt chunk
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // bytes per second
  view.setUint16(32, 2, true); // bytes per frame
  view.setUint16(34, 16, true); // bits per sample
  writeAscii(view, 36, "data");
  view.setUint32(40, dataBytes, true);
  for (let i = 0; i < samples.length; i += 1) view.setInt16(44 + 2 * i, toInt16(samples[i] as number), true);
  return bytes;
}

/** Quietest level the meter shows, in dBFS. */
export const METER_FLOOR_DB = -60;

/** Level of a chunk for the meter on screen: its RMS in dBFS, from METER_FLOOR_DB (0) to 0 dBFS (1). */
export function meterLevel(chunk: Float32Array): number {
  if (chunk.length === 0) return 0;
  let energy = 0;
  for (let i = 0; i < chunk.length; i += 1) energy += (chunk[i] as number) ** 2;
  const rms = Math.sqrt(energy / chunk.length);
  if (rms <= 0) return 0;
  const db = 20 * Math.log10(rms);
  return Math.max(0, Math.min(1, (db - METER_FLOOR_DB) / -METER_FLOOR_DB));
}

/** Join chunks into one signal of `frames` samples. */
export function joinChunks(chunks: readonly Float32Array[], frames: number): Float32Array<ArrayBuffer> {
  const signal = new Float32Array(frames);
  let at = 0;
  for (const chunk of chunks) {
    const part = chunk.subarray(0, Math.max(0, frames - at));
    signal.set(part, at);
    at += part.length;
  }
  return signal;
}

// ---------------------------------------------------------------------------------------------
// Recorder
// ---------------------------------------------------------------------------------------------

/**
 * denied       the listener or the browser refused the microphone (NotAllowedError, SecurityError)
 * unavailable  no microphone, or this browser cannot record (no getUserMedia, no AudioWorklet)
 * failed       anything else
 * cancelled    cancel() was called before the microphone opened
 */
export type RecorderErrorCode = "denied" | "unavailable" | "failed" | "cancelled";

export class RecorderError extends Error {
  constructor(
    readonly code: RecorderErrorCode,
    message: string,
  ) {
    super(message);
    this.name = "RecorderError";
  }
}

export interface Recording {
  /** WAV file: PCM 16-bit, 16 kHz, mono. */
  wav: Uint8Array<ArrayBuffer>;
  /** Length of the speech in seconds. */
  seconds: number;
}

/** What the session flow (lib/player/session.ts) needs. MicRecorder implements it; tests fake it. */
export interface RecorderPort {
  /** False when this browser cannot record at all: the talk screen then offers text and taps only. */
  readonly supported: boolean;
  /**
   * Open the microphone and start recording. Call it synchronously inside the tap (Safari resumes
   * audio only there). `onLevel` gets the input level (0 to 1) about 20 times a second. Rejects
   * with a RecorderError, and then the microphone is already released.
   */
  start(onLevel?: (level: number) => void): Promise<void>;
  /** Stop, release the microphone and return the WAV. Rejects with a RecorderError when not recording. */
  stop(): Promise<Recording>;
  /** Stop and release the microphone without a result. Safe to call at any time. */
  cancel(): void;
}

/** The parts of `navigator` the recorder uses. `audioSession` exists on Safari 16.4 and later. */
export interface RecorderNavigator {
  mediaDevices?: Pick<MediaDevices, "getUserMedia">;
  audioSession?: { type: string };
}

export interface RecorderOptions {
  navigator?: RecorderNavigator;
  /** Defaults to `new AudioContext()`. Tests pass a fake. */
  createContext?: () => AudioContext;
  /** Defaults to `new AudioWorkletNode(ctx, WORKLET_NAME, ...)`, mono in, mono out. */
  createWorklet?: (ctx: AudioContext) => AudioWorkletNode;
  workletUrl?: string;
  maxSeconds?: number;
  /** Wait used by stop() when the worklet does not answer. Tests may make it instant. */
  sleep?: (ms: number) => Promise<void>;
}

interface Capture {
  ctx: AudioContext;
  stream: MediaStream | null;
  source: MediaStreamAudioSourceNode | null;
  node: AudioWorkletNode | null;
  chunks: Float32Array[];
  frames: number;
  /** Resolves when the worklet has posted its last samples. */
  done: Promise<void>;
  markDone: () => void;
  /** Resolves when start() has finished, whatever the result. */
  opened: Promise<void>;
  cancelled: boolean;
  released: boolean;
  /** Audio session type to put back at the end (Safari), or null. */
  sessionType: string | null;
}

/** A DOMException name from getUserMedia, as a RecorderError. */
export function recorderErrorOf(error: unknown): RecorderError {
  if (error instanceof RecorderError) return error;
  const name = (error as { name?: unknown } | null)?.name;
  const message = String((error as { message?: unknown } | null)?.message ?? error).slice(0, 200);
  if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") {
    return new RecorderError("denied", message);
  }
  if (name === "NotFoundError" || name === "NotReadableError" || name === "OverconstrainedError" || name === "DevicesNotFoundError") {
    return new RecorderError("unavailable", message);
  }
  return new RecorderError("failed", message);
}

const defaultWorklet = (ctx: AudioContext): AudioWorkletNode =>
  new AudioWorkletNode(ctx, WORKLET_NAME, {
    numberOfInputs: 1,
    numberOfOutputs: 1,
    outputChannelCount: [1],
    // The node downmixes the microphone to one channel, whatever the browser gives.
    channelCount: 1,
    channelCountMode: "explicit",
    channelInterpretation: "speakers",
  });

export class MicRecorder implements RecorderPort {
  private capture: Capture | null = null;
  private readonly nav: RecorderNavigator | undefined;
  private readonly createContext: () => AudioContext;
  private readonly createWorklet: (ctx: AudioContext) => AudioWorkletNode;
  private readonly workletUrl: string;
  private readonly maxSeconds: number;
  private readonly sleep: (ms: number) => Promise<void>;
  private readonly hasWorklet: boolean;

  constructor(options: RecorderOptions = {}) {
    this.nav = options.navigator ?? (typeof navigator === "undefined" ? undefined : (navigator as unknown as RecorderNavigator));
    this.createContext = options.createContext ?? (() => new AudioContext());
    this.createWorklet = options.createWorklet ?? defaultWorklet;
    this.hasWorklet = options.createWorklet !== undefined || typeof AudioWorkletNode === "function";
    this.workletUrl = options.workletUrl ?? WORKLET_URL;
    this.maxSeconds = options.maxSeconds ?? RECORDER_MAX_SECONDS;
    this.sleep = options.sleep ?? ((ms) => new Promise((resolve) => setTimeout(resolve, ms)));
  }

  get supported(): boolean {
    return typeof this.nav?.mediaDevices?.getUserMedia === "function" && this.hasWorklet;
  }

  get recording(): boolean {
    return this.capture !== null;
  }

  start(onLevel?: (level: number) => void): Promise<void> {
    if (this.capture !== null) return Promise.reject(new RecorderError("failed", "a recording is already open"));
    if (!this.supported) return Promise.reject(new RecorderError("unavailable", "this browser cannot record audio"));
    let ctx: AudioContext;
    try {
      ctx = this.createContext();
    } catch (error) {
      return Promise.reject(new RecorderError("unavailable", `no AudioContext: ${(error as Error)?.message ?? error}`));
    }
    let markDone = (): void => undefined;
    const done = new Promise<void>((resolve) => {
      markDone = resolve;
    });
    const capture: Capture = {
      ctx,
      stream: null,
      source: null,
      node: null,
      chunks: [],
      frames: 0,
      done,
      markDone,
      opened: Promise.resolve(),
      cancelled: false,
      released: false,
      sessionType: null,
    };
    this.capture = capture;
    // Synchronously, inside the tap: Safari starts audio only from a user gesture.
    try {
      void ctx.resume().catch(() => undefined);
    } catch {
      // A context that cannot resume records nothing; the server then answers not_understood.
    }
    capture.sessionType = this.useRecordingSession();
    const opening = this.open(capture, onLevel);
    capture.opened = opening.catch(() => undefined);
    return opening;
  }

  async stop(): Promise<Recording> {
    const capture = this.capture;
    if (capture === null) throw new RecorderError("failed", "not recording");
    await capture.opened;
    if (capture.released || capture.node === null) throw new RecorderError("failed", "the microphone did not open");
    capture.node.port.postMessage("stop");
    await Promise.race([capture.done, this.sleep(STOP_TIMEOUT_MS)]);
    const rate = capture.ctx.sampleRate;
    this.release(capture);
    const speech = downsample(joinChunks(capture.chunks, capture.frames), rate);
    return { wav: encodeWav(speech), seconds: speech.length / TALK_AUDIO_SAMPLE_RATE };
  }

  cancel(): void {
    const capture = this.capture;
    if (capture === null) return;
    capture.cancelled = true;
    this.release(capture);
  }

  private async open(capture: Capture, onLevel: ((level: number) => void) | undefined): Promise<void> {
    const { ctx } = capture;
    try {
      const worklet = (ctx as { audioWorklet?: AudioWorklet }).audioWorklet;
      if (worklet === undefined) throw new RecorderError("unavailable", "this browser has no AudioWorklet");
      const devices = this.nav?.mediaDevices as Pick<MediaDevices, "getUserMedia">;
      // Both at once; a microphone opened while the module failed is still released below.
      const [media, module] = await Promise.allSettled([devices.getUserMedia(MIC_CONSTRAINTS), worklet.addModule(this.workletUrl)]);
      if (media.status === "fulfilled") capture.stream = media.value;
      if (media.status === "rejected") throw recorderErrorOf(media.reason);
      if (module.status === "rejected") {
        throw new RecorderError("unavailable", `recorder worklet: ${String((module.reason as Error)?.message ?? module.reason)}`);
      }
      if (capture.cancelled) throw new RecorderError("cancelled", "the recording was cancelled");
      const stream = capture.stream as MediaStream;
      const source = ctx.createMediaStreamSource(stream);
      const node = this.createWorklet(ctx);
      capture.source = source;
      capture.node = node;
      const limit = Math.round(this.maxSeconds * ctx.sampleRate);
      node.port.onmessage = (event: MessageEvent) => {
        if (event.data === "done") {
          capture.markDone();
          return;
        }
        if (!(event.data instanceof Float32Array) || capture.frames >= limit) return;
        const chunk = event.data.length > limit - capture.frames ? event.data.subarray(0, limit - capture.frames) : event.data;
        capture.chunks.push(chunk);
        capture.frames += chunk.length;
        onLevel?.(meterLevel(chunk));
      };
      source.connect(node);
      // Silent (the worklet writes nothing), but it keeps every browser calling process().
      node.connect(ctx.destination);
    } catch (error) {
      this.release(capture);
      throw recorderErrorOf(error);
    }
  }

  /** Release the microphone, the nodes and the context. Safe to call twice. */
  private release(capture: Capture): void {
    if (this.capture === capture) this.capture = null;
    // A stream that arrives after cancel() is stopped here too, so this runs every time.
    for (const track of capture.stream?.getTracks() ?? []) track.stop();
    if (capture.released) return;
    capture.released = true;
    capture.markDone();
    if (capture.node !== null) capture.node.port.onmessage = null;
    capture.source?.disconnect();
    capture.node?.disconnect();
    void capture.ctx.close().catch(() => undefined);
    this.restoreSession(capture.sessionType);
  }

  /** Safari: the microphone needs the "play-and-record" audio session. Returns the type to restore. */
  private useRecordingSession(): string | null {
    const session = this.nav?.audioSession;
    if (session === undefined) return null;
    const previous = session.type;
    try {
      session.type = "play-and-record";
    } catch {
      return null;
    }
    return previous;
  }

  private restoreSession(previous: string | null): void {
    const session = this.nav?.audioSession;
    if (session === undefined || previous === null) return;
    try {
      session.type = previous;
    } catch {
      // Not settable: keep what the browser chose.
    }
  }
}
