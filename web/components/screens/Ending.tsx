"use client";

import type { EndingView, PlayerSession } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Eyebrow, Frame } from "../ui";

/** Fin (PRD 8.1 step 7, 14.4): the outcome and the debrief text, then the questions about this version. */
export function Ending({ view, session }: { view: EndingView; session: PlayerSession }) {
  const e = COPY.ending;
  return (
    <Frame
      top={<span className="font-medium text-foreground">{fr(COPY.version.label(view.version))}</span>}
      bottom={<Button onClick={() => session.continueAfterEnding()}>{fr(e.continue)}</Button>}
    >
      <div className="flex flex-col gap-2">
        <Eyebrow>{fr(e.label(view.version))}</Eyebrow>
        <h1 className="text-balance text-3xl font-semibold tracking-tight">
          {fr(view.outcome === null ? e.noOutcome : e.outcome[view.outcome])}
        </h1>
      </div>
      {view.debrief === null ? null : (
        <p className="text-pretty rounded-2xl border border-border bg-surface p-5 text-lg leading-relaxed">{fr(view.debrief)}</p>
      )}
    </Frame>
  );
}
