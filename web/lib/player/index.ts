/**
 * Player core for Test 1 (PRD 14.2 to 14.6, 14.8, 17.6), without the screens.
 *
 *   createBrowserSession()  wires everything in the browser (browser.ts)
 *   PlayerSession           the whole session as one flow; screens read `view` (session.ts)
 *   loadStory()             current.json, manifest, URLs and prefetch lists (load.ts)
 *   HEADPHONE_HELP, question(), EMAIL_QUESTION   French copy that belongs to the flow
 *
 * Sound is in lib/audio/engine.ts, the only module that touches Web Audio.
 */

export { createBrowserSession, type BrowserSessionOptions } from "./browser";
export {
  PlayerSession,
  type SessionView,
  type WelcomeView,
  type HeadphonesView,
  type ConsentView,
  type ListenView,
  type ChoiceView,
  type TalkView,
  type EndingView,
  type QuestionView,
  type ThanksView,
  type ErrorView,
  type VersionScreen,
  type TimedCaption,
  type SpokenCaption,
  type TalkMode,
  type TalkNotice,
  type VoiceState,
  TALK_TIMEOUT_MS,
  RECORDING_DUCK_DB,
  RECORDER_MAX_SECONDS,
  type EmailStatus,
  type WelcomeError,
} from "./session";
export { HEADPHONE_HELP, type HeadphoneMistake, type Side } from "./headphones";
export { EMAIL_QUESTION, question, type Question, type AnswerValue, type Phase } from "./survey";
export { loadStory, StoryLoadError, type LoadedStory } from "./load";
