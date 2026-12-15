/**
 * Survey of the A/B test (PRD 14.5): the questions, their French text, their order and the check
 * of each answer before it goes to POST /api/survey (lib/server/contract.ts parses the same shapes).
 *
 *   after each version   Q1, Q2                      (variant of the version)
 *   at the end           Q3, Q4, Q5, Q6, then Q8      (variant null)
 *     Q4 is skipped when Q3 is « Pas de préférence »; Q8 is asked only in phase 2 (Test 2).
 *   Merci screen         Q7, the optional email, goes to POST /api/signup only.
 */

import {
  DEVICES,
  MAX_FREE_TEXT_CHARS,
  PLACES,
  PREFERENCES,
  type Preference,
  type SurveyQuestion,
} from "@/lib/server/contract";

export interface ScaleQuestion {
  id: "q1" | "q2" | "q4" | "q8";
  kind: "scale";
  text: string;
  min: 1;
  max: 5;
}

export interface ChoiceQuestion {
  id: "q3";
  kind: "choice";
  text: string;
  options: { value: Preference; label: string }[];
}

export interface TextQuestion {
  id: "q5";
  kind: "text";
  text: string;
  /** A blank answer is allowed and not sent. */
  optional: true;
  maxLength: number;
}

/** Q6 has two parts on one screen: where and with what. At least one must be answered. */
export interface ListeningQuestion {
  id: "q6";
  kind: "listening";
  text: string;
  deviceText: string;
  places: { value: (typeof PLACES)[number]; label: string }[];
  devices: { value: (typeof DEVICES)[number]; label: string }[];
}

export type Question = ScaleQuestion | ChoiceQuestion | TextQuestion | ListeningQuestion;

/** The value the screen gives for each kind of question. */
export type AnswerValue = number | string | { place?: string | null; device?: string | null };

export type Phase = 1 | 2;

/** Q7, shown on the Merci screen above the optional email field. */
export const EMAIL_QUESTION = "Si l'épisode 1 sort, tu veux être prévenu·e ?";

/** The questions of PRD 14.5. `character` names the talk character in Q8 (« Bastien » in episode 0). */
export function question(id: SurveyQuestion, character = "Bastien"): Question {
  switch (id) {
    case "q1":
      return { id, kind: "scale", text: "Tu as aimé cette version ?", min: 1, max: 5 };
    case "q2":
      return { id, kind: "scale", text: "Pendant l'écoute, tu avais envie de connaître la suite ?", min: 1, max: 5 };
    case "q3":
      return {
        id,
        kind: "choice",
        text: "Laquelle préfères-tu ?",
        options: [
          { value: "version_1", label: "Version 1" },
          { value: "version_2", label: "Version 2" },
          { value: "none", label: "Pas de préférence" },
        ],
      };
    case "q4":
      return { id, kind: "scale", text: "À quel point ?", min: 1, max: 5 };
    case "q5":
      return { id, kind: "text", text: "Qu'est-ce qui a fait la différence ?", optional: true, maxLength: MAX_FREE_TEXT_CHARS };
    case "q6":
      return {
        id,
        kind: "listening",
        text: "Tu as écouté où ?",
        deviceText: "Avec quoi ?",
        places: [
          { value: "chez_moi", label: "Chez moi" },
          { value: "transports", label: "Dans les transports" },
          { value: "dehors", label: "Dehors" },
          { value: "autre", label: "Autre" },
        ],
        devices: [
          { value: "casque", label: "Casque" },
          { value: "ecouteurs", label: "Écouteurs" },
          { value: "haut_parleur", label: "Haut-parleur" },
        ],
      };
    case "q8":
      return { id, kind: "scale", text: `La réaction de ${character} t'a paru juste ?`, min: 1, max: 5 };
  }
}

/** Questions asked after each version. */
export const VERSION_QUESTIONS: readonly SurveyQuestion[] = ["q1", "q2"];

/** Questions asked at the end, given the answer to Q3 so far. */
export function finalQuestions(phase: Phase, q3: Preference | undefined): SurveyQuestion[] {
  const ids: SurveyQuestion[] = ["q3"];
  if (q3 !== "none") ids.push("q4");
  ids.push("q5", "q6");
  if (phase === 2) ids.push("q8");
  return ids;
}

export class SurveyAnswerError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "SurveyAnswerError";
  }
}

/**
 * Check a value from the screen and return the answer to send, or null when there is nothing to
 * send (a blank Q5, or a Q6 with neither part answered). A value of the wrong shape is a bug in
 * the screen and throws.
 */
export function answerFor(q: Question, value: AnswerValue): unknown {
  switch (q.kind) {
    case "scale":
      if (typeof value !== "number" || !Number.isInteger(value) || value < q.min || value > q.max) {
        throw new SurveyAnswerError(`${q.id} needs an integer from ${q.min} to ${q.max}`);
      }
      return value;
    case "choice":
      if (typeof value !== "string" || !(PREFERENCES as readonly string[]).includes(value)) {
        throw new SurveyAnswerError(`${q.id} needs one of ${PREFERENCES.join(", ")}`);
      }
      return value;
    case "text": {
      if (typeof value !== "string") throw new SurveyAnswerError(`${q.id} needs text`);
      const text = value.trim().slice(0, q.maxLength);
      return text === "" ? null : text;
    }
    case "listening": {
      if (typeof value !== "object" || value === null) throw new SurveyAnswerError(`${q.id} needs { place, device }`);
      const place = value.place ?? null;
      const device = value.device ?? null;
      if (place !== null && !q.places.some((option) => option.value === place)) {
        throw new SurveyAnswerError(`${q.id}: unknown place '${place}'`);
      }
      if (device !== null && !q.devices.some((option) => option.value === device)) {
        throw new SurveyAnswerError(`${q.id}: unknown device '${device}'`);
      }
      if (place === null && device === null) return null;
      return { place, device };
    }
  }
}
