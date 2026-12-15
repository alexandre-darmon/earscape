"use client";

import { useState, type FormEvent } from "react";
import { EMAIL_QUESTION, type PlayerSession, type ThanksView } from "@/lib/player";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Frame, Text, Title } from "../ui";

/**
 * Merci (PRD 8.1 step 9, 14.4, 14.5 Q7): the optional email for the next episode, then « Merci ! ».
 * The email goes to /api/signup only (PlayerSession.submitEmail). « Non merci » skips it.
 */
export function Thanks({ view, session }: { view: ThanksView; session: PlayerSession }) {
  const t = COPY.thanks;
  const [email, setEmail] = useState("");
  const [skipped, setSkipped] = useState(false);

  if (view.email === "sent" || skipped) {
    return (
      <Frame>
        <div className="flex flex-col gap-4">
          <Title className="text-4xl">{fr(t.doneTitle)}</Title>
          <Text className="text-lg">{fr(t.doneText)}</Text>
          {view.email === "sent" ? <Text>{fr(t.doneEmail)}</Text> : null}
        </div>
      </Frame>
    );
  }

  const sending = view.email === "sending";
  const problem = view.email === "invalid" ? t.invalid : view.email === "error" ? t.error : null;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    void session.submitEmail(email);
  };

  return (
    <Frame
      bottom={
        <>
          <Button type="submit" form="signup" disabled={sending || email.trim() === ""}>
            {fr(sending ? t.sending : t.send)}
          </Button>
          <Button variant="quiet" className="min-h-12" disabled={sending} onClick={() => setSkipped(true)}>
            {fr(t.skip)}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <Title>{fr(t.title)}</Title>
        <p className="text-pretty text-lg leading-snug">{fr(EMAIL_QUESTION)}</p>
      </div>
      <form id="signup" onSubmit={submit} noValidate className="flex flex-col gap-2">
        <label htmlFor="email" className="text-sm font-medium">
          {fr(t.emailLabel)}
        </label>
        <input
          id="email"
          type="email"
          inputMode="email"
          autoComplete="email"
          autoCapitalize="none"
          spellCheck={false}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          aria-invalid={view.email === "invalid"}
          aria-describedby="email-hint email-problem"
          className="min-h-14 w-full rounded-xl border border-border bg-surface px-4 text-lg aria-[invalid=true]:border-neutral-400"
        />
        <p id="email-hint" className="text-sm text-muted">
          {fr(t.emailHint)}
        </p>
        <p id="email-problem" role={problem ? "alert" : undefined} className="min-h-5 text-sm text-foreground">
          {problem ? fr(problem) : null}
        </p>
      </form>
    </Frame>
  );
}
