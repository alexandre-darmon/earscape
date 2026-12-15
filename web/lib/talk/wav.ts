/**
 * Check the WAV file of a voice input (PRD 14.6): PCM 16-bit, 16 kHz, mono, at most 25 seconds.
 *
 * The recorder writes a plain 44-byte header, but other chunks (LIST, fact...) are skipped, so a
 * file from another tool works too. Nothing here decodes or keeps the audio.
 */

import { TALK_AUDIO_SAMPLE_RATE, TALK_MAX_AUDIO_SECONDS } from "../server/contract";

export interface WavInfo {
  sampleRate: number;
  channels: number;
  bitsPerSample: number;
  /** Bytes of PCM data. */
  dataBytes: number;
  seconds: number;
}

const text = (bytes: Uint8Array, at: number): string => String.fromCharCode(...bytes.subarray(at, at + 4));

/** Read the header. Returns the format, or the first problem as a sentence. */
export function readWav(bytes: Uint8Array): WavInfo | string {
  if (bytes.length < 44 || text(bytes, 0) !== "RIFF" || text(bytes, 8) !== "WAVE") return "audio must be a WAV file";
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let format: { code: number; channels: number; sampleRate: number; bits: number } | null = null;
  let at = 12;
  while (at + 8 <= bytes.length) {
    const id = text(bytes, at);
    const size = view.getUint32(at + 4, true);
    const body = at + 8;
    if (id === "fmt ") {
      if (size < 16 || body + 16 > bytes.length) return "audio has a broken fmt chunk";
      format = {
        code: view.getUint16(body, true),
        channels: view.getUint16(body + 2, true),
        sampleRate: view.getUint32(body + 4, true),
        bits: view.getUint16(body + 14, true),
      };
    } else if (id === "data") {
      if (format === null) return "audio has no fmt chunk before its data";
      if (format.code !== 1 || format.bits !== 16) return "audio must be PCM 16-bit";
      if (format.channels !== 1) return "audio must be mono";
      if (format.sampleRate !== TALK_AUDIO_SAMPLE_RATE) return `audio must be sampled at ${TALK_AUDIO_SAMPLE_RATE} Hz`;
      // A streaming writer may leave the size at its maximum: count the bytes that are there.
      const dataBytes = Math.min(size, bytes.length - body);
      const seconds = dataBytes / (TALK_AUDIO_SAMPLE_RATE * 2);
      if (seconds > TALK_MAX_AUDIO_SECONDS) return `audio is longer than ${TALK_MAX_AUDIO_SECONDS} seconds`;
      return { sampleRate: format.sampleRate, channels: format.channels, bitsPerSample: format.bits, dataBytes, seconds };
    }
    at = body + size + (size % 2);
  }
  return "audio has no data chunk";
}
