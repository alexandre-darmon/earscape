/**
 * Time for the player, injected so tests can run a whole session with fake timers.
 *
 * `now()` is milliseconds since 1970 (as Date.now(), the `t_client` of events). Timers are the
 * reprompt and idle waits, the event flush delay and the short wait before a retry.
 */

export interface Clock {
  now(): number;
  setTimeout(callback: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
}

/** The real clock. Globals are read at call time, so Vitest's fake timers also drive it. */
export const systemClock: Clock = {
  now: () => Date.now(),
  setTimeout: (callback, ms) => setTimeout(callback, ms),
  clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

export function sleep(clock: Clock, ms: number): Promise<void> {
  return new Promise((resolve) => {
    clock.setTimeout(resolve, ms);
  });
}

/**
 * A one-shot timer that can be paused: the listener's pause stops the reprompt and idle waits,
 * and resuming continues with the time that was left (PRD 11.8, 11.9: "without a tap").
 */
export class PausableTimer {
  private handle: unknown = null;
  private remaining: number;
  private startedAt = 0;
  private done = false;

  constructor(
    private readonly clock: Clock,
    delayMs: number,
    private readonly callback: () => void,
  ) {
    this.remaining = Math.max(0, delayMs);
  }

  /** Start or continue counting. Does nothing once fired or cancelled. */
  resume(): void {
    if (this.done || this.handle !== null) return;
    this.startedAt = this.clock.now();
    this.handle = this.clock.setTimeout(() => {
      this.handle = null;
      this.done = true;
      this.callback();
    }, this.remaining);
  }

  /** Stop counting and keep the time that is left. */
  pause(): void {
    if (this.handle === null) return;
    this.clock.clearTimeout(this.handle);
    this.handle = null;
    this.remaining = Math.max(0, this.remaining - (this.clock.now() - this.startedAt));
  }

  cancel(): void {
    if (this.handle !== null) this.clock.clearTimeout(this.handle);
    this.handle = null;
    this.done = true;
  }
}
