/**
 * Event queue of the player (PRD 14.8). log() never blocks and never throws: events wait in memory
 * and go to POST /api/events in batches.
 *
 *   const events = new EventQueue({ send: (batch) => api.postEvents(batch) });
 *   events.log({ type: "segment_start", variant: "rich", node: "intro" });
 *   events.enable();                  // once the session id is known: nothing is sent before
 *   const detach = events.attachPageLifecycle(window, document);
 *
 * A batch holds 1 to 100 events and at most 60 KB of JSON (the server accepts 64 KB). Batches go
 * out 5 seconds after the first waiting event, at once when 50 are waiting, when flush() is called
 * (end of a version, end of the session), and when the page is hidden or closed (`pagehide`,
 * `visibilitychange` to hidden), with fetch keepalive. A batch that fails twice (PlayerApi retries
 * once) goes back to the front of the queue for the next flush; a batch refused with a 4xx is
 * dropped, because sending it again would be refused again.
 */

import { MAX_EVENTS_PER_BATCH, type EventInput } from "@/lib/server/contract";
import { systemClock, type Clock } from "./clock";
import type { SendResult } from "./api";

export const FLUSH_DELAY_MS = 5000;
export const FLUSH_SIZE = 50;
/** After a failed batch, wait longer before the next try. */
export const RETRY_LATER_MS = 30_000;
export const MAX_BATCH_BYTES = 60_000;
/** Bound on memory while offline. A Test 1 session logs about 100 events. */
export const MAX_QUEUED = 2000;

export type EventLog = Omit<EventInput, "t_client" | "data" | "variant" | "node"> & Partial<Pick<EventInput, "data" | "variant" | "node">>;

/** What the session flow needs from the queue. */
export interface EventSink {
  log(event: EventLog): void;
  enable(): void;
  flush(): Promise<void>;
}

export interface EventQueueOptions {
  send(batch: EventInput[]): Promise<SendResult>;
  clock?: Clock;
}

const encoder = new TextEncoder();
const jsonBytes = (value: unknown): number => encoder.encode(JSON.stringify(value)).length;

/** Take the next batch off the front of `queue`: 1 to 100 events, at most `maxBytes` of JSON. */
export function takeBatch(queue: EventInput[], maxBytes = MAX_BATCH_BYTES): EventInput[] {
  let bytes = jsonBytes({ events: [] });
  let count = 0;
  while (count < queue.length && count < MAX_EVENTS_PER_BATCH) {
    const size = jsonBytes(queue[count]) + (count > 0 ? 1 : 0);
    if (count > 0 && bytes + size > maxBytes) break;
    bytes += size;
    count += 1;
  }
  return queue.splice(0, count);
}

export class EventQueue implements EventSink {
  private queue: EventInput[] = [];
  private enabled = false;
  private timer: unknown = null;
  private sending: Promise<void> | null = null;
  private again = false;
  private readonly clock: Clock;
  private readonly send: (batch: EventInput[]) => Promise<SendResult>;

  constructor(options: EventQueueOptions) {
    this.send = options.send;
    this.clock = options.clock ?? systemClock;
  }

  /** Events waiting to be sent. */
  get pending(): number {
    return this.queue.length;
  }

  log(event: EventLog): void {
    this.queue.push({
      t_client: this.clock.now(),
      type: event.type,
      variant: event.variant ?? null,
      node: event.node ?? null,
      data: event.data ?? {},
    });
    if (this.queue.length > MAX_QUEUED) this.queue.splice(0, this.queue.length - MAX_QUEUED);
    if (!this.enabled) return;
    if (this.queue.length >= FLUSH_SIZE) void this.flush();
    else this.schedule(FLUSH_DELAY_MS);
  }

  /** Start sending: call once the session exists. Events logged before are sent now. */
  enable(): void {
    this.enabled = true;
    if (this.queue.length > 0) void this.flush();
  }

  /** Send everything waiting, one batch after the other. Resolves when done; never rejects. */
  flush(): Promise<void> {
    if (!this.enabled) return Promise.resolve();
    if (this.sending !== null) {
      this.again = true;
      return this.sending;
    }
    this.cancelTimer();
    this.sending = this.drain().finally(() => {
      this.sending = null;
      if (this.again) {
        this.again = false;
        void this.flush();
      }
    });
    return this.sending;
  }

  /**
   * The page is being hidden or closed: send every waiting batch at once, without waiting for a
   * batch already in flight. keepalive lets the requests finish after the page is gone.
   */
  flushNow(): void {
    if (!this.enabled) return;
    this.cancelTimer();
    while (this.queue.length > 0) {
      const batch = takeBatch(this.queue);
      void this.sendBatch(batch);
    }
  }

  /** Flush on pagehide and when the page becomes hidden. Returns a function that detaches. */
  attachPageLifecycle(
    win: Pick<Window, "addEventListener" | "removeEventListener">,
    doc: Pick<Document, "addEventListener" | "removeEventListener" | "visibilityState">,
  ): () => void {
    const onPageHide = (): void => this.flushNow();
    const onVisibility = (): void => {
      if (doc.visibilityState === "hidden") this.flushNow();
    };
    win.addEventListener("pagehide", onPageHide);
    doc.addEventListener("visibilitychange", onVisibility);
    return () => {
      win.removeEventListener("pagehide", onPageHide);
      doc.removeEventListener("visibilitychange", onVisibility);
    };
  }

  private async drain(): Promise<void> {
    while (this.queue.length > 0) {
      const batch = takeBatch(this.queue);
      if (!(await this.sendBatch(batch))) return;
    }
  }

  /** Send one batch. Returns false when it failed and went back to the queue. */
  private async sendBatch(batch: EventInput[]): Promise<boolean> {
    let result: SendResult;
    try {
      result = await this.send(batch);
    } catch {
      result = "failed";
    }
    if (result === "failed") {
      this.queue.unshift(...batch);
      this.schedule(RETRY_LATER_MS);
      return false;
    }
    if (result === "rejected") {
      console.warn(`events: a batch of ${batch.length} events was refused by the server and dropped`);
    }
    return true;
  }

  private schedule(delayMs: number): void {
    if (this.timer !== null) return;
    this.timer = this.clock.setTimeout(() => {
      this.timer = null;
      void this.flush();
    }, delayMs);
  }

  private cancelTimer(): void {
    if (this.timer !== null) this.clock.clearTimeout(this.timer);
    this.timer = null;
  }
}
