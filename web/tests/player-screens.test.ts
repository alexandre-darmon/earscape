import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { COPY } from "@/components/copy";
import { NBSP, fr } from "@/components/typography";
import { DOUBLE_TAP_MS, DOUBLE_TAP_PX, isSecondTapOfDoubleTap, type Tap } from "@/components/tap-guard";
import { announcement, captionAt } from "@/components/view-text";

/** Every string of the copy, with the functions called on sample values. */
function copyStrings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (typeof value === "function") {
    const fn = value as (...args: unknown[]) => unknown;
    return [1, 2].flatMap((n) => copyStrings(fn(n, n + 1)));
  }
  if (value !== null && typeof value === "object") return Object.values(value).flatMap(copyStrings);
  return [];
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sourceFiles(path);
    return /\.(ts|tsx|css)$/.test(name) ? [path] : [];
  });
}

describe("French typography", () => {
  it("adds non-breaking spaces before ? ! : ; and inside « »", () => {
    expect(fr("Tu l'entends ?")).toBe(`Tu l’entends${NBSP}?`);
    expect(fr("Merci !")).toBe(`Merci${NBSP}!`);
    expect(fr("Ton objectif : convaincre")).toBe(`Ton objectif${NBSP}: convaincre`);
    expect(fr("appuie sur « Commencer »")).toBe(`appuie sur «${NBSP}Commencer${NBSP}»`);
  });

  it("leaves text without punctuation alone", () => {
    expect(fr("Version 1")).toBe("Version 1");
  });
});

describe("captions", () => {
  const captions = [
    { who: "Narrateur", text: "Un", t: 0, d: 2 },
    { who: "Bastien", text: "Deux", t: 3, d: 1.5 },
  ];

  it("returns the line on screen at a position, and nothing between lines", () => {
    expect(captionAt(captions, 0)?.text).toBe("Un");
    expect(captionAt(captions, 1.99)?.text).toBe("Un");
    expect(captionAt(captions, 2.5)).toBeNull();
    expect(captionAt(captions, 3)?.text).toBe("Deux");
    expect(captionAt(captions, 4.5)).toBeNull();
    expect(captionAt([], 1)).toBeNull();
  });
});

describe("screen announcements", () => {
  it("names the screen for screen readers", () => {
    expect(announcement({ screen: "welcome", ready: true, starting: false, error: null, minutes: 8 })).toBe("");
    expect(announcement({ screen: "welcome", ready: false, starting: false, error: "story_unavailable", minutes: null })).toBe(
      "Histoire indisponible",
    );
    expect(announcement({ screen: "consent", askTranscripts: false })).toBe(fr(COPY.consent.title));
    expect(announcement({ screen: "thanks", email: "sent" })).toBe(`Merci${NBSP}!`);
    expect(announcement({ screen: "error", code: "x" })).toBe(fr(COPY.error.title));
  });
});

describe("double tap guard", () => {
  const first: Tap = { time: 1000, x: 266, y: 472, screen: "question:1:q1" };

  it("ignores the second tap of a double tap when it lands on the screen the first tap opened", () => {
    // Q1 and Q2 have their 1 to 5 buttons in the same place: the second tap would answer Q2.
    expect(isSecondTapOfDoubleTap(first, { time: 1150, x: 268, y: 470, screen: "question:1:q2" })).toBe(true);
  });

  it("lets a tap through after the delay, away from the first tap, or on the same screen", () => {
    expect(isSecondTapOfDoubleTap(null, first)).toBe(false);
    expect(isSecondTapOfDoubleTap(first, { ...first, time: 1000 + DOUBLE_TAP_MS, screen: "question:1:q2" })).toBe(false);
    expect(isSecondTapOfDoubleTap(first, { ...first, time: 1100, x: 266 + DOUBLE_TAP_PX + 1, screen: "question:1:q2" })).toBe(false);
    // Two quick taps on the captions switch: the screen did not change, both count.
    expect(isSecondTapOfDoubleTap(first, { ...first, time: 1100 })).toBe(false);
  });
});

describe("public text", () => {
  const hype = /\b(incroyable|révolutionnaire|unique|magique|exceptionnel|ultime|époustouflant|immersi(f|ve))\b/i;

  it("has no em dash and no hype word in the screen copy", () => {
    const strings = copyStrings(COPY);
    expect(strings.length).toBeGreaterThan(50);
    for (const text of strings) {
      expect(text, text).not.toMatch(/[—–]/);
      expect(text, text).not.toMatch(hype);
    }
  });

  it("has no em dash in the screen components and the test page", () => {
    const root = join(__dirname, "..");
    const files = [...sourceFiles(join(root, "components")), ...sourceFiles(join(root, "app", "test")), join(root, "app", "globals.css")];
    for (const file of files) expect(readFileSync(file, "utf8"), file).not.toContain("—");
  });
});
