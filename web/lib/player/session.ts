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
 *                   phase 2: microphone, text field or tap options    showTalkInput(panel), startRecording(),
 *                   (view.panel), see "Talk scenes in phase 2" below   stopRecording(), sendText(text), recordingStatus()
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
 *
 * Talk scenes in phase 2 (PRD 8.2, 14.4, 14.6; M5). Each turn offers the microphone (« Appuie
 * pour parler »), « Écrire plutôt » (a text field) and « Je ne peux pas parler » (the tap options);
 * the input the listener picks stays on screen for the next turns of the talk. While the microphone
 * records, the loop is 6 dB lower; a second tap or 20 seconds stop it, and a pause, an interruption
 * or the page being hidden drops the recording (pageHidden). When the listener stops
 * speaking or sends text, the thinking clip plays at once and the input goes to /api/talk with the
 * talk's state (meta: story, node, turn, flags, history); the reply plays as soon as the answer
 * comes back, through the same StoryRuntime.talkInput as a tap. When the call fails, answers
 * `fallback`, or takes more than 6 seconds, the tap options replace the input for this turn and a
 * talk_fallback event says why. A microphone that is refused or missing is remembered for the
 * session: the talk screens then offer text and taps only. Phase 1 offers the tap options only.
 */

import type { AudioPort, EngineEvent, SegmentProgress } from "@/lib/audio/engine";
import { RECORDER_MAX_SECONDS, RecorderError, type RecorderPort } from "@/lib/audio/recorder";
import {
  parseSignupBody,
  TALK_MAX_HISTORY,
  TALK_MAX_HISTORY_INPUT_CHARS,
  TALK_MAX_TEXT_CHARS,
  variantsOf,
  type AbOrder,
  type EventType,
  type Platform,
  type Preference,
  type SurveyQuestion,
  type TalkHistoryItem,
  type TalkMeta,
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
import { NOT_UNDERSTOOD } from "@/lib/runtime/talk";
import { AnswerOutbox } from "./answers";
import type { SessionApi, TalkCallResult, TalkInput } from "./api";
import { PausableTimer, sleep, systemClock, type Clock } from "./clock";
import type { EventSink } from "./events";
import { HeadphoneCheck, type HeadphoneMistake, type Side } from "./headphones";
import { sessionMinutes } from "./duration";
import { nextNodeAfterScene, nodeOf, variantRef, type LoadedStory } from "./load";
import { answerFor, finalQuestions, question, VERSION_QUESTIONS, type AnswerValue, type Phase, type Question } from "./survey";

export type VersionNumber = 1 | 2;
/** Talk input modes. Phase 1 (Test 1) offers tap only; phase 2 (Test 2) adds voice and text. */
export type TalkMode = "tap" | "voice" | "text";
/**
 * The microphone button in phase 2: idle (« Appuie pour parler »), starting (the browser opens the
 * microphone, maybe asking for permission), recording (« Appuie pour arrêter », timer and level).
 */
export type VoiceState = "idle" | "starting" | "recording";
/**
 * Why the tap options replaced the voice or text input:
 *   fallback     the server failed, answered `fallback`, or took more than 6 seconds (this turn only)
 *   mic_blocked  the microphone was refused or is missing (for the rest of the session)
 */
export type TalkNotice = "fallback" | "mic_blocked";

/** PRD 14.6: without an answer after this long, the tap options replace the voice or text input. */
export const TALK_TIMEOUT_MS = 6000;
/** PRD 14.3: the loop is this much lower while the microphone records. */
export const RECORDING_DUCK_DB = -6;
export { RECORDER_MAX_SECONDS };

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
  /** A reply is playing or about to, or the server is mapping the input: inputs are shown but disabled. */
  waiting: boolean;
  /** Inputs this talk offers: ["tap"] in phase 1; voice, text and tap in phase 2 (no voice without a microphone). */
  modes: TalkMode[];
  /** The input on screen: the microphone ("voice"), the text field ("text") or the options ("tap"). */
  panel: TalkMode;
  voice: VoiceState;
  /** The input was sent: the thinking clip plays while the server answers. */
  thinking: boolean;
  /** Why the tap options are on screen instead of the voice or text input, or null. */
  notice: TalkNotice | null;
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

/** Extra data of a talk input, for the talk_turn event and the history sent to /api/talk. */
export interface TalkInputDetails {
  /** Index of the tap option. */
  option?: number;
  /** Classifier confidence (M5). */
  confidence?: number | null;
  /** End of speech (or of the text) to reply start (M5). */
  latencyMs?: number | null;
  /** What the listener said or typed (the server's transcript), or the label of the tap option. Never logged. */
  input?: string;
  /** Why the server answered not_understood (too_short, stt_failed), for the talk_turn event. */
  reason?: string | null;
}

export interface SessionOptions {
  loadStory: () => Promise<LoadedStory>;
  audio: AudioPort;
  api: SessionApi;
  events: EventSink;
  /** TEST_PHASE: 2 adds the transcript consent box, voice and text in talk scenes, and Q8. */
  phase: Phase;
  /** Phase 2: the microphone recorder (lib/audio/recorder.ts). Without it, talk scenes offer text and taps. */
  recorder?: RecorderPort;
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
  /** Phase 2: the microphone was refused or is missing, for the rest of the session. */
  private micBlocked = false;
  /** Phase 2: the input the listener picked in this talk, shown again at the next turns. */
  private talkPanel: TalkMode = "tap";
  /** Inputs of the current talk and the replies they got: the history sent to /api/talk. */
  private talkHistory: TalkHistoryItem[] = [];
  /** Bumped by each recording or talk call and when one is dropped: a late result is ignored. */
  private talkCall = 0;
  private talkAbort: AbortController | null = null;
  private recordTimer: unknown = null;
  private recordStartedAt = 0;
  private recordLevel = 0;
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
    if (view.screen !== "talk" || view.panel !== "tap") return false;
    const option = view.options.find((candidate) => candidate.index === index);
    if (option === undefined) return false;
    return this.talkInput(option.intent, "tap", { option: index, input: option.label });
  }

  /**
   * One input in the talk scene: an intent id, "off_topic" or "not_understood". Tap options call
   * it with source "tap"; answers of /api/talk go through the same path with "voice" or "text".
   */
  talkInput(intent: string, source: InputSource, details: TalkInputDetails = {}): boolean {
    const view = this.current;
    if (view.screen !== "talk" || view.waiting || view.voice !== "idle" || this.paused || this.runtime === null) return false;
    return this.applyTalkInput(intent, source, details);
  }

  /**
   * Phase 2: « Écrire plutôt » ("text"), « Je ne peux pas parler » ("tap") or « Parler plutôt »
   * ("voice"). The choice stays for the next turns of this talk. Not while the microphone records,
   * nor during a turn whose input failed (its tap options stay). While the microphone is still
   * opening (a permission prompt left unanswered, for example), switching drops it.
   */
  showTalkInput(panel: TalkMode): boolean {
    const view = this.current;
    if (view.screen !== "talk" || !view.modes.includes(panel) || view.voice === "recording" || view.thinking) return false;
    if (view.notice === "fallback") return false;
    this.talkPanel = panel;
    this.setView({ ...this.withoutRecording(view), panel, notice: null });
    return true;
  }

  /**
   * « Appuie pour parler » (phase 2). Call it synchronously in the tap: the recorder opens the
   * microphone and starts its audio there (Safari). While it records, the loop is 6 dB lower; a
   * second tap (stopRecording) or 20 seconds end it. A refused or missing microphone shows the tap
   * options, and voice is not offered again in this session.
   */
  startRecording(): boolean {
    const view = this.current;
    const recorder = this.options.recorder;
    if (view.screen !== "talk" || view.panel !== "voice" || view.voice !== "idle" || view.waiting || this.paused) return false;
    if (recorder === undefined || !view.modes.includes("voice")) return false;
    this.cancelTimer(); // no idle line while the listener speaks
    const call = ++this.talkCall;
    this.recordLevel = 0;
    this.setView({ ...view, voice: "starting", notice: null });
    recorder.start((level) => (this.recordLevel = level)).then(
      () => this.recordingStarted(call),
      (error: unknown) => this.recordingFailed(call, error),
    );
    return true;
  }

  /**
   * Second tap on the microphone, or the 20 second limit: the thinking clip plays at once, and
   * what was said goes to /api/talk. The reply plays when the answer comes back.
   */
  stopRecording(): boolean {
    const view = this.current;
    const recorder = this.options.recorder;
    if (view.screen !== "talk" || view.voice !== "recording" || recorder === undefined) return false;
    const endedAt = this.clock.now();
    this.clearRecordTimer();
    this.audio.duckLoop(0);
    const call = ++this.talkCall;
    this.setView({ ...view, voice: "idle", waiting: true, thinking: true, notice: null });
    void this.playClip(view.node, "thinking", this.epoch);
    const input = recorder.stop().then((recording): TalkInput => ({ audio: recording.wav }));
    void this.sendTalk(call, "voice", input, endedAt);
    return true;
  }

  /** « Envoyer » or Enter in the text field (phase 2). Blank text is ignored. */
  sendText(text: string): boolean {
    const view = this.current;
    const typed = text.trim().slice(0, TALK_MAX_TEXT_CHARS);
    if (view.screen !== "talk" || view.panel !== "text" || view.waiting || view.voice !== "idle" || this.paused || typed === "") return false;
    this.cancelTimer();
    const call = ++this.talkCall;
    this.setView({ ...view, waiting: true, thinking: true, notice: null });
    void this.playClip(view.node, "thinking", this.epoch);
    void this.sendTalk(call, "text", Promise.resolve({ text: typed }), this.clock.now());
    return true;
  }

  /** While the microphone records: seconds so far, the limit, and the input level (0 to 1). Null otherwise. */
  recordingStatus(): { seconds: number; maxSeconds: number; level: number } | null {
    const view = this.current;
    if (view.screen !== "talk" || view.voice !== "recording") return null;
    const seconds = Math.min(RECORDER_MAX_SECONDS, Math.max(0, (this.clock.now() - this.recordStartedAt) / 1000));
    return { seconds, maxSeconds: RECORDER_MAX_SECONDS, level: this.recordLevel };
  }

  /** Pause button, space bar. Only inside a version. */
  async pause(): Promise<void> {
    const view = this.current;
    if (!isVersionView(view) || this.paused) return;
    this.paused = true;
    this.timer?.pause();
    this.setView({ ...this.withoutRecording(view), paused: true });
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

  /**
   * The page is hidden (another tab or app, the screen locked) or closed: an open or opening
   * microphone is released and the loop comes back up, so nothing records in the background and
   * no recording is sent by the 20 second limit. A talk call already sent goes on. Survey answers
   * that still wait are sent (sendWaitingAnswers).
   */
  pageHidden(): void {
    const view = this.current;
    if (view.screen === "talk" && view.voice !== "idle") this.setView(this.withoutRecording(view));
    this.sendWaitingAnswers();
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
    if (view.screen === "talk" && view.panel === "tap") {
      const option = view.options[position];
      return option !== undefined && this.tapOption(option.index);
    }
    return false;
  }

  /** Stop everything: the page is closing or the component unmounts. */
  dispose(): void {
    this.epoch += 1;
    this.cancelTimer();
    this.dropTalkInput();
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
    const recorder = this.options.recorder;
    if (this.options.phase === 2 && recorder !== undefined && !recorder.supported && !this.micBlocked) {
      // This browser cannot record (old Safari, page not on https): say so once, for the report.
      this.micBlocked = true;
      this.logVersion("talk_fallback", node, { mode: "voice", reason: "mic_unavailable", turn: 0 });
    }
    const modes = this.talkModes();
    this.talkPanel = modes[0] as TalkMode;
    this.talkHistory = [];
    this.setView({
      ...this.versionScreen(node),
      screen: "talk",
      character: this.displayName(talk.character),
      goal: talk.goal,
      options: [],
      waiting: true,
      modes,
      panel: this.talkPanel,
      voice: "idle",
      thinking: false,
      notice: null,
    });
    this.logVersion("talk_start", node);
    this.audio.prefetch(story.upcoming(node, runtime.variant));
  }

  /** Phase 1: tap only. Phase 2: voice first, then text and tap; no voice without a microphone. */
  private talkModes(): TalkMode[] {
    if (this.options.phase !== 2) return ["tap"];
    const recorder = this.options.recorder;
    return recorder !== undefined && recorder.supported && !this.micBlocked ? ["voice", "text", "tap"] : ["tap", "text"];
  }

  private showTapOptions(node: string, options: VisibleTapOption[], epoch: number): void {
    const view = this.current;
    if (view.screen !== "talk" || view.node !== node) return;
    // A new turn: back to the input the listener picked, and no notice of the turn before.
    this.setView({ ...view, options, waiting: false, thinking: false, voice: "idle", panel: this.talkPanel, notice: null });
    this.startIdleWait(node, epoch);
  }

  private startIdleWait(node: string, epoch: number): void {
    const talk = nodeOf(this.required().story.manifest, node) as TalkNode;
    if (talk.idle !== null) this.startWait(talk.idle.after, epoch);
  }

  /** The input of a tap, or the answer of /api/talk: the runtime gives the reply and what follows. */
  private applyTalkInput(intent: string, source: InputSource, details: TalkInputDetails): boolean {
    const view = this.current;
    const runtime = this.runtime;
    if (view.screen !== "talk" || runtime === null) return false;
    let actions: Action[];
    try {
      actions = runtime.talkInput(intent, source);
    } catch (error) {
      console.error(error);
      return false;
    }
    this.cancelTimer();
    this.setView({ ...view, waiting: true, thinking: false, notice: null });
    const step = runtime.lastTalkStep;
    if (step !== null) {
      // Never what the listener said or typed: only the server keeps that, with consent (PRD 17.4).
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
      if (details.reason !== undefined && details.reason !== null) data.reason = details.reason;
      this.logVersion("talk_turn", view.node, data);
      if (step.ended && step.outcome !== null) this.logVersion("talk_outcome", view.node, { outcome: step.outcome, turns: step.turn });
      // The built-in not_understood line goes in as "not_understood", unless the talk has a reply of
      // that name: the server would read it as that reply (replyText), so the line is left out.
      const talk = nodeOf(this.required().story.manifest, view.node) as TalkNode;
      const ambiguous = step.intent === NOT_UNDERSTOOD && Object.hasOwn(talk.replies, NOT_UNDERSTOOD);
      if (!ambiguous) this.talkHistory.push({ input: (details.input ?? "").slice(0, TALK_MAX_HISTORY_INPUT_CHARS), reply: step.reply });
    }
    void this.run(actions, this.epoch);
    return true;
  }

  private recordingStarted(call: number): void {
    const view = this.current;
    if (call !== this.talkCall || view.screen !== "talk" || view.voice !== "starting") {
      this.options.recorder?.cancel();
      return;
    }
    this.audio.duckLoop(RECORDING_DUCK_DB);
    this.recordStartedAt = this.clock.now();
    this.recordTimer = this.clock.setTimeout(() => {
      this.recordTimer = null;
      this.stopRecording();
    }, RECORDER_MAX_SECONDS * 1000);
    this.setView({ ...view, voice: "recording" });
  }

  private recordingFailed(call: number, error: unknown): void {
    const view = this.current;
    const code = error instanceof RecorderError ? error.code : "failed";
    if (call !== this.talkCall || code === "cancelled" || view.screen !== "talk") return;
    if (code !== "failed") console.warn(`microphone: ${code}`);
    else console.error(error);
    const turn = this.runtime?.snapshot().turn ?? 0;
    if (code === "denied" || code === "unavailable") {
      this.micBlocked = true;
      this.talkPanel = "tap";
      this.logVersion("talk_fallback", view.node, { mode: "voice", reason: code === "denied" ? "mic_denied" : "mic_unavailable", turn });
      this.setView({ ...view, voice: "idle", modes: this.talkModes(), panel: "tap", notice: "mic_blocked" });
    } else {
      this.logVersion("talk_fallback", view.node, { mode: "voice", reason: "mic_failed", turn });
      this.setView({ ...view, voice: "idle", panel: "tap", notice: "fallback" });
    }
    this.startIdleWait(view.node, this.epoch);
  }

  /**
   * Send one voice or text input to /api/talk and act on the answer. The 6 second limit runs from
   * the end of the input; after it, the call is aborted and a late answer is ignored.
   */
  private async sendTalk(call: number, mode: "voice" | "text", input: Promise<TalkInput>, endedAt: number): Promise<void> {
    const { story, runtime } = this.required();
    const epoch = this.epoch;
    const snapshot = runtime.snapshot();
    const node = snapshot.node;
    const meta: TalkMeta = {
      story_id: story.manifest.story.id,
      node,
      turn: snapshot.turn,
      flags: snapshot.flags,
      history: this.talkHistory.slice(-TALK_MAX_HISTORY),
    };
    const controller = new AbortController();
    this.talkAbort = controller;
    let timer: unknown = null;
    const timeout = new Promise<"timeout">((resolve) => {
      timer = this.clock.setTimeout(() => resolve("timeout"), TALK_TIMEOUT_MS);
    });
    const answer = (async (): Promise<TalkCallResult | "recorder_failed"> => {
      let body: TalkInput;
      try {
        body = await input;
      } catch (error) {
        console.error(error);
        return "recorder_failed";
      }
      return this.api.talk(meta, body, controller.signal);
    })();
    const result = await Promise.race([answer, timeout]);
    this.clock.clearTimeout(timer);
    if (result === "timeout") controller.abort();
    if (this.talkAbort === controller) this.talkAbort = null;

    const view = this.current;
    if (epoch !== this.epoch || call !== this.talkCall || view.screen !== "talk" || view.node !== node) return;
    const latencyMs = Math.max(0, Math.round(this.clock.now() - endedAt));
    if (result === "timeout" || result === "recorder_failed") {
      this.talkFallback(mode, result, null, latencyMs);
    } else if (!result.ok) {
      this.talkFallback(mode, result.reason, result.status, latencyMs);
    } else if (result.response.fallback || result.response.intent === null) {
      this.talkFallback(mode, result.response.reason ?? "fallback", 200, latencyMs);
    } else {
      const { intent, confidence, transcript, reason } = result.response;
      const applied = this.applyTalkInput(intent, mode, { confidence, latencyMs, input: transcript, reason });
      if (!applied) this.talkFallback(mode, "bad_answer", 200, latencyMs);
    }
  }

  /** PRD 14.6: the tap options replace the voice or text input for this turn. */
  private talkFallback(mode: "voice" | "text", reason: string, status: number | null, latencyMs: number | null): void {
    const view = this.current;
    if (view.screen !== "talk") return;
    const data: Record<string, unknown> = { mode, reason, turn: this.runtime?.snapshot().turn ?? 0, latency_ms: latencyMs };
    if (status !== null) data.status = status;
    this.logVersion("talk_fallback", view.node, data);
    this.setView({ ...view, waiting: false, thinking: false, voice: "idle", panel: "tap", notice: "fallback" });
    this.startIdleWait(view.node, this.epoch);
  }

  private clearRecordTimer(): void {
    if (this.recordTimer !== null) this.clock.clearTimeout(this.recordTimer);
    this.recordTimer = null;
  }

  /** Release the microphone and forget a talk call in progress (end of a version, dispose). */
  private dropTalkInput(): void {
    this.talkCall += 1;
    this.clearRecordTimer();
    this.options.recorder?.cancel();
    this.talkAbort?.abort();
    this.talkAbort = null;
  }

  /**
   * A pause, an interruption, the page being hidden or a switch of input while the microphone is
   * open (or opening) drops the recording: the microphone is released and the loop comes back up.
   * The listener speaks again after « Reprendre ». The talk waits for an input again, so the idle
   * line (stopped by startRecording) waits again too; a pause holds its timer.
   */
  private withoutRecording<V extends SessionView>(view: V): V {
    if (view.screen !== "talk" || (view as TalkView).voice === "idle") return view;
    this.talkCall += 1;
    this.clearRecordTimer();
    this.options.recorder?.cancel();
    this.audio.duckLoop(0);
    this.startIdleWait(view.node, this.epoch);
    return { ...view, voice: "idle" };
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
    this.dropTalkInput();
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
      this.setView({ ...this.withoutRecording(view), paused: true, interrupted: true });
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
    this.dropTalkInput();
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
