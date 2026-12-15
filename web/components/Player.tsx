"use client";

import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { createBrowserSession, type Phase, type PlayerSession, type SessionView } from "@/lib/player";
import { Consent } from "./screens/Consent";
import { Ending } from "./screens/Ending";
import { Headphones } from "./screens/Headphones";
import { Problem } from "./screens/Problem";
import { Question } from "./screens/Question";
import { ResumeOverlay } from "./screens/ResumeOverlay";
import { Thanks } from "./screens/Thanks";
import { Choice, Listen, Talk } from "./screens/Version";
import { StoryUnavailable, Welcome } from "./screens/Welcome";
import { isSecondTapOfDoubleTap, type Tap } from "./tap-guard";
import { announcement } from "./view-text";

/**
 * The player of a test link (PRD 14.4): one PlayerSession (lib/player) drives the whole session,
 * and this component shows the screen of its current view. The page (app/test/[token]/page.tsx)
 * is a server component that checks the token and passes the settings in.
 *
 * Keyboard (PRD 14.3, 17.6): space pauses and resumes, keys 1 to 3 pick an option, and every
 * control is a real button or field, so Tab and Enter reach everything. The second tap of a double
 * tap is ignored when it lands on the screen the first tap opened (tap-guard.ts).
 */

export interface PlayerProps {
  token: string;
  /** STORY_BASE_URL: Vercel Blob in production, /dev-story in development. */
  storyBaseUrl: string;
  storyId: string;
  /** TEST_PHASE: 2 adds the transcript box of the consent screen, voice and text in talk scenes, and Q8. */
  phase: Phase;
}

/**
 * End-to-end test builds only: `npm run e2e` builds the app with NEXT_PUBLIC_E2E=1, and every audio
 * file is then cut to this many seconds, so the test plays two whole versions in about a minute.
 * Next.js writes the value into the bundle at build time; a production build never sets it.
 */
const E2E_MAX_BUFFER_SECONDS = process.env.NEXT_PUBLIC_E2E === "1" ? 1.2 : undefined;

/** What the server renders, and the client until the session exists. */
const LOADING: SessionView = { screen: "welcome", ready: false, starting: false, error: null, minutes: null };

const noSubscription = () => () => undefined;

export function Player({ token, storyBaseUrl, storyId, phase }: PlayerProps) {
  const [session, setSession] = useState<PlayerSession | null>(null);
  const [captions, setCaptions] = useState(false);

  useEffect(() => {
    const player = createBrowserSession({ token, storyBaseUrl, storyId, phase, maxBufferSeconds: E2E_MAX_BUFFER_SECONDS });
    setSession(player.session);
    return player.dispose;
  }, [token, storyBaseUrl, storyId, phase]);

  const subscribe = useCallback((listener: () => void) => (session === null ? noSubscription() : session.subscribe(listener)), [session]);
  const view = useSyncExternalStore(
    subscribe,
    () => session?.view ?? LOADING,
    () => LOADING,
  );

  useKeyboard(session);
  const main = useScreenFocus(screenKey(view));
  const paused = (view.screen === "listen" || view.screen === "choice" || view.screen === "talk") && view.paused;
  // In a talk scene, the input on screen counts too: a double tap on « Appuie pour parler » must not
  // stop the recording it just started, nor press what replaces « Écrire plutôt ».
  const talkInput = view.screen === "talk" ? `:${view.panel}:${view.voice}` : "";
  useDoubleTapGuard(`${screenKey(view)}:${paused}${talkInput}`);

  return (
    <>
      <p role="status" aria-live="polite" className="sr-only">
        {announcement(view)}
      </p>
      <main ref={main} tabIndex={-1} inert={paused} aria-hidden={paused || undefined} className="min-h-dvh outline-none">
        <Screen view={view} session={session} captions={captions} onCaptions={setCaptions} />
      </main>
      {paused && session !== null && (view.screen === "listen" || view.screen === "choice" || view.screen === "talk") ? (
        <ResumeOverlay interrupted={view.interrupted} session={session} />
      ) : null}
    </>
  );
}

function Screen({
  view,
  session,
  captions,
  onCaptions,
}: {
  view: SessionView;
  session: PlayerSession | null;
  captions: boolean;
  onCaptions: (on: boolean) => void;
}) {
  if (view.screen === "welcome") {
    return view.error === "story_unavailable" ? <StoryUnavailable session={session} /> : <Welcome view={view} session={session} />;
  }
  // Every other view comes from a session.
  if (session === null) return null;
  switch (view.screen) {
    case "headphones":
      return <Headphones view={view} session={session} />;
    case "consent":
      return <Consent view={view} session={session} />;
    case "listen":
      return <Listen view={view} session={session} captions={captions} onCaptions={onCaptions} />;
    case "choice":
      return <Choice view={view} session={session} captions={captions} onCaptions={onCaptions} />;
    case "talk":
      return <Talk view={view} session={session} captions={captions} onCaptions={onCaptions} />;
    case "ending":
      return <Ending view={view} session={session} />;
    case "question":
      return <Question key={`${view.version ?? "final"}-${view.question.id}`} view={view} session={session} />;
    case "thanks":
      return <Thanks view={view} session={session} />;
    case "error":
      return <Problem />;
  }
}

/** Changes when a new screen appears (not when a screen updates in place). */
function screenKey(view: SessionView): string {
  switch (view.screen) {
    case "welcome":
      return `welcome:${view.error === "story_unavailable"}`;
    case "headphones":
      return `headphones:${view.attempt}:${view.status}`;
    case "listen":
      return `listen:${view.version}`;
    case "choice":
    case "talk":
      return `${view.screen}:${view.version}:${view.node}`;
    case "ending":
      return `ending:${view.version}`;
    case "question":
      return `question:${view.version}:${view.question.id}`;
    case "thanks":
      return `thanks:${view.email === "sent"}`;
    default:
      return view.screen;
  }
}

/**
 * On a new screen: back to the top, and when the button that was tapped is gone, focus moves to
 * the page, so Tab starts from the top of the new screen instead of from nowhere.
 */
function useScreenFocus(key: string) {
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    window.scrollTo(0, 0);
    const active = document.activeElement;
    if (active === null || active === document.body || !document.contains(active)) {
      main.current?.focus({ preventScroll: true });
    }
  }, [key]);
  return main;
}

/**
 * Ignore the second tap of a double tap when the first one changed the screen (tap-guard.ts): it
 * would answer the next question, skip the email or pause the next scene. The listener runs in the
 * capture phase on window, before React's handlers on the document. A click with `detail` 0 comes
 * from the keyboard (Enter, space) and always counts.
 */
function useDoubleTapGuard(screen: string) {
  const current = useRef(screen);
  useLayoutEffect(() => {
    current.current = screen;
  }, [screen]);
  useEffect(() => {
    let last: Tap | null = null;
    const onClick = (event: MouseEvent) => {
      if (event.detail === 0) return;
      const tap: Tap = { time: event.timeStamp, x: event.clientX, y: event.clientY, screen: current.current };
      if (last !== null && isSecondTapOfDoubleTap(last, tap)) {
        event.preventDefault();
        event.stopImmediatePropagation();
        // A third quick tap of the same burst is ignored too.
        last = { ...tap, screen: last.screen };
        return;
      }
      last = tap;
    };
    window.addEventListener("click", onClick, true);
    return () => window.removeEventListener("click", onClick, true);
  }, []);
}

/**
 * Space pauses or resumes and keys 1 to 3 pick an option, unless the listener is typing (the talk
 * scene's text field included). In a talk scene the keys pick only when the options are on screen.
 */
function useKeyboard(session: PlayerSession | null) {
  useEffect(() => {
    if (session === null) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.repeat || event.altKey || event.ctrlKey || event.metaKey) return;
      const target = event.target instanceof Element ? event.target : null;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      // Space on a focused button presses that button, as everywhere else on the web.
      if (event.key === " " && target?.closest("button, a, summary")) return;
      if (session.handleKey(event.key)) event.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [session]);
}
