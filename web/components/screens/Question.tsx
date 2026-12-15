"use client";

import { useState, type ReactNode } from "react";
import type { PlayerSession, QuestionView } from "@/lib/player";
import type { ListeningQuestion, ScaleQuestion, TextQuestion } from "@/lib/player/survey";
import { COPY } from "../copy";
import { fr } from "../typography";
import { Button, Frame } from "../ui";

/**
 * Questions (PRD 14.5): Q1 and Q2 after each version, then Q3 to Q6 (and Q8 in phase 2). A rating
 * or a preference is sent with one tap; the free text and the listening place have « Continuer ».
 * Each answer goes to the server at once (PlayerSession.answer). The Player gives this component
 * a new key per question, so its local state starts empty.
 */
export function Question({ view, session }: { view: QuestionView; session: PlayerSession }) {
  const q = view.question;
  const group = view.version === null ? COPY.questions.final : COPY.version.label(view.version);
  const headingId = `question-${q.id}`;

  let body: ReactNode;
  if (q.kind === "scale") {
    body = <Scale question={q} labelledBy={headingId} onAnswer={(value) => session.answer(value)} />;
  } else if (q.kind === "choice") {
    body = (
      <div role="group" aria-labelledby={headingId} className="flex flex-col gap-3">
        {q.options.map((option) => (
          <Button key={option.value} variant="secondary" className="min-h-16 text-lg" onClick={() => session.answer(option.value)}>
            {fr(option.label)}
          </Button>
        ))}
      </div>
    );
  } else if (q.kind === "text") {
    return <FreeText view={view} question={q} group={group} session={session} />;
  } else {
    return <Listening view={view} question={q} group={group} session={session} />;
  }

  return (
    <Frame top={<QuestionTop group={group} view={view} />}>
      <h1 id={headingId} className="text-balance text-3xl font-semibold tracking-tight">
        {fr(q.text)}
      </h1>
      {body}
    </Frame>
  );
}

function QuestionTop({ group, view }: { group: string; view: QuestionView }) {
  return (
    <>
      <span className="font-medium text-foreground">{fr(group)}</span>
      <span>{fr(COPY.questions.counter(view.number, view.total))}</span>
    </>
  );
}

/** Five buttons, 1 to 5, with the meaning of both ends written under them. */
function Scale({ question, labelledBy, onAnswer }: { question: ScaleQuestion; labelledBy: string; onAnswer: (value: number) => void }) {
  const low = COPY.questions.low[question.id];
  const high = COPY.questions.high[question.id];
  const values = Array.from({ length: question.max - question.min + 1 }, (_, index) => question.min + index);
  return (
    <div role="group" aria-labelledby={labelledBy} className="flex flex-col gap-3">
      <div className="grid grid-cols-5 gap-2">
        {values.map((value) => (
          <button
            key={value}
            type="button"
            onClick={() => onAnswer(value)}
            aria-label={value === question.min ? `${value}, ${fr(low)}` : value === question.max ? `${value}, ${fr(high)}` : String(value)}
            className="flex min-h-16 items-center justify-center rounded-xl border border-border bg-surface font-mono text-xl transition-colors hover:border-neutral-600 active:bg-neutral-900"
          >
            {value}
          </button>
        ))}
      </div>
      <div className="flex justify-between text-sm text-muted" aria-hidden="true">
        <span>{fr(low)}</span>
        <span>{fr(high)}</span>
      </div>
    </div>
  );
}

function FreeText({ view, question, group, session }: { view: QuestionView; question: TextQuestion; group: string; session: PlayerSession }) {
  const [text, setText] = useState("");
  const blank = text.trim() === "";
  const q = COPY.questions;
  return (
    <Frame
      top={<QuestionTop group={group} view={view} />}
      bottom={
        <Button variant={blank ? "secondary" : "primary"} onClick={() => session.answer(text)}>
          {fr(blank ? q.skip : q.continue)}
        </Button>
      }
    >
      <h1 className="text-balance text-3xl font-semibold tracking-tight">
        <label htmlFor="free-text">{fr(question.text)}</label>
      </h1>
      <div className="flex flex-col gap-2">
        <textarea
          id="free-text"
          value={text}
          maxLength={question.maxLength}
          onChange={(event) => setText(event.target.value)}
          rows={5}
          aria-describedby="free-text-hint"
          className="w-full resize-none rounded-2xl border border-border bg-surface p-4 text-lg leading-relaxed placeholder:text-muted"
        />
        <p id="free-text-hint" className="text-sm text-muted">
          {fr(q.textLabel)}
        </p>
      </div>
    </Frame>
  );
}

/** Q6: where and with what, two groups of radio buttons on one screen. Either part may stay empty. */
function Listening({
  view,
  question,
  group,
  session,
}: {
  view: QuestionView;
  question: ListeningQuestion;
  group: string;
  session: PlayerSession;
}) {
  const [place, setPlace] = useState<string | null>(null);
  const [device, setDevice] = useState<string | null>(null);
  const empty = place === null && device === null;
  const q = COPY.questions;
  return (
    <Frame
      top={<QuestionTop group={group} view={view} />}
      bottom={
        <Button variant={empty ? "secondary" : "primary"} onClick={() => session.answer({ place, device })}>
          {fr(empty ? q.skip : q.continue)}
        </Button>
      }
    >
      <Radios legend={question.text} name="place" options={question.places} value={place} onChange={setPlace} />
      <Radios legend={question.deviceText} name="device" options={question.devices} value={device} onChange={setDevice} />
    </Frame>
  );
}

function Radios({
  legend,
  name,
  options,
  value,
  onChange,
}: {
  legend: string;
  name: string;
  options: readonly { value: string; label: string }[];
  value: string | null;
  onChange: (value: string) => void;
}) {
  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-3 text-balance text-2xl font-semibold tracking-tight">{fr(legend)}</legend>
      <div className="grid grid-cols-2 gap-2">
        {options.map((option) => (
          <label
            key={option.value}
            className="relative flex min-h-14 cursor-pointer items-center justify-center rounded-xl border border-border bg-surface px-3 text-center leading-tight transition-colors hover:border-neutral-600 has-[:checked]:border-foreground has-[:checked]:bg-foreground has-[:checked]:text-background has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-foreground"
          >
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              onChange={() => onChange(option.value)}
              // Invisible but covering the whole label: the tap lands on the real radio button.
              className="absolute inset-0 size-full cursor-pointer appearance-none rounded-xl opacity-0"
            />
            {fr(option.label)}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
