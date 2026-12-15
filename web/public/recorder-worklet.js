/**
 * AudioWorklet of the talk recorder (web/lib/audio/recorder.ts, PRD 14.6).
 *
 * The node downmixes the microphone to one channel (channelCount 1, explicit), so the first
 * channel of the first input is the whole signal. Samples are copied into chunks of CHUNK frames
 * and posted to the page as Float32Array. On the message "stop", the processor posts what is left,
 * then the message "done", and stops processing. It writes nothing to its output: the node is
 * connected to the destination only so that every browser keeps calling process().
 */

const CHUNK = 2048;

class EarscapeRecorder extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buffer = new Float32Array(CHUNK);
    this.filled = 0;
    this.stopped = false;
    this.port.onmessage = (event) => {
      if (event.data !== "stop" || this.stopped) return;
      this.flush();
      this.stopped = true;
      this.port.postMessage("done");
    };
  }

  flush() {
    if (this.filled === 0) return;
    const chunk = this.buffer.slice(0, this.filled);
    this.port.postMessage(chunk, [chunk.buffer]);
    this.filled = 0;
  }

  process(inputs) {
    if (this.stopped) return false;
    const channel = inputs[0] && inputs[0][0];
    if (channel !== undefined) {
      let read = 0;
      while (read < channel.length) {
        const count = Math.min(channel.length - read, CHUNK - this.filled);
        this.buffer.set(channel.subarray(read, read + count), this.filled);
        this.filled += count;
        read += count;
        if (this.filled === CHUNK) this.flush();
      }
    }
    return true;
  }
}

registerProcessor("earscape-recorder", EarscapeRecorder);
