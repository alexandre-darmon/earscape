/**
 * Double taps on a phone. The second tap of a double tap lands on the screen that the first tap
 * opened, often on a control in the same place: Q1 and Q2 have their 1 to 5 buttons in the same
 * spot, « Continuer » of Q6 sits where « Non merci » of the email is, and the first option of a
 * choice sits where the large pause button of the next scene appears. Without a guard, one double
 * tap answers two questions, skips the email or pauses the story.
 *
 * A tap is the second tap of a double tap when it comes less than DOUBLE_TAP_MS after the previous
 * tap, less than DOUBLE_TAP_PX away from it, and the screen changed in between. Player.tsx ignores
 * it. Two quick taps on the same screen (the captions switch) both count, and keyboard activation
 * never goes through this check.
 */

export const DOUBLE_TAP_MS = 400;
export const DOUBLE_TAP_PX = 40;

export interface Tap {
  /** Milliseconds, from the event's timeStamp. */
  time: number;
  x: number;
  y: number;
  /** The screen on display when the tap happened (Player.tsx: screen key and pause state). */
  screen: string;
}

export function isSecondTapOfDoubleTap(previous: Tap | null, tap: Tap): boolean {
  if (previous === null || tap.screen === previous.screen) return false;
  if (tap.time - previous.time >= DOUBLE_TAP_MS) return false;
  return Math.hypot(tap.x - previous.x, tap.y - previous.y) <= DOUBLE_TAP_PX;
}
