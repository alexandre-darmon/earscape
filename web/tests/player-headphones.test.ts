/**
 * Headphone check logic (PRD 14.4), platform category (PRD 14.8) and survey answers (PRD 14.5).
 */

import { describe, expect, it } from "vitest";
import { HEADPHONE_HELP, HeadphoneCheck, type Side } from "@/lib/player/headphones";
import { platformFromUserAgent } from "@/lib/player/platform";
import { answerFor, finalQuestions, question, SurveyAnswerError } from "@/lib/player/survey";

/** A random source that returns the given values in turn. */
const sequence = (...values: number[]) => {
  let i = 0;
  return () => values[i++ % values.length] as number;
};

function answerAll(check: HeadphoneCheck, sides: Side[]): void {
  for (const side of sides) check.answer(side);
}

describe("HeadphoneCheck", () => {
  it("plays left then right, or right then left, at random", () => {
    expect(new HeadphoneCheck(sequence(0.2)).order).toEqual(["left", "right"]);
    expect(new HeadphoneCheck(sequence(0.7)).order).toEqual(["right", "left"]);
  });

  it("passes when both answers are right on the first try", () => {
    const check = new HeadphoneCheck(sequence(0.2));
    expect(check.current).toBe("left");
    expect(check.soundNumber).toBe(1);
    check.answer("left");
    expect(check.current).toBe("right");
    expect(check.soundNumber).toBe(2);
    check.answer("right");
    expect(check).toMatchObject({ status: "done", result: "pass", mistake: null, current: null });
  });

  it("allows one retry with a new order, then gives retry_pass", () => {
    const check = new HeadphoneCheck(sequence(0.2, 0.9));
    answerAll(check, ["right", "left"]);
    expect(check).toMatchObject({ status: "retry", result: null, mistake: "swapped" });
    expect(check.answer("left")).toBe(false);
    expect(check.retry()).toBe(true);
    expect(check.order).toEqual(["right", "left"]);
    answerAll(check, ["right", "left"]);
    expect(check).toMatchObject({ status: "done", result: "retry_pass", attempt: 2 });
  });

  it("fails after a second wrong try, and says what looks wrong", () => {
    const check = new HeadphoneCheck(sequence(0.2));
    answerAll(check, ["left", "left"]);
    expect(check.mistake).toBe("same_side");
    check.retry();
    answerAll(check, ["right", "right"]);
    expect(check).toMatchObject({ status: "done", result: "fail", mistake: "same_side" });
    expect(check.retry()).toBe(false);
  });

  it("has French help text for each mistake, without em dashes", () => {
    for (const text of Object.values(HEADPHONE_HELP)) {
      expect(text).not.toContain("—");
      expect(text.length).toBeGreaterThan(20);
    }
  });
});

describe("platformFromUserAgent", () => {
  it.each([
    ["Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 Version/18.1 Mobile/15E148 Safari/604.1", 5, "ios"],
    ["Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36", 5, "android"],
    ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15", 5, "ios"],
    ["Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15", 0, "desktop"],
    ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36", 0, "desktop"],
  ] as const)("%s (%d touch points) is %s", (userAgent, touchPoints, platform) => {
    expect(platformFromUserAgent(userAgent, touchPoints)).toBe(platform);
  });
});

describe("survey", () => {
  it("asks Q3, Q4, Q5 and Q6 at the end, and Q8 only in phase 2", () => {
    expect(finalQuestions(1, undefined)).toEqual(["q3", "q4", "q5", "q6"]);
    expect(finalQuestions(2, "version_1")).toEqual(["q3", "q4", "q5", "q6", "q8"]);
  });

  it("skips Q4 when Q3 is « Pas de préférence »", () => {
    expect(finalQuestions(1, "none")).toEqual(["q3", "q5", "q6"]);
    expect(finalQuestions(2, "none")).toEqual(["q3", "q5", "q6", "q8"]);
  });

  it("uses the French questions of PRD 14.5 and names the talk character in Q8", () => {
    expect(question("q1").text).toBe("Tu as aimé cette version ?");
    expect(question("q3")).toMatchObject({ kind: "choice", options: [{ label: "Version 1" }, { label: "Version 2" }, { label: "Pas de préférence" }] });
    expect(question("q8", "Bastien").text).toBe("La réaction de Bastien t'a paru juste ?");
  });

  it("checks answers and turns them into what /api/survey expects", () => {
    expect(answerFor(question("q1"), 4)).toBe(4);
    expect(() => answerFor(question("q1"), 6)).toThrow(SurveyAnswerError);
    expect(() => answerFor(question("q2"), 2.5)).toThrow(SurveyAnswerError);
    expect(answerFor(question("q3"), "none")).toBe("none");
    expect(() => answerFor(question("q3"), "version_3")).toThrow(SurveyAnswerError);
    expect(answerFor(question("q5"), "  Le son  ")).toBe("Le son");
    expect(answerFor(question("q5"), "   ")).toBeNull();
    expect(answerFor(question("q6"), { place: "transports" })).toEqual({ place: "transports", device: null });
    expect(answerFor(question("q6"), {})).toBeNull();
    expect(() => answerFor(question("q6"), { device: "radio" })).toThrow("unknown device");
  });
});
