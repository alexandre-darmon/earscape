/**
 * Pure helpers of the phase 2 talk screen (components/view-text.ts): the line under the goal, the
 * notice that replaces the inputs, the screen reader announcement and the recording timer.
 */

import { describe, expect, it } from "vitest";
import { COPY } from "@/components/copy";
import { NBSP, fr } from "@/components/typography";
import { announcement, clockText, talkNotice, talkStatus } from "@/components/view-text";
import type { TalkView } from "@/lib/player";

const base: TalkView = {
  screen: "talk",
  version: 1,
  node: "bastien",
  paused: false,
  interrupted: false,
  caption: null,
  character: "Bastien",
  goal: "Convaincre Bastien d'ouvrir la vanne.",
  options: [],
  waiting: false,
  modes: ["voice", "text", "tap"],
  panel: "voice",
  voice: "idle",
  thinking: false,
  notice: null,
};

describe("talk screen text", () => {
  it("says whose turn it is and what the listener can do", () => {
    expect(talkStatus(base)).toBe("À toi : parle-lui.");
    expect(talkStatus({ ...base, voice: "starting" })).toBe(COPY.talk.opening);
    expect(talkStatus({ ...base, voice: "recording" })).toBe("Parle, puis appuie de nouveau.");
    expect(talkStatus({ ...base, panel: "text" })).toBe("À toi : écris-lui.");
    expect(talkStatus({ ...base, panel: "tap" })).toBe("À toi : choisis ce que tu lui dis.");
    expect(talkStatus({ ...base, waiting: true })).toBe("Bastien parle…");
    expect(talkStatus({ ...base, waiting: true, thinking: true })).toBe("Bastien réfléchit…");
  });

  it("says why the tap options are on screen, in place of whose turn it is", () => {
    expect(talkNotice(base)).toBe("");
    expect(talkNotice({ ...base, panel: "tap", notice: "fallback" })).toBe(COPY.talk.fallback);
    expect(talkNotice({ ...base, panel: "tap", notice: "mic_blocked" })).toBe(COPY.talk.micBlocked);
    expect(talkStatus({ ...base, panel: "tap", notice: "fallback" })).toBe(COPY.talk.fallback);
    expect(talkStatus({ ...base, panel: "tap", notice: "mic_blocked" })).toBe(COPY.talk.micBlocked);
    // Once an option is tapped, the reply plays: the line says so.
    expect(talkStatus({ ...base, panel: "tap", notice: "fallback", waiting: true })).toBe("Bastien parle…");
  });

  it("announces the talk state and the notice to screen readers", () => {
    expect(announcement(base)).toBe(`Version 1. Scène de parole. À toi${NBSP}: parle-lui.`);
    expect(announcement({ ...base, panel: "tap", notice: "fallback" })).toBe(
      fr(`Version 1. Scène de parole. ${COPY.talk.fallback}`),
    );
    expect(announcement({ ...base, paused: true })).toBe("Version 1. En pause.");
  });

  it("shows the recording time as m:ss", () => {
    expect(clockText(0)).toBe("0:00");
    expect(clockText(7.9)).toBe("0:07");
    expect(clockText(20)).toBe("0:20");
    expect(clockText(75)).toBe("1:15");
    expect(clockText(-1)).toBe("0:00");
    expect(COPY.talk.elapsed(1, 20)).toBe("1 seconde sur 20");
    expect(COPY.talk.elapsed(7, 20)).toBe("7 secondes sur 20");
  });

  it("uses the PRD wording for the three inputs", () => {
    expect(COPY.talk.speak).toBe("Appuie pour parler");
    expect(COPY.talk.write).toBe("Écrire plutôt");
    expect(COPY.talk.cantSpeak).toBe("Je ne peux pas parler");
  });
});
