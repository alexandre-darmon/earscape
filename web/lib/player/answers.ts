/**
 * Survey answers on their way to POST /api/survey (PRD 14.5).
 *
 *   const outbox = new AnswerOutbox({ send: (answers) => api.postSurvey(answers), clock, onProblem });
 *   void outbox.add({ variant: null, question: "q3", answer: "version_2" });
 *
 * Each answer is sent as soon as it is given. When the network loses it (PlayerApi already tried
 * twice), it waits here and goes again with the next answer, or SURVEY_RETRY_MS later, so a tunnel
 * on public transport during Q3 does not lose the answer that decides H1. The server replaces an
 * answer sent twice to the same question, so sending again is safe. An answer the server refuses
 * (4xx) is dropped: it would be refused again, and it must not hold back the next ones.
 */

import type { SurveyAnswerInput, SurveyQuestion } from "@/lib/server/contract";
import type { SendResult } from "./api";
import type { Clock } from "./clock";

/** Wait before sending again answers that the network lost. */
export const SURVEY_RETRY_MS = 30_000;

export type AnswerProblem = "survey_failed" | "survey_rejected";

export interface AnswerOutboxOptions {
  send(answers: SurveyAnswerInput[]): Promise<SendResult>;
  clock: Clock;
  /** Called when answers could not be sent (once per answer) or were refused, for an error event. */
  onProblem(code: AnswerProblem, questions: SurveyQuestion[]): void;
}

const keyOf = (answer: SurveyAnswerInput): string => `${answer.variant ?? "final"}:${answer.question}`;

export class AnswerOutbox {
  private readonly waiting = new Map<string, SurveyAnswerInput>();
  /** Answers whose failure was already reported: one error event per answer, not one per try. */
  private readonly reported = new Set<string>();
  private sending: Promise<void> | null = null;
  private again = false;
  private timer: unknown = null;
  private closed = false;

  constructor(private readonly options: AnswerOutboxOptions) {}

  /** Answers not stored yet. */
  get pending(): number {
    return this.waiting.size;
  }

  /** Queue an answer (it replaces a waiting answer to the same question), then send all that wait. */
  add(answer: SurveyAnswerInput): Promise<void> {
    this.waiting.set(keyOf(answer), answer);
    return this.flush();
  }

  /** Send every waiting answer in one call. Resolves when done; never rejects. */
  flush(): Promise<void> {
    if (this.sending !== null) {
      this.again = true;
      return this.sending;
    }
    if (this.waiting.size === 0) return Promise.resolve();
    this.cancelTimer();
    this.sending = this.sendWaiting().finally(() => {
      this.sending = null;
      if (this.again) {
        this.again = false;
        void this.flush();
      }
    });
    return this.sending;
  }

  /** Stop the retry timer and start no other (the page closes). */
  dispose(): void {
    this.closed = true;
    this.cancelTimer();
  }

  private async sendWaiting(): Promise<void> {
    const batch = [...this.waiting.entries()];
    let result: SendResult;
    try {
      result = await this.options.send(batch.map(([, answer]) => answer));
    } catch {
      result = "failed";
    }
    if (result === "failed") {
      const fresh = batch.filter(([key]) => !this.reported.has(key));
      for (const [key] of fresh) this.reported.add(key);
      if (fresh.length > 0) this.options.onProblem("survey_failed", fresh.map(([, answer]) => answer.question));
      this.schedule();
      return;
    }
    // Stored or refused: forget these, unless a newer answer to the same question came meanwhile.
    for (const [key, answer] of batch) {
      if (this.waiting.get(key) === answer) this.waiting.delete(key);
      this.reported.delete(key);
    }
    if (result === "rejected") this.options.onProblem("survey_rejected", batch.map(([, answer]) => answer.question));
  }

  private schedule(): void {
    if (this.timer !== null || this.closed) return;
    this.timer = this.options.clock.setTimeout(() => {
      this.timer = null;
      void this.flush();
    }, SURVEY_RETRY_MS);
  }

  private cancelTimer(): void {
    if (this.timer !== null) this.options.clock.clearTimeout(this.timer);
    this.timer = null;
  }
}
