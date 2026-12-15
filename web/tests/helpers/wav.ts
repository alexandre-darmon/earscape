/** WAV files for the /api/talk tests: PCM 16-bit, mono, 16 kHz unless told otherwise. */

export function encodeWav(samples: Int16Array, options: { sampleRate?: number; channels?: number; bits?: number } = {}): Uint8Array {
  const { sampleRate = 16_000, channels = 1, bits = 16 } = options;
  const bytes = new Uint8Array(44 + samples.length * 2);
  const view = new DataView(bytes.buffer);
  const write = (at: number, value: string) => [...value].forEach((char, i) => view.setUint8(at + i, char.charCodeAt(0)));
  write(0, "RIFF");
  view.setUint32(4, 36 + samples.length * 2, true);
  write(8, "WAVE");
  write(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, channels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * channels * (bits / 8), true);
  view.setUint16(32, channels * (bits / 8), true);
  view.setUint16(34, bits, true);
  write(36, "data");
  view.setUint32(40, samples.length * 2, true);
  samples.forEach((sample, i) => view.setInt16(44 + i * 2, sample, true));
  return bytes;
}

/** `seconds` of a quiet 220 Hz tone. */
export function toneWav(seconds: number, options: { sampleRate?: number; channels?: number; bits?: number } = {}): Uint8Array {
  const rate = options.sampleRate ?? 16_000;
  const samples = new Int16Array(Math.round(seconds * rate));
  for (let i = 0; i < samples.length; i += 1) samples[i] = Math.round(3000 * Math.sin((2 * Math.PI * 220 * i) / rate));
  return encodeWav(samples, options);
}
