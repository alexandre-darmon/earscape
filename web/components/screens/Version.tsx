"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { ChoiceView, ListenView, PlayerSession, SpokenCaption, TalkView } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Eyebrow, Frame, OptionButton, PauseIcon } from "../ui";
import { captionAt, talkNotice, talkStatus } from "../view-text";
import { InputSwitch, TextPanel, VoicePanel } from "./TalkInput";

/**
 * The three screens of a version (PRD 14.4): Écoute, Choix and Scène de parole. They share a frame:
 * « Version 1 » or « Version 2 » at the top, the thin progress line, the captions switch and a
 * caption area at the bottom. Pausing (button or space bar) shows the « Reprendre » overlay
 * (ResumeOverlay.tsx), so these screens only offer the pause.
 */

export interface CaptionsProps {
  /** Captions are off by default during tests (PRD 14.4). */
  captions: boolean;
  onCaptions: (on: boolean) => void;
}

type VersionView = ListenView | ChoiceView | TalkView;

function VersionFrame({
  view,
  session,
  captions,
  onCaptions,
  spoken,
  progress,
  smallPause,
  children,
}: CaptionsProps & {
  view: VersionView;
  session: PlayerSession;
  /** The caption to show when captions are on. */
  spoken: SpokenCaption | null;
  progress?: ReactNode;
  /** Choice and talk screens: a small pause button next to the captions switch. */
  smallPause: boolean;
  children: ReactNode;
}) {
  const v = COPY.version;
  return (
    <Frame
      top={
        <div className="flex w-full flex-col gap-3 pt-3">
          <p className="font-medium text-foreground">{fr(v.label(view.version))}</p>
          {/* Same height on every version screen, so nothing moves when the screen changes. */}
          <div className="h-0.5 w-full overflow-hidden rounded-full bg-border" aria-hidden="true">
            {progress}
          </div>
        </div>
      }
      bottom={
        <>
          {/* Room for the longest line of the story (about 190 characters), so captions do not move the screen. */}
          <div className="flex min-h-36 flex-col justify-end" aria-hidden={!captions}>
            {captions && spoken !== null ? (
              <p className="text-pretty text-center text-base leading-snug">
                <span className="block text-sm text-muted">{fr(spoken.who)}</span>
                {fr(spoken.text)}
              </p>
            ) : null}
          </div>
          <div className="flex items-center justify-between gap-3">
            <button
              type="button"
              role="switch"
              aria-checked={captions}
              onClick={() => onCaptions(!captions)}
              className="inline-flex min-h-12 items-center gap-3 rounded-xl px-2 text-sm text-muted hover:text-foreground"
            >
              <span
                aria-hidden="true"
                className={`relative h-6 w-10 rounded-full border transition-colors ${captions ? "border-foreground bg-foreground" : "border-border bg-surface"}`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 size-4.5 rounded-full transition-transform ${captions ? "translate-x-4 bg-background" : "translate-x-0 bg-muted"}`}
                />
              </span>
              {fr(v.captions)}
            </button>
            {smallPause ? (
              <button
                type="button"
                onClick={() => void session.pause()}
                className="inline-flex min-h-12 items-center gap-2 rounded-xl border border-border bg-surface px-4 text-sm hover:border-neutral-600"
              >
                <PauseIcon className="size-4" />
                {fr(v.pause)}
              </button>
            ) : null}
          </div>
        </>
      }
    >
      {children}
    </Frame>
  );
}

/**
 * Écoute: the large pause button. A frame loop reads the position in the segment for the progress
 * line (a transform, so no layout work) and for the caption of that moment.
 */
export function Listen({ view, session, ...captions }: CaptionsProps & { view: ListenView; session: PlayerSession }) {
  const bar = useRef<HTMLDivElement>(null);
  const [timed, setTimed] = useState<SpokenCaption | null>(null);
  const lines = view.captions;

  useEffect(() => {
    let frame = 0;
    let shown: SpokenCaption | null = null;
    const tick = () => {
      const progress = session.progress();
      const ratio = progress === null || progress.duration <= 0 ? 0 : Math.min(1, Math.max(0, progress.position / progress.duration));
      if (bar.current !== null) bar.current.style.transform = `scaleX(${ratio})`;
      const line = progress === null ? null : captionAt(lines, progress.position);
      if (line !== shown) {
        shown = line;
        setTimed(line);
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [session, lines]);

  return (
    <VersionFrame
      view={view}
      session={session}
      spoken={view.caption ?? timed}
      smallPause={false}
      progress={<div ref={bar} className="h-full w-full origin-left bg-foreground" style={{ transform: "scaleX(0)" }} />}
      {...captions}
    >
      <h1 className="sr-only">{fr(COPY.version.label(view.version))}</h1>
      <div className="flex justify-center">
        <button
          type="button"
          onClick={() => void session.pause()}
          aria-label={fr(COPY.version.pauseLabel)}
          className="flex size-36 items-center justify-center rounded-full border border-border bg-surface transition-colors hover:border-neutral-600 active:bg-neutral-900"
        >
          <PauseIcon className="size-12" />
        </button>
      </div>
    </VersionFrame>
  );
}

/** Choix: the prompt and 2 or 3 large buttons, over the loop. Keys 1 to 3 pick (Player.tsx). */
export function Choice({ view, session, ...captions }: CaptionsProps & { view: ChoiceView; session: PlayerSession }) {
  return (
    <VersionFrame view={view} session={session} spoken={view.caption} smallPause {...captions}>
      <div className="flex flex-col gap-2">
        <Eyebrow>{fr(COPY.choice.title)}</Eyebrow>
        <h1 className="text-balance text-3xl font-semibold tracking-tight">{fr(view.prompt)}</h1>
      </div>
      <div className="flex flex-col gap-3">
        {view.options.map((option, position) => (
          <OptionButton key={option.index} shortcut={position + 1} disabled={view.paused} onClick={() => session.choose(option.index)}>
            {fr(option.label)}
          </OptionButton>
        ))}
      </div>
    </VersionFrame>
  );
}

/**
 * Scène de parole: the goal, whose turn it is, and the input of this turn. Phase 1: the tap options.
 * Phase 2: the microphone, the text field or the tap options, with buttons to switch between them
 * (TalkInput.tsx). Inputs stay in place but are disabled while the character speaks.
 */
export function Talk({ view, session, ...captions }: CaptionsProps & { view: TalkView; session: PlayerSession }) {
  const t = COPY.talk;
  const notice = !view.waiting && talkNotice(view) !== "";
  return (
    <VersionFrame view={view} session={session} spoken={view.caption} smallPause {...captions}>
      <div className="flex flex-col gap-2">
        <Eyebrow>{fr(t.goal)}</Eyebrow>
        <h1 className="text-balance text-2xl font-semibold leading-snug tracking-tight">{fr(view.goal)}</h1>
      </div>
      {/* Says why when the tap options replaced the microphone or the field: brighter then. */}
      <p
        className={`flex min-h-7 items-center gap-2 text-pretty leading-snug ${notice ? "text-foreground" : "text-muted"}`}
        aria-hidden="true"
      >
        {fr(talkStatus(view))}
      </p>
      {view.panel === "voice" ? <VoicePanel view={view} session={session} /> : null}
      {view.panel === "text" ? <TextPanel view={view} session={session} /> : null}
      {view.panel === "tap" ? (
        <div className="flex flex-col gap-3">
          {view.options.map((option, position) => (
            <OptionButton
              key={option.index}
              shortcut={position + 1}
              disabled={view.waiting || view.paused}
              onClick={() => session.tapOption(option.index)}
            >
              {fr(option.label)}
            </OptionButton>
          ))}
        </div>
      ) : null}
      <InputSwitch view={view} session={session} />
    </VersionFrame>
  );
}
