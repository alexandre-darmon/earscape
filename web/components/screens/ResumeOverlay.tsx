"use client";

import { useEffect, useRef } from "react";
import type { PlayerSession } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { PlayIcon } from "../ui";

/**
 * « Reprendre » (PRD 14.3, 14.4): over a version screen while it is paused, by the listener (pause
 * button, space bar) or by the system (a call, another app). resume() runs inside the tap, which
 * lets iOS start the audio again. The overlay covers the screen, so nothing under it moves.
 */
export function ResumeOverlay({ interrupted, session }: { interrupted: boolean; session: PlayerSession }) {
  const v = COPY.version;
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    button.current?.focus({ preventScroll: true });
  }, []);

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="resume-title"
      aria-describedby="resume-text"
      className="fixed inset-0 z-50 flex flex-col items-center justify-center gap-8 bg-background/95 px-6 text-center backdrop-blur-sm"
    >
      <div className="flex max-w-sm flex-col gap-3">
        <h2 id="resume-title" className="text-2xl font-semibold tracking-tight">
          {fr(interrupted ? v.interruptedTitle : v.pausedTitle)}
        </h2>
        <p id="resume-text" className="text-pretty leading-relaxed text-muted">
          {fr(interrupted ? v.interruptedText : v.pausedText)}
        </p>
      </div>
      <button
        ref={button}
        type="button"
        onClick={() => void session.resume()}
        className="flex flex-col items-center gap-3 rounded-3xl p-2 text-lg font-medium"
      >
        <span className="flex size-36 items-center justify-center rounded-full bg-foreground text-background transition-colors hover:bg-white active:bg-neutral-300">
          <PlayIcon className="ml-1 size-12" />
        </span>
        {fr(v.resume)}
      </button>
    </div>
  );
}
