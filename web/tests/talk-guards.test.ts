/** The "2 words" rule (PRD 15.1 step 2) and the guards of PRD 15.3, as pure functions. */

import { describe, expect, it } from "vitest";
import { applyGuards, countWords, normalizeText, quoteFound } from "@/lib/talk/guards";

const IDS = ["order", "open_question", "fit_proposal"];
const SAID = "Pourquoi tu refuses ? Il s'est passé quelque chose ?";

describe("countWords", () => {
  it.each([
    ["", 0],
    ["   ", 0],
    ["Pourquoi ?", 1],
    ["? ! …", 0],
    ["Ouvre-la !", 1],
    ["C'est vrai", 2],
    ["  ouvre   la\nvanne ", 3],
    ["3 enfants", 2],
  ])("counts %j as %i", (text, count) => {
    expect(countWords(text)).toBe(count);
  });
});

describe("normalizeText and quoteFound", () => {
  it("removes case, accents and punctuation", () => {
    expect(normalizeText("Ça, c'est NON !  Élise… ")).toBe("ca c est non elise");
  });

  it("finds a quote whatever its case, accents and punctuation", () => {
    expect(quoteFound("il s’est PASSE quelque chose", SAID)).toBe(true);
    expect(quoteFound("Pourquoi tu refuses?", SAID)).toBe(true);
  });

  it("needs whole words, and an empty quote is never found", () => {
    expect(quoteFound("refus", SAID)).toBe(false);
    expect(quoteFound("", SAID)).toBe(false);
    expect(quoteFound(" ?! ", SAID)).toBe(false);
    expect(quoteFound("ouvre la vanne", SAID)).toBe(false);
  });
});

describe("applyGuards", () => {
  it("keeps a known intent with a quote from the transcript", () => {
    expect(applyGuards({ intent: "open_question", confidence: 0.92, quote: "Pourquoi tu refuses" }, IDS, SAID)).toEqual({
      intent: "open_question",
      confidence: 0.92,
      quote: "Pourquoi tu refuses",
      guards: [],
    });
  });

  it("turns an intent that is not in the list into off_topic", () => {
    for (const intent of ["fly_away", "not_understood", "", 42, null]) {
      const result = applyGuards({ intent, confidence: 0.9, quote: "Pourquoi tu refuses" }, IDS, SAID);
      expect(result.intent).toBe("off_topic");
      expect(result.guards).toEqual(["unknown_intent"]);
    }
  });

  it("accepts off_topic as an answer", () => {
    expect(applyGuards({ intent: "off_topic", confidence: 0.8, quote: "Pourquoi" }, IDS, SAID)).toMatchObject({
      intent: "off_topic",
      guards: [],
    });
  });

  it("halves the confidence when the quote is not in the transcript", () => {
    const result = applyGuards({ intent: "open_question", confidence: 1, quote: "qu'est-ce qui te retient" }, IDS, SAID);
    expect(result).toMatchObject({ intent: "open_question", confidence: 0.5, guards: ["quote_not_found"] });
  });

  it("turns a confidence below 0.5 into off_topic, after the quote rule", () => {
    expect(applyGuards({ intent: "order", confidence: 0.49, quote: "Pourquoi tu refuses" }, IDS, SAID)).toMatchObject({
      intent: "off_topic",
      confidence: 0.49,
      guards: ["low_confidence"],
    });
    expect(applyGuards({ intent: "order", confidence: 0.9, quote: "Ouvre la vanne" }, IDS, SAID)).toMatchObject({
      intent: "off_topic",
      confidence: 0.45,
      guards: ["quote_not_found", "low_confidence"],
    });
    expect(applyGuards({ intent: "order", confidence: 0.5, quote: "Pourquoi" }, IDS, SAID).intent).toBe("order");
  });

  it("reads a missing or unreadable confidence as 0 and clamps it to 0..1", () => {
    expect(applyGuards({ intent: "order", quote: "Pourquoi" }, IDS, SAID)).toMatchObject({ intent: "off_topic", confidence: 0 });
    expect(applyGuards({ intent: "order", confidence: "high", quote: "Pourquoi" }, IDS, SAID).confidence).toBe(0);
    expect(applyGuards({ intent: "order", confidence: "0.8", quote: "Pourquoi" }, IDS, SAID).confidence).toBe(0.8);
    expect(applyGuards({ intent: "order", confidence: 7, quote: "Pourquoi" }, IDS, SAID).confidence).toBe(1);
    expect(applyGuards({ intent: "order", confidence: -1, quote: "Pourquoi" }, IDS, SAID).confidence).toBe(0);
  });

  it("treats a missing quote as not found", () => {
    expect(applyGuards({ intent: "order", confidence: 0.9 }, IDS, SAID)).toEqual({
      intent: "off_topic",
      confidence: 0.45,
      quote: "",
      guards: ["quote_not_found", "low_confidence"],
    });
  });
});
