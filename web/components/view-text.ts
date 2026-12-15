/**
 * Pure helpers of the screens, kept out of the components so Vitest can check them in Node.
 *
 *   captionAt(captions, position)   the caption of a segment at a position in seconds
 *   announcement(view)              what the aria-live region says when the screen changes
 */

import type { SessionView, TimedCaption } from "@/lib/player";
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
      const turn = view.waiting ? COPY.talk.speaking(view.character) : COPY.talk.yourTurn;
      return fr(`${version}. ${COPY.talk.title}. ${turn}`);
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
