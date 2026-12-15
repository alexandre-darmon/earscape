"use client";

import { useState } from "react";
import type { PlayerSession, WelcomeView } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Frame, HeadphonesIcon, Text, Title } from "../ui";

/**
 * Accueil (PRD 8.1 step 1, 14.4): what it is, how long it takes, « Mets ton casque », « Commencer ».
 * « Commencer » calls session.begin() inside the tap, which unlocks the audio (iOS needs the gesture).
 * `session` is null during server rendering and the first client render: the button waits.
 */
export function Welcome({ view, session }: { view: WelcomeView; session: PlayerSession | null }) {
  const w = COPY.welcome;
  const ready = session !== null && view.ready && !view.starting;
  const label = view.starting ? w.starting : view.ready ? w.start : w.loading;
  const problem = view.error === "session_failed" || view.error === "audio_unavailable" ? w[view.error] : null;

  return (
    <Frame
      bottom={
        <>
          <Button onClick={() => void session?.begin()} disabled={!ready} aria-describedby={problem ? "welcome-problem" : undefined}>
            {fr(label)}
          </Button>
          {/* Space kept for the message, so the button never moves. */}
          <p id="welcome-problem" role={problem ? "alert" : undefined} className="min-h-10 text-center text-sm text-muted">
            {problem ? fr(problem) : null}
          </p>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Title className="text-4xl">{w.title}</Title>
        <p className="min-h-14 text-pretty text-lg leading-snug">
          {fr(w.what)}
          {view.minutes === null ? "." : fr(w.duration(view.minutes))}
        </p>
        <Text>{fr(w.twice)}</Text>
      </div>
      <div className="flex items-start gap-4 rounded-2xl border border-border bg-surface p-4">
        <HeadphonesIcon className="mt-0.5 size-6 shrink-0" />
        <div className="flex flex-col gap-1">
          <p className="font-medium">{fr(w.headphones)}</p>
          <p className="text-sm leading-relaxed text-muted">{fr(w.headphonesHint)}</p>
        </div>
      </div>
    </Frame>
  );
}

/** The story could not be loaded (current.json or the manifest): say so and offer to try again. */
export function StoryUnavailable({ session }: { session: PlayerSession | null }) {
  const u = COPY.unavailable;
  const [retrying, setRetrying] = useState(false);
  const retry = async () => {
    setRetrying(true);
    await session?.load();
    setRetrying(false);
  };
  return (
    <Frame
      bottom={
        <Button onClick={() => void retry()} disabled={session === null || retrying}>
          {fr(retrying ? u.retrying : u.retry)}
        </Button>
      }
    >
      <div className="flex flex-col gap-4">
        <Title>{fr(u.title)}</Title>
        <Text>{fr(u.text)}</Text>
      </div>
    </Frame>
  );
}
