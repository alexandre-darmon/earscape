"use client";

import { useState } from "react";
import type { ConsentView, PlayerSession } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Frame, Title } from "../ui";

/**
 * Consentement (PRD 8.1 step 3, 14.4, 17.4): age, what is collected, 90 days of retention. In phase 2
 * only, what happens to speech and the unticked box about keeping what the listener says.
 * « J'accepte » starts Version 1 inside the tap.
 */
export function Consent({ view, session }: { view: ConsentView; session: PlayerSession }) {
  const c = COPY.consent;
  const [transcripts, setTranscripts] = useState(false);
  const items = view.askTranscripts ? [...c.items, c.speech] : c.items;

  return (
    <Frame
      bottom={
        <>
          <Button onClick={() => session.acceptConsent(view.askTranscripts && transcripts)}>{fr(c.accept)}</Button>
          <p className="text-center text-sm text-muted">{fr(c.acceptHint)}</p>
        </>
      }
    >
      <Title>{fr(c.title)}</Title>
      <ul className="flex flex-col gap-4">
        {items.map((item) => (
          <li key={item} className="flex gap-3 text-pretty leading-relaxed">
            <span aria-hidden="true" className="mt-2.5 size-1.5 shrink-0 rounded-full bg-muted" />
            <span>{fr(item)}</span>
          </li>
        ))}
      </ul>
      {view.askTranscripts ? (
        <label className="flex min-h-14 cursor-pointer items-start gap-3 rounded-2xl border border-border bg-surface p-4 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-foreground">
          <input
            type="checkbox"
            checked={transcripts}
            onChange={(event) => setTranscripts(event.target.checked)}
            aria-describedby="transcripts-hint"
            className="mt-0.5 size-6 shrink-0 accent-white"
          />
          <span className="flex flex-col gap-1">
            <span className="leading-snug">{fr(c.transcripts)}</span>
            <span id="transcripts-hint" className="text-sm text-muted">
              {fr(c.transcriptsHint)}
            </span>
          </span>
        </label>
      ) : null}
    </Frame>
  );
}
