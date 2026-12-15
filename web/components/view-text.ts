/**
 * Pure helpers of the screens, kept out of the components so Vitest can check them in Node.
 *
 *   captionAt(captions, position)   the caption of a segment at a position in seconds
 *   announcement(view)              what the aria-live region says when the screen changes
 *   talkStatus(view)                the line under the goal of a talk scene (whose turn it is)
 *   clockText(seconds)              "0:07", for the recording timer
 */

import type { SessionView, TalkView, TimedCaption } from "@/lib/player";
import { COPY } from "./copy";
import { fr } from "./typography";

/** The caption on screen at `position` seconds into the segment, or null between lines. */
export function captionAt(captions: readonly TimedCaption[], position: number): TimedCaption | null {
  for (const caption of captions) {
    if (caption.t <= position && position < caption.t + caption.d) return caption;
  }
  return null;
}

/**
 * Short text for screen readers, read politely when it changes: the screen and, inside a screen,
 * the step that changed (the headphone sound, the character speaking, a pause). Empty on the first
 * screen, which the page itself presents.
 */
export function announcement(view: SessionView): string {
  switch (view.screen) {
    case "welcome":
      return view.error === "story_unavailable" ? fr(COPY.unavailable.title) : "";
    case "headphones": {
      const h = COPY.headphones;
      if (view.status === "retry") return fr(`${h.retryTitle}.`);
      if (view.status === "failed") return fr(`${h.failedTitle}.`);
      return fr(`${h.title}. ${h.sound(view.sound)} : ${view.playing ? h.listening : h.question}`);
    }
    case "consent":
      return fr(COPY.consent.title);
    case "listen":
    case "choice":
    case "talk": {
      const v = COPY.version;
      const version = v.label(view.version);
      if (view.paused) return fr(`${version}. ${view.interrupted ? v.interruptedTitle : v.pausedTitle}.`);
      if (view.screen === "listen") return fr(version);
      if (view.screen === "choice") return fr(`${version}. ${COPY.choice.title} : ${view.prompt}`);
      return fr(`${version}. ${COPY.talk.title}. ${talkStatus(view)}`);
    }
    case "ending":
      return fr(COPY.ending.label(view.version));
    case "question": {
      const counter = COPY.questions.counter(view.number, view.total);
      return fr(`${counter} : ${view.question.text}`);
    }
    case "thanks":
      return view.email === "sent" ? fr(COPY.thanks.doneTitle) : fr(COPY.thanks.title);
    case "error":
      return fr(COPY.error.title);
  }
}

/**
 * Whose turn it is in a talk scene, and what the listener can do: the line under the goal. When the
 * tap options replaced the microphone or the field, the line says why instead (talkNotice).
 */
export function talkStatus(view: TalkView): string {
  const t = COPY.talk;
  if (view.thinking) return t.thinking(view.character);
  if (view.waiting) return t.speaking(view.character);
  const notice = talkNotice(view);
  if (notice !== "") return notice;
  if (view.panel === "voice") {
    if (view.voice === "starting") return t.opening;
    if (view.voice === "recording") return t.listening;
    return t.yourTurnVoice;
  }
  return view.panel === "text" ? t.yourTurnText : t.yourTurn;
}

/** Why the tap options replaced the microphone or the text field, or "". */
export function talkNotice(view: TalkView): string {
  if (view.notice === "fallback") return COPY.talk.fallback;
  if (view.notice === "mic_blocked") return COPY.talk.micBlocked;
  return "";
}

/** Seconds as m:ss, for the recording timer: 7 gives "0:07". */
export function clockText(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
