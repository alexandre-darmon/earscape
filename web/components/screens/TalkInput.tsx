"use client";

import { useEffect, useRef, useState } from "react";
import { RECORDER_MAX_SECONDS, type PlayerSession, type TalkMode, type TalkView } from "@/lib/player";
import { TALK_MAX_TEXT_CHARS } from "@/lib/server/contract";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, MicIcon, StopIcon } from "../ui";
import { clockText } from "../view-text";

/**
 * The phase 2 inputs of the Scène de parole (PRD 8.2, 14.4): the microphone button, the text field,
 * and the buttons that switch between them and the tap options. When the tap options replace the
 * others, the line under the goal says why (view-text.ts talkStatus). The session decides what is
 * allowed (lib/player/session.ts); these components only show it.
 */

/**
 * « Appuie pour parler », then « Appuie pour arrêter » with a timer and the input level. Taps call
 * the session synchronously, so the recorder opens the microphone inside the gesture (Safari).
 * While the microphone opens, the button is aria-disabled, not disabled: a disabled button loses the
 * keyboard focus, and space would then pause the story instead of stopping the recording.
 */
export function VoicePanel({ view, session }: { view: TalkView; session: PlayerSession }) {
  const t = COPY.talk;
  const recording = view.voice === "recording";
  const opening = view.voice === "starting";
  const disabled = view.waiting || view.paused;
  return (
    <div className="flex flex-col items-center gap-3">
      <button
        type="button"
        aria-pressed={recording}
        aria-describedby="talk-voice-hint"
        disabled={disabled}
        aria-disabled={opening || undefined}
        onClick={() => {
          if (opening) return;
          if (recording) session.stopRecording();
          else session.startRecording();
        }}
        className="group flex flex-col items-center gap-3 rounded-3xl px-6 py-2 disabled:cursor-not-allowed disabled:opacity-40 aria-disabled:cursor-not-allowed aria-disabled:opacity-40"
      >
        <span className="relative flex size-32 items-center justify-center">
          {recording ? <LevelRing session={session} /> : null}
          <span
            className={`relative flex size-32 items-center justify-center rounded-full border transition-colors ${
              recording
                ? "border-red-400/70 bg-red-500/10 text-red-300"
                : "border-border bg-surface text-foreground group-hover:border-neutral-600 group-active:bg-neutral-900"
            }`}
          >
            {recording ? <StopIcon className="size-10" /> : <MicIcon className="size-12" />}
          </span>
        </span>
        <span className="text-lg font-medium">{fr(recording ? t.stop : t.speak)}</span>
      </button>
      {/* Same height in both states, so nothing moves when the recording starts. */}
      <div id="talk-voice-hint" className="flex h-6 items-center justify-center text-sm text-muted">
        {recording ? <RecordingClock session={session} /> : fr(t.maxDuration(RECORDER_MAX_SECONDS))}
      </div>
    </div>
  );
}

/** A soft ring around the button that grows with the input level, read every frame. */
function LevelRing({ session }: { session: PlayerSession }) {
  const ring = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    let frame = 0;
    const tick = () => {
      const level = session.recordingStatus()?.level ?? 0;
      if (ring.current !== null) ring.current.style.transform = `scale(${1 + 0.3 * level})`;
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [session]);
  return <span ref={ring} aria-hidden="true" className="absolute inset-0 rounded-full bg-red-500/20" />;
}

/** « 0:07 / 0:20 » and a small level bar while the microphone records. */
function RecordingClock({ session }: { session: PlayerSession }) {
  const time = useRef<HTMLSpanElement>(null);
  const bar = useRef<HTMLSpanElement>(null);
  const [label, setLabel] = useState(COPY.talk.elapsed(0, RECORDER_MAX_SECONDS));
  useEffect(() => {
    let frame = 0;
    let shown = -1;
    const tick = () => {
      const status = session.recordingStatus();
      if (status !== null) {
        const whole = Math.floor(status.seconds);
        if (whole !== shown && time.current !== null) {
          shown = whole;
          time.current.textContent = `${clockText(whole)} / ${clockText(status.maxSeconds)}`;
          setLabel(COPY.talk.elapsed(whole, status.maxSeconds));
        }
        if (bar.current !== null) bar.current.style.transform = `scaleX(${status.level})`;
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [session]);
  return (
    <span className="flex items-center gap-3" role="timer" aria-label={fr(label)}>
      <span className="relative h-1.5 w-16 overflow-hidden rounded-full bg-border" aria-hidden="true">
        <span ref={bar} className="absolute inset-0 origin-left rounded-full bg-red-400" style={{ transform: "scaleX(0)" }} />
      </span>
      <span ref={time} className="font-mono tabular-nums" aria-hidden="true">
        {`${clockText(0)} / ${clockText(RECORDER_MAX_SECONDS)}`}
      </span>
    </span>
  );
}

/**
 * « Écrire plutôt »: a field and « Envoyer ». Enter sends; Shift+Enter starts a new line. The field
 * stays usable while the character speaks, so the next answer can be prepared; sending waits.
 */
export function TextPanel({ view, session }: { view: TalkView; session: PlayerSession }) {
  const t = COPY.talk;
  const [text, setText] = useState("");
  const blocked = view.waiting || view.paused;
  const send = () => {
    if (session.sendText(text)) setText("");
  };
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      <label htmlFor="talk-text" className="text-sm font-medium text-muted">
        {fr(t.textLabel(view.character))}
      </label>
      <textarea
        id="talk-text"
        // The listener chose to write: put the cursor there.
        autoFocus
        value={text}
        maxLength={TALK_MAX_TEXT_CHARS}
        rows={3}
        enterKeyHint="send"
        aria-describedby="talk-text-hint"
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
            event.preventDefault();
            send();
          }
        }}
        className="w-full resize-none rounded-2xl border border-border bg-surface p-4 text-lg leading-relaxed"
      />
      <p id="talk-text-hint" className="sr-only">
        {fr(t.textHint)}
      </p>
      <Button type="submit" disabled={blocked || text.trim() === ""}>
        {fr(t.send)}
      </Button>
    </form>
  );
}

function switchLabel(mode: TalkMode, view: TalkView): string {
  const t = COPY.talk;
  if (mode === "voice") return t.speakInstead;
  if (mode === "text") return t.write;
  // Without a microphone, « Je ne peux pas parler » would make no sense.
  return view.modes.includes("voice") ? t.cantSpeak : t.choose;
}

/**
 * The other inputs of this turn: « Écrire plutôt », « Je ne peux pas parler », « Parler plutôt ».
 * Hidden in phase 1 (tap only) and during a turn whose input failed (its tap options stay). Usable
 * while the microphone opens, so an unanswered permission prompt never blocks the talk: switching
 * drops the opening microphone (PlayerSession.showTalkInput).
 */
export function InputSwitch({ view, session }: { view: TalkView; session: PlayerSession }) {
  const others = view.modes.filter((mode) => mode !== view.panel);
  if (others.length === 0 || view.notice === "fallback") return null;
  const disabled = view.voice === "recording" || view.thinking || view.paused;
  return (
    <div className={`grid gap-2 ${others.length > 1 ? "grid-cols-2" : "grid-cols-1"}`}>
      {others.map((mode) => (
        <Button key={mode} variant="secondary" className="min-h-12 px-3 text-sm" disabled={disabled} onClick={() => session.showTalkInput(mode)}>
          {fr(switchLabel(mode, view))}
        </Button>
      ))}
    </div>
  );
}
