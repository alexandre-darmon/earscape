/**
 * Headphone check logic (PRD 8.1 step 2, 14.4 « Test du casque »).
 *
 * Two sounds, one in each ear, in random order. The listener answers « À gauche » or « À droite »
 * after each one. Both right on the first try: `pass`. Otherwise one retry with a new random order:
 * both right gives `retry_pass`, anything else `fail`. A failed check does not stop the session:
 * the listener reads the help text and may continue (decision of 2026-12-15).
 *
 * The sound itself is made by the audio engine (lib/audio/engine.ts, playTestSound), not here.
 */

import type { HeadphoneResult } from "@/lib/server/contract";

export type Side = "left" | "right";

/**
 * What went wrong, for the help text. With one sound per ear, a wrong try is either both answers
 * inverted (earphones swapped) or the same side twice (one earphone, or mono audio).
 */
export type HeadphoneMistake = "swapped" | "same_side";

export type HeadphoneStatus = "answering" | "retry" | "done";

/** Help text shown after a wrong try (UI copy, French, PRD 14.4 and 17.6). */
export const HEADPHONE_HELP: Record<HeadphoneMistake, string> = {
  swapped: "Les deux sons semblent inversés. Vérifie que l'écouteur marqué L est dans ton oreille gauche.",
  same_side:
    "Tu sembles entendre un seul côté. Vérifie que les deux écouteurs sont bien en place et que l'audio mono est désactivé dans les réglages d'accessibilité du téléphone.",
};

export class HeadphoneCheck {
  attempt: 1 | 2 = 1;
  order: [Side, Side];
  answers: Side[] = [];
  status: HeadphoneStatus = "answering";
  result: HeadphoneResult | null = null;
  mistake: HeadphoneMistake | null = null;

  constructor(private readonly random: () => number = Math.random) {
    this.order = this.shuffle();
  }

  /** Side of the sound to play and answer now, or null when no answer is expected. */
  get current(): Side | null {
    return this.status === "answering" ? (this.order[this.answers.length] ?? null) : null;
  }

  /** 1 or 2: which sound of the try is being answered. */
  get soundNumber(): 1 | 2 {
    return this.answers.length === 0 ? 1 : 2;
  }

  /** Record the listener's answer for the current sound. Returns false when no answer is expected. */
  answer(side: Side): boolean {
    if (this.status !== "answering") return false;
    this.answers.push(side);
    if (this.answers.length < this.order.length) return true;

    const right = this.answers.every((answer, index) => answer === this.order[index]);
    if (right) {
      this.status = "done";
      this.result = this.attempt === 1 ? "pass" : "retry_pass";
      this.mistake = null;
      return true;
    }
    this.mistake = this.answers[0] === this.answers[1] ? "same_side" : "swapped";
    if (this.attempt === 1) {
      this.status = "retry";
    } else {
      this.status = "done";
      this.result = "fail";
    }
    return true;
  }

  /** Start the one retry, with a new random order. Returns false when no retry is allowed. */
  retry(): boolean {
    if (this.status !== "retry") return false;
    this.attempt = 2;
    this.answers = [];
    this.order = this.shuffle();
    this.status = "answering";
    return true;
  }

  private shuffle(): [Side, Side] {
    return this.random() < 0.5 ? ["left", "right"] : ["right", "left"];
  }
}
