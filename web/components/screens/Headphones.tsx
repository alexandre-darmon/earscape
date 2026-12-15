"use client";

import { HEADPHONE_HELP, type HeadphonesView, type PlayerSession } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Frame, SoundBars, Text, Title } from "../ui";

/**
 * Test du casque (PRD 8.1 step 2, 14.4, 17.6). The text says what the sound does, so the check
 * does not rely on sound alone. Answers wait until the sound has played; after a wrong try the
 * help text and « Réessayer », after a second one the help text and « Continuer ».
 */
export function Headphones({ view, session }: { view: HeadphonesView; session: PlayerSession }) {
  const h = COPY.headphones;
  const help = view.mistake === null ? null : HEADPHONE_HELP[view.mistake];

  if (view.status !== "answering") {
    const failed = view.status === "failed";
    return (
      <Frame
        top={<span>{fr(h.title)}</span>}
        bottom={
          failed ? (
            <Button onClick={() => session.continueAfterHeadphones()}>{fr(h.continue)}</Button>
          ) : (
            <Button onClick={() => session.retryHeadphones()}>{fr(h.retry)}</Button>
          )
        }
      >
        <div className="flex flex-col gap-4">
          <Title>{fr(failed ? h.failedTitle : h.retryTitle)}</Title>
          {help === null ? null : <p className="text-pretty text-lg leading-snug">{fr(help)}</p>}
          {failed ? <Text>{fr(h.failedText)}</Text> : null}
        </div>
      </Frame>
    );
  }

  return (
    <Frame
      top={<span>{fr(h.sound(view.sound))}</span>}
      bottom={
        <>
          <div className="grid grid-cols-2 gap-3">
            <Button variant="secondary" className="min-h-16" disabled={view.playing} onClick={() => session.answerHeadphones("left")}>
              {fr(h.left)}
            </Button>
            <Button variant="secondary" className="min-h-16" disabled={view.playing} onClick={() => session.answerHeadphones("right")}>
              {fr(h.right)}
            </Button>
          </div>
          <Button variant="quiet" className="min-h-12" disabled={view.playing} onClick={() => session.replayHeadphoneSound()}>
            {fr(h.replay)}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Title>{fr(h.title)}</Title>
        <Text>{fr(h.intro)}</Text>
      </div>
      <div className="flex min-h-16 items-center gap-4 rounded-2xl border border-border bg-surface px-4">
        <SoundBars active={view.playing} />
        <p className="text-lg">{fr(view.playing ? h.listening : h.question)}</p>
      </div>
    </Frame>
  );
}
