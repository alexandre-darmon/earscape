/**
 * The whole Test 1 session as one flow (PRD 8.1, 14.4 to 14.6): no React and no Web Audio here.
 * Sound goes through an AudioPort (lib/audio/engine.ts), events through an EventSink
 * (lib/player/events.ts), answers through a SessionApi (lib/player/api.ts), and time through an
 * injected Clock, so tests run a full session with fakes and fake timers.
 *
 * Screens read `session.view` and call one method per listener action:
 *
 *   view.screen     shows                                          actions
 *   welcome         « Commencer » once `ready`                      begin()  (inside the tap: unlocks audio)
 *   headphones      sound 1 or 2 of the try, then the help text      answerHeadphones(side), retryHeadphones(),
 *                                                                    replayHeadphoneSound(), continueAfterHeadphones()
 *   consent         the consent text; the transcript box if asked    acceptConsent(transcripts)
 *   listen          « Version 1 » or « Version 2 », pause, progress  pause(), resume(), progress()
 *   choice          prompt and 2 or 3 buttons over the loop          choose(option.index)
 *   talk            goal and tap options (disabled while waiting)    tapOption(option.index)
 *   ending          the debrief of the outcome                       continueAfterEnding()
 *   question        one question of the survey                       answer(value)
 *   thanks          optional email, « Merci ! »                      submitEmail(email)
 *   error           something broke; offer to reload the page
 *   Keyboard: handleKey(event.key) handles space (pause) and 1 to 3 (options) on desktop.
 *
 * Order: Accueil, Test du casque, Consentement, Version 1 (first variant of the A/B order) with its
 * ending and debrief, Q1 and Q2, Version 2 (the other variant), Q1 and Q2, then Q3 to Q6 (Q4 skipped
 * when Q3 is « Pas de préférence ») and Q8 in phase 2, then Merci with the optional email (Q7, sent
 * to /api/signup only). The variant is never in the view: the test is blind (PRD 14.5).
 *
 * Inside a version, one StoryRuntime turns inputs into actions, and this flow turns actions into
 * sound and screens. While a segment plays, the flow already knows the next node
 * (nextNodeAfterScene), so the next segment or the loop starts in the segment's tail.
 */

import type { AudioPort, EngineEvent, SegmentProgress } from "@/lib/audio/engine";
import {
  parseSignupBody,
  variantsOf,
  type AbOrder,
  type EventType,
  type Platform,
  type Preference,
  type SurveyQuestion,
  type Variant,
} from "@/lib/server/contract";
import { END } from "@/lib/runtime/manifest";
import type { ChoiceNode, Outcome, SceneNode, TalkNode } from "@/lib/runtime/manifest";
import {
  resolveClip,
  StoryRuntime,
  type Action,
  type ClipId,
  type InputSource,
  type VisibleOption,
  type VisibleTapOption,
} from "@/lib/runtime/story";
import { AnswerOutbox } from "./answers";
import type { SessionApi } from "./api";
import { PausableTimer, sleep, systemClock, type Clock } from "./clock";
import type { EventSink } from "./events";
import { HeadphoneCheck, type HeadphoneMistake, type Side } from "./headphones";
import { sessionMinutes } from "./duration";
import { nextNodeAfterScene, nodeOf, variantRef, type LoadedStory } from "./load";
import { answerFor, finalQuestions, question, VERSION_QUESTIONS, type AnswerValue, type Phase, type Question } from "./survey";

export type VersionNumber = 1 | 2;
/** Talk input modes. Test 1 (M4) offers tap only; voice and text come with M5 in phase 2. */
export type TalkMode = "tap" | "voice" | "text";

export interface SpokenCaption {
  /** Display name of the speaker (« Bastien », « Narrateur »). */
  who: string;
  text: string;
}

export interface TimedCaption extends SpokenCaption {
  /** Start and duration in seconds, from the start of the segment (compare with progress().position). */
  t: number;
  d: number;
}

/** Fields shared by the three screens of a version. */
export interface VersionScreen {
  version: VersionNumber;
  node: string;
  paused: boolean;
  /** Paused by the system (phone call, other app): show « Reprendre ». */
  interrupted: boolean;
  /** Text of the clip playing (reprompt, reply, idle line), for captions and screen readers. */
  caption: SpokenCaption | null;
}

export type WelcomeError = "story_unavailable" | "session_failed" | "audio_unavailable";
export type EmailStatus = "idle" | "invalid" | "sending" | "sent" | "error";

export interface WelcomeView {
  screen: "welcome";
  /** The story is loaded: « Commencer » can be enabled. */
  ready: boolean;
  /** begin() is waiting for the server. */
  starting: boolean;
  error: WelcomeError | null;
  /** « environ N minutes » for the whole session, once the story is loaded (lib/player/duration.ts). */
  minutes: number | null;
}

export interface HeadphonesView {
  screen: "headphones";
  attempt: 1 | 2;
  /** Which sound of the try to answer. Never say which side it is: that is the test. */
  sound: 1 | 2;
  /** The sound is playing: answers wait until it ends. */
  playing: boolean;
  /** retry: wrong first try, show the help and « Réessayer ». failed: wrong again, show the help and let the listener go on. */
  status: "answering" | "retry" | "failed";
  mistake: HeadphoneMistake | null;
}

export interface ConsentView {
  screen: "consent";
  /** Phase 2 only: the unticked box about keeping what the listener says (PRD 14.4). */
  askTranscripts: boolean;
}

export interface ListenView extends VersionScreen {
  screen: "listen";
  captions: TimedCaption[];
}

export interface ChoiceView extends VersionScreen {
  screen: "choice";
  prompt: string;
  options: VisibleOption[];
}

export interface TalkView extends VersionScreen {
  screen: "talk";
  character: string;
  goal: string;
  options: VisibleTapOption[];
  /** A reply is playing or about to: options are shown but disabled. */
  waiting: boolean;
  modes: TalkMode[];
}

export interface EndingView {
  screen: "ending";
  version: VersionNumber;
  node: string;
  outcome: Outcome | null;
  debrief: string | null;
}

export interface QuestionView {
  screen: "question";
  /** The version the question is about, or null for the final questions. */
  version: VersionNumber | null;
  question: Question;
  /** Position in this group of questions, from 1, and the group's size. */
  number: number;
  total: number;
}

export interface ThanksView {
  screen: "thanks";
  email: EmailStatus;
}

export interface ErrorView {
  screen: "error";
  code: string;
}

export type SessionView =
  | WelcomeView
  | HeadphonesView
  | ConsentView
  | ListenView
  | ChoiceView
  | TalkView
  | EndingView
  | QuestionView
  | ThanksView
  | ErrorView;

/** Extra data of a talk input, for the talk_turn event. */
export interface TalkInputDetails {
  /** Index of the tap option. */
  option?: number;
  /** Classifier confidence (M5). */
  confidence?: number | null;
  /** End of speech to reply start (M5). */
  latencyMs?: number | null;
}

export interface SessionOptions {
  loadStory: () => Promise<LoadedStory>;
  audio: AudioPort;
  api: SessionApi;
  events: EventSink;
  /** TEST_PHASE: 2 adds the transcript consent box and Q8. */
  phase: Phase;
  platform: Platform;
  clock?: Clock;
  random?: () => number;
  /** Development only: the server honors it outside production. */
  abOrder?: AbOrder;
}

/** A headphone sound that never reports its end (suspended audio) must not block the check. */
const TEST_SOUND_TIMEOUT_MS = 2500;

export { SURVEY_RETRY_MS } from "./answers";

export class PlayerSession {
  private current: SessionView = { screen: "welcome", ready: false, starting: false, error: null, minutes: null };
  private readonly listeners = new Set<() => void>();
  private story: LoadedStory | null = null;
  private variants: [Variant, Variant] | null = null;
  private version: VersionNumber | null = null;
  private runtime: StoryRuntime | null = null;
  /** Bumped when a version starts and on dispose: async steps of an older run stop. */
  private epoch = 0;
  private timer: PausableTimer | null = null;
  private paused = false;
  private interrupted = false;
  private choiceShownAt = 0;
  /** The next scene, already scheduled in the tail of the playing one. */
  private chained: { node: string; ended: Promise<void> } | null = null;
  private clipToken = 0;
  private soundToken = 0;
  private headphones: HeadphoneCheck | null = null;
  private q3: Preference | undefined;
  private characterName = "Bastien";
  private readonly unsubscribeAudio: () => void;
  /** Survey answers not stored yet: a lost answer is sent again (lib/player/answers.ts). */
  private readonly answers: AnswerOutbox;

  private readonly audio: AudioPort;
  private readonly api: SessionApi;
  private readonly events: EventSink;
  private readonly clock: Clock;
  private readonly random: () => number;

  constructor(private readonly options: SessionOptions) {
    this.audio = options.audio;
    this.api = options.api;
    this.events = options.events;
    this.clock = options.clock ?? systemClock;
    this.random = options.random ?? Math.random;
    this.unsubscribeAudio = this.audio.subscribe((event) => this.onAudioEvent(event));
    this.answers = new AnswerOutbox({
      send: (answers) => this.api.postSurvey(answers),
      clock: this.clock,
      onProblem: (code, questions) => this.logSession("error", { code, message: questions.join(",") }),
    });
  }

  /** The current screen. A new object after every change (for React's useSyncExternalStore). */
  get view(): SessionView {
    return this.current;
  }

  /** Call `listener` after every change of the view. Returns a function that unsubscribes. */
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  /**
   * Position in the segment of the scene on screen, for the progress line and timed captions; null
   * on other screens. The next scene starts in the tail of this one (chained), but its captions
   * must wait until the screen shows it.
   */
  progress(): SegmentProgress | null {
    const view = this.current;
    if (view.screen !== "listen" || this.story === null || this.runtime === null) return null;
    const scene = nodeOf(this.story.manifest, view.node);
    const ref = scene?.type === "scene" ? scene.audio[this.runtime.variant] : undefined;
    return ref === undefined ? null : this.audio.progress(this.story.audioUrl(ref.src));
  }

  // -------------------------------------------------------------------------------------------
  // Accueil
  // -------------------------------------------------------------------------------------------

  /** Load the story. Call once when the page opens; call again after a "story_unavailable" error. */
  async load(): Promise<void> {
    if (this.story !== null) return;
    try {
      const story = await this.options.loadStory();
      this.story = story;
      const talk = Object.values(story.manifest.nodes).find((node): node is TalkNode => node.type === "talk");
      if (talk !== undefined) this.characterName = this.displayName(talk.character);
      if (this.current.screen === "welcome") {
        this.setView({ ...this.current, ready: true, error: null, minutes: sessionMinutes(story.manifest) });
      }
    } catch (error) {
      console.error(error);
      if (this.current.screen === "welcome") this.setView({ ...this.current, ready: false, error: "story_unavailable" });
    }
  }

  /**
   * « Commencer ». Call it synchronously in the tap handler: it unlocks the audio first, as iOS
   * requires, then starts the session on the server and plays the first headphone sound.
   */
  async begin(): Promise<void> {
    const view = this.current;
    if (view.screen !== "welcome" || !view.ready || view.starting || this.story === null) return;
    const unlocking = this.audio.unlock();
    unlocking.catch(() => undefined);
    this.setView({ ...view, starting: true, error: null });

    let started: { session_id: string; ab_order: AbOrder };
    try {
      started = await this.api.startSession(this.options.platform, this.options.abOrder);
    } catch (error) {
      console.error(error);
      this.setView({ ...view, ready: true, starting: false, error: "session_failed" });
      return;
    }
    try {
      await unlocking;
    } catch {
      this.setView({ ...view, ready: true, starting: false, error: "audio_unavailable" });
      return;
    }

    this.variants = variantsOf(started.ab_order);
    this.logSession("session_start", {
      platform: this.options.platform,
      ab_order: started.ab_order,
      phase: this.options.phase,
      story_version: this.story.version,
    });
    this.events.enable();
    this.prefetchVersionStart(this.variants[0]);

    this.headphones = new HeadphoneCheck(this.random);
    this.setView({ screen: "headphones", attempt: 1, sound: 1, playing: true, status: "answering", mistake: null });
    this.playHeadphoneSound();
  }

  // -------------------------------------------------------------------------------------------
  // Test du casque
  // -------------------------------------------------------------------------------------------

  /** « À gauche » or « À droite » for the current sound. Ignored while the sound plays. */
  answerHeadphones(side: Side): boolean {
    const view = this.current;
    const check = this.headphones;
    if (view.screen !== "headphones" || view.status !== "answering" || view.playing || check === null) return false;
    check.answer(side);
    if (check.status === "answering") {
      this.setView({ ...view, sound: check.soundNumber, playing: true });
      this.playHeadphoneSound();
    } else if (check.status === "retry") {
      this.setView({ ...view, status: "retry", mistake: check.mistake });
    } else if (check.result !== null) {
      this.logSession("headphone_check", { result: check.result, attempts: check.attempt, mistake: check.mistake });
      if (check.result === "fail") this.setView({ ...view, status: "failed", mistake: check.mistake });
      else this.showConsent();
    }
    return true;
  }

  /** « Réessayer » after a wrong first try: a new random order. */
  retryHeadphones(): boolean {
    const view = this.current;
    if (view.screen !== "headphones" || this.headphones?.retry() !== true) return false;
    this.setView({ ...view, attempt: 2, sound: 1, playing: true, status: "answering", mistake: null });
    this.playHeadphoneSound();
    return true;
  }

  /** « Réécouter »: play the current sound again. */
  replayHeadphoneSound(): boolean {
    const view = this.current;
    if (view.screen !== "headphones" || view.status !== "answering" || view.playing) return false;
    this.setView({ ...view, playing: true });
    this.playHeadphoneSound();
    return true;
  }

  /** After a failed check, the listener may go on anyway (decision of 2026-12-15). */
  continueAfterHeadphones(): boolean {
    const view = this.current;
    if (view.screen !== "headphones" || view.status !== "failed") return false;
    this.showConsent();
    return true;
  }

  // -------------------------------------------------------------------------------------------
  // Consentement and versions
  // -------------------------------------------------------------------------------------------

  /** « J'accepte ». `transcripts` is the phase 2 box; it is always false in phase 1. Starts Version 1. */
  acceptConsent(transcripts = false): boolean {
    if (this.current.screen !== "consent") return false;
    this.logSession("consent", { transcripts: this.options.phase === 2 && transcripts });
    this.startVersion(1);
    return true;
  }

  /** Pick a visible option of the choice, by its index in the manifest (option.index). */
  choose(index: number): boolean {
    const view = this.current;
    const runtime = this.runtime;
    if (view.screen !== "choice" || this.paused || runtime === null) return false;
    const option = view.options.find((candidate) => candidate.index === index);
    if (option === undefined) return false;
    this.cancelTimer();
    const data: Record<string, unknown> = {
      option: index,
      decision_ms: Math.max(0, Math.round(this.clock.now() - this.choiceShownAt)),
    };
    if (option.to !== END) data.to = option.to;
    this.logVersion("choice_made", view.node, data);
    this.setView({ ...this.versionScreen(view.node), screen: "listen", captions: [] });
    void this.run(runtime.choose(index), this.epoch);
    return true;
  }

  /** Tap a visible option of the talk scene, by its index in the manifest (option.index). */
  tapOption(index: number): boolean {
    const view = this.current;
    if (view.screen !== "talk") return false;
    const option = view.options.find((candidate) => candidate.index === index);
    if (option === undefined) return false;
    return this.talkInput(option.intent, "tap", { option: index });
  }

  /**
   * One input in the talk scene: an intent id, "off_topic" or "not_understood". Tap options call
   * it with source "tap". Extension point for M5: the recorder and the text field send the input
   * to /api/talk, then call talkInput(intent, "voice" or "text", { confidence, latencyMs }).
   */
  talkInput(intent: string, source: InputSource, details: TalkInputDetails = {}): boolean {
    const view = this.current;
    const runtime = this.runtime;
    if (view.screen !== "talk" || view.waiting || this.paused || runtime === null) return false;
    let actions: Action[];
    try {
      actions = runtime.talkInput(intent, source);
    } catch (error) {
      console.error(error);
      return false;
    }
    this.cancelTimer();
    this.setView({ ...view, waiting: true });
    const step = runtime.lastTalkStep;
    if (step !== null) {
      const data: Record<string, unknown> = {
        mode: source,
        input: step.input,
        intent: step.intent,
        else_applied: step.else_applied,
        turn: step.turn,
        confidence: details.confidence ?? null,
        latency_ms: details.latencyMs ?? null,
      };
      if (details.option !== undefined) data.option = details.option;
      this.logVersion("talk_turn", view.node, data);
      if (step.ended && step.outcome !== null) this.logVersion("talk_outcome", view.node, { outcome: step.outcome, turns: step.turn });
    }
    void this.run(actions, this.epoch);
    return true;
  }

  /** Pause button, space bar. Only inside a version. */
  async pause(): Promise<void> {
    const view = this.current;
    if (!isVersionView(view) || this.paused) return;
    this.paused = true;
    this.timer?.pause();
    this.setView({ ...view, paused: true });
    this.logVersion("pause", view.node, { reason: "button" });
    await this.audio.pause();
  }

  /** « Reprendre », after a pause or an interruption. Call it synchronously in the tap handler. */
  async resume(): Promise<void> {
    const view = this.current;
    if (!isVersionView(view) || !this.paused) return;
    const reason = this.interrupted ? "interruption" : "button";
    this.paused = false;
    this.interrupted = false;
    this.timer?.resume();
    this.setView({ ...view, paused: false, interrupted: false });
    this.logVersion("resume", view.node, { reason });
    await this.audio.resume();
  }

  togglePause(): void {
    void (this.paused ? this.resume() : this.pause());
  }

  /** « Continuer » on the ending screen: the questions about this version. */
  continueAfterEnding(): boolean {
    const view = this.current;
    if (view.screen !== "ending") return false;
    this.showQuestion(view.version, VERSION_QUESTIONS[0] as SurveyQuestion);
    return true;
  }

  // -------------------------------------------------------------------------------------------
  // Questions and Merci
  // -------------------------------------------------------------------------------------------

  /**
   * Answer the question on screen: an integer 1 to 5 (scale), a Preference (q3), text (q5, may be
   * blank) or { place, device } (q6). Each answer is sent at once, so a listener who stops before
   * the end still counts; an answer the network lost is sent again later (lib/player/answers.ts).
   * After Q2 of Version 1, Version 2 starts: call it inside the tap handler.
   * Throws SurveyAnswerError for a value of the wrong shape (a bug in the screen).
   */
  answer(value: AnswerValue): boolean {
    const view = this.current;
    if (view.screen !== "question" || this.variants === null) return false;
    const q = view.question;
    const answer = answerFor(q, value);
    if (answer !== null) {
      const variant = view.version === null ? null : variantOf(this.variants, view.version);
      void this.answers.add({ variant, question: q.id, answer });
    }
    if (q.id === "q3") this.q3 = answer as Preference;

    const ids = view.version === null ? finalQuestions(this.options.phase, this.q3) : [...VERSION_QUESTIONS];
    const next = ids[ids.indexOf(q.id) + 1];
    if (next !== undefined) this.showQuestion(view.version, next);
    else if (view.version === 1) this.startVersion(2);
    else if (view.version === 2) this.showQuestion(null, "q3");
    else this.finish();
    return true;
  }

  /** Q7: the optional email, sent to /api/signup only. Resolves true when stored. */
  async submitEmail(email: string): Promise<boolean> {
    const view = this.current;
    if (view.screen !== "thanks" || view.email === "sending" || view.email === "sent") return false;
    const parsed = parseSignupBody({ email });
    if (!parsed.ok) {
      this.setView({ screen: "thanks", email: "invalid" });
      return false;
    }
    this.setView({ screen: "thanks", email: "sending" });
    void this.answers.flush(); // the network works again, maybe: answers still waiting go too
    const ok = await this.api.signup(parsed.value.email);
    this.setView({ screen: "thanks", email: ok ? "sent" : "error" });
    return ok;
  }

  /**
   * The page is being hidden or closed: send the survey answers that still wait (the network lost
   * them earlier), so a listener who closes the tab on « Merci ! » keeps them when the network is back.
   */
  sendWaitingAnswers(): void {
    void this.answers.flush();
  }

  /** Desktop keyboard (PRD 14.3): space pauses or resumes, 1 to 3 pick the nth visible option. */
  handleKey(key: string): boolean {
    const view = this.current;
    if (key === " " || key === "Spacebar") {
      if (!isVersionView(view)) return false;
      this.togglePause();
      return true;
    }
    if (!/^[1-3]$/.test(key)) return false;
    const position = Number(key) - 1;
    if (view.screen === "choice") {
      const option = view.options[position];
      return option !== undefined && this.choose(option.index);
    }
    if (view.screen === "talk") {
      const option = view.options[position];
      return option !== undefined && this.tapOption(option.index);
    }
    return false;
  }

  /** Stop everything: the page is closing or the component unmounts. */
  dispose(): void {
    this.epoch += 1;
    this.cancelTimer();
    this.unsubscribeAudio();
    this.audio.stopAll();
    void this.events.flush();
    void this.answers.flush();
    this.answers.dispose();
    this.listeners.clear();
  }

  // -------------------------------------------------------------------------------------------
  // Internals
  // -------------------------------------------------------------------------------------------

  private setView(view: SessionView): void {
    this.current = view;
    for (const listener of [...this.listeners]) listener();
  }

  private logSession(type: EventType, data: Record<string, unknown>): void {
    this.events.log({ type, variant: null, node: null, data });
  }

  private logVersion(type: EventType, node: string | null, data: Record<string, unknown> = {}): void {
    this.events.log({ type, variant: this.runtime?.variant ?? null, node, data });
  }

  private displayName(who: string): string {
    const cast = this.story?.manifest.cast;
    return cast !== undefined && Object.hasOwn(cast, who) ? (cast[who]?.display ?? who) : who;
  }

  /**
   * Called inside the tap. When the system suspended the audio meanwhile (the help text sends the
   * listener to the phone's settings, iOS suspends the page), wake it first: a sound scheduled on
   * a suspended context would never be heard, and the check would fail for the wrong reason.
   */
  private playHeadphoneSound(): void {
    const side = this.headphones?.current;
    if (side === null || side === undefined) return;
    if (this.audio.state === "interrupted") void this.audio.resume();
    const token = ++this.soundToken;
    void Promise.race([this.audio.playTestSound(side), sleep(this.clock, TEST_SOUND_TIMEOUT_MS)]).then(() => {
      const view = this.current;
      if (token === this.soundToken && view.screen === "headphones") this.setView({ ...view, playing: false });
    });
  }

  private showConsent(): void {
    this.setView({ screen: "consent", askTranscripts: this.options.phase === 2 });
  }

  private prefetchVersionStart(variant: Variant): void {
    const story = this.story;
    if (story === null) return;
    const start = nodeOf(story.manifest, story.manifest.start);
    const ref = start?.type === "scene" ? start.audio[variant] : undefined;
    this.audio.prefetch([...(ref === undefined ? [] : [story.audioUrl(ref.src)]), ...story.upcoming(story.manifest.start, variant)]);
  }

  private startVersion(version: VersionNumber): void {
    const story = this.story;
    const variants = this.variants;
    if (story === null || variants === null) return;
    this.epoch += 1;
    this.cancelTimer();
    this.paused = false;
    this.interrupted = false;
    this.chained = null;
    // Inside the tap that starts the version: makes sure the audio runs even if the system
    // suspended it while the listener answered questions.
    this.audio.unlock().catch(() => undefined);
    this.version = version;
    this.runtime = new StoryRuntime(story.manifest, variantOf(variants, version));
    this.logVersion("version_start", null, { version });
    void this.run(this.runtime.start(), this.epoch);
  }

  private versionScreen(node: string): VersionScreen {
    return { version: this.version ?? 1, node, paused: this.paused, interrupted: this.interrupted, caption: null };
  }

  /** Perform actions in order. Each step may return follow-up actions (a segment's end). */
  private async run(actions: Action[], epoch: number): Promise<void> {
    const queue = [...actions];
    try {
      while (queue.length > 0 && epoch === this.epoch) {
        const action = queue.shift() as Action;
        queue.unshift(...(await this.perform(action, epoch)));
      }
    } catch (error) {
      if (epoch === this.epoch) this.fail("story_error", error);
    }
  }

  private async perform(action: Action, epoch: number): Promise<Action[]> {
    switch (action.kind) {
      case "playSegment":
        return this.playScene(action.node, epoch);
      case "showChoice":
        this.showChoice(action.node, action.options, epoch);
        return [];
      case "startTalk":
        this.startTalk(action.node);
        return [];
      case "showTapOptions":
        this.showTapOptions(action.node, action.options, epoch);
        return [];
      case "playClip":
        await this.playClip(action.node, action.clip, epoch);
        return [];
      case "ending":
        this.showEnding(action.node, action.outcome ?? null);
        return [];
      case "end":
        this.endVersion();
        return [];
    }
  }

  private async playScene(node: string, epoch: number): Promise<Action[]> {
    const { story, runtime } = this.required();
    const variant = runtime.variant;
    const scene = nodeOf(story.manifest, node) as SceneNode;
    const ref = scene.audio[variant];
    if (ref === undefined) throw new Error(`scene '${node}' has no ${variant} audio`);

    this.setView({ ...this.versionScreen(node), screen: "listen", captions: this.captions(scene, variant) });
    this.logVersion("segment_start", node);
    this.audio.prefetch(story.upcoming(node, variant));

    const ended = this.chained?.node === node ? this.chained.ended : this.audio.playSegment(story.audioUrl(ref.src));
    this.chained = null;
    this.prepareNext(scene, node, variant);
    await ended;
    if (epoch !== this.epoch) return [];
    this.logVersion("segment_end", node);
    return runtime.segmentEnded(node);
  }

  /**
   * While a segment plays, start what follows it in its tail: the next scene's segment, or the loop
   * of the choice or talk node (rich variant only; the plain variant decides in silence).
   */
  private prepareNext(scene: SceneNode, node: string, variant: Variant): void {
    const { story, runtime } = this.required();
    const nextId = nextNodeAfterScene(story.manifest, node, runtime.snapshot().flags);
    const next = nodeOf(story.manifest, nextId);
    if (next?.type === "scene") {
      const ref = next.audio[variant];
      if (ref !== undefined) {
        this.chained = { node: nextId, ended: this.audio.playSegment(story.audioUrl(ref.src), { chain: true }) };
      }
    } else if (next?.type === "choice" || next?.type === "talk") {
      const loop = variantRef(next.bed ?? scene.loop, variant);
      if (loop !== undefined) void this.audio.startLoop(story.audioUrl(loop.src));
    }
  }

  private showChoice(node: string, options: VisibleOption[], epoch: number): void {
    const { story, runtime } = this.required();
    const choice = nodeOf(story.manifest, node) as ChoiceNode;
    this.setView({ ...this.versionScreen(node), screen: "choice", prompt: choice.prompt, options });
    this.logVersion("choice_shown", node, { options: options.map((option) => option.index) });
    this.choiceShownAt = this.clock.now();
    this.audio.prefetch(story.upcoming(node, runtime.variant));
    if (choice.reprompt !== null) this.startWait(choice.reprompt.after, epoch);
  }

  private startTalk(node: string): void {
    const { story, runtime } = this.required();
    const talk = nodeOf(story.manifest, node) as TalkNode;
    this.setView({
      ...this.versionScreen(node),
      screen: "talk",
      character: this.displayName(talk.character),
      goal: talk.goal,
      options: [],
      waiting: true,
      // M5: add "voice" and "text" in phase 2, once /api/talk and the recorder exist.
      modes: ["tap"],
    });
    this.logVersion("talk_start", node);
    this.audio.prefetch(story.upcoming(node, runtime.variant));
  }

  private showTapOptions(node: string, options: VisibleTapOption[], epoch: number): void {
    const view = this.current;
    if (view.screen !== "talk" || view.node !== node) return;
    this.setView({ ...view, options, waiting: false });
    const talk = nodeOf(this.required().story.manifest, node) as TalkNode;
    if (talk.idle !== null) this.startWait(talk.idle.after, epoch);
  }

  /** Reprompt (choice) or idle line (talk) after `seconds` without input. The runtime plays each once. */
  private startWait(seconds: number, epoch: number): void {
    this.cancelTimer();
    this.timer = new PausableTimer(this.clock, seconds * 1000, () => {
      this.timer = null;
      if (epoch !== this.epoch || this.runtime === null) return;
      for (const action of this.runtime.noInput()) {
        if (action.kind === "playClip") void this.playClip(action.node, action.clip, epoch);
      }
    });
    if (!this.paused) this.timer.resume();
  }

  private cancelTimer(): void {
    this.timer?.cancel();
    this.timer = null;
  }

  private async playClip(node: string, clip: ClipId, epoch: number): Promise<void> {
    const { story, runtime } = this.required();
    const resolved = resolveClip(story.manifest, node, clip);
    const ref = resolved?.audio[runtime.variant];
    if (resolved === null || ref === undefined) return;
    const token = ++this.clipToken;
    const owner = nodeOf(story.manifest, node);
    const who = owner?.type === "talk" ? owner.character : owner?.type === "choice" ? (owner.reprompt?.who ?? "NARRATOR") : "NARRATOR";
    const view = this.current;
    if (isVersionView(view)) this.setView({ ...view, caption: { who: this.displayName(who), text: resolved.text } });
    if (clip === "reprompt") this.logVersion("reprompt_played", node);
    await this.audio.playClip(story.audioUrl(ref.src));
    const after = this.current;
    if (epoch === this.epoch && token === this.clipToken && isVersionView(after) && after.caption !== null) {
      this.setView({ ...after, caption: null });
    }
  }

  private showEnding(node: string, outcome: Outcome | null): void {
    const { runtime } = this.required();
    const version = this.version ?? 1;
    this.cancelTimer();
    this.setView({ screen: "ending", version, node, outcome, debrief: runtime.debrief()?.text ?? null });
    const data: Record<string, unknown> = { ending: node, version };
    if (outcome !== null) data.outcome = outcome;
    this.logVersion("version_end", null, data);
  }

  private endVersion(): void {
    this.cancelTimer();
    this.audio.stopAll();
    void this.events.flush();
    if (this.version === 1 && this.variants !== null) this.prefetchVersionStart(this.variants[1]);
  }

  private showQuestion(version: VersionNumber | null, id: SurveyQuestion): void {
    const ids = version === null ? finalQuestions(this.options.phase, this.q3) : [...VERSION_QUESTIONS];
    this.setView({
      screen: "question",
      version,
      question: question(id, this.characterName),
      number: ids.indexOf(id) + 1,
      total: ids.length,
    });
  }

  private finish(): void {
    this.setView({ screen: "thanks", email: "idle" });
    void this.events.flush();
  }

  private captions(scene: SceneNode, variant: Variant): TimedCaption[] {
    return (scene.captions[variant] ?? []).map((caption) => ({
      t: caption.t,
      d: caption.d,
      who: this.displayName(caption.who),
      text: caption.text,
    }));
  }

  private onAudioEvent(event: EngineEvent): void {
    const view = this.current;
    if (event.type === "error") {
      // The engine skipped the file and the story goes on (decision of 2026-12-15).
      const data = { code: event.code, message: event.message };
      if (isVersionView(view)) this.logVersion("error", view.node, data);
      else this.logSession("error", data);
      return;
    }
    if (!isVersionView(view)) return;
    if (event.state === "interrupted" && !this.paused) {
      this.paused = true;
      this.interrupted = true;
      this.timer?.pause();
      this.setView({ ...view, paused: true, interrupted: true });
      this.logVersion("pause", view.node, { reason: "interruption" });
    } else if (event.state === "running" && this.interrupted) {
      // The system gave the audio back by itself.
      this.paused = false;
      this.interrupted = false;
      this.timer?.resume();
      this.setView({ ...view, paused: false, interrupted: false });
      this.logVersion("resume", view.node, { reason: "system" });
    }
  }

  private fail(code: string, error: unknown): void {
    console.error(error);
    this.cancelTimer();
    this.logSession("error", { code, message: String((error as Error)?.message ?? error).slice(0, 300) });
    this.audio.stopAll();
    this.setView({ screen: "error", code });
    void this.events.flush();
  }

  private required(): { story: LoadedStory; runtime: StoryRuntime } {
    if (this.story === null || this.runtime === null) throw new Error("no version is playing");
    return { story: this.story, runtime: this.runtime };
  }
}

function variantOf(variants: [Variant, Variant], version: VersionNumber): Variant {
  return version === 1 ? variants[0] : variants[1];
}

function isVersionView(view: SessionView): view is ListenView | ChoiceView | TalkView {
  return view.screen === "listen" || view.screen === "choice" || view.screen === "talk";
}
