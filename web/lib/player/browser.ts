/**
 * Wiring of the player in the browser: the real audio engine, API client, event queue and page
 * lifecycle around one PlayerSession. Call it on the client only (in a useEffect), never during
 * server rendering: it reads window, document and navigator.
 *
 *   useEffect(() => {
 *     const player = createBrowserSession({ token, storyBaseUrl, storyId, phase });
 *     setSession(player.session);
 *     return player.dispose;
 *   }, [token, storyBaseUrl, storyId, phase]);
 *   const view = useSyncExternalStore(session.subscribe, () => session.view, () => session.view);
 *
 * The page (a server component) reads STORY_BASE_URL, STORY_ID and TEST_PHASE and passes them in.
 */

import { AudioEngine } from "@/lib/audio/engine";
import type { AbOrder } from "@/lib/server/contract";
import { PlayerApi } from "./api";
import { EventQueue } from "./events";
import { loadStory } from "./load";
import { platformFromUserAgent } from "./platform";
import { PlayerSession } from "./session";
import type { Phase } from "./survey";

export interface BrowserSessionOptions {
  /** The token of the test link. */
  token: string;
  storyBaseUrl: string;
  storyId: string;
  phase: Phase;
  /** Development only, to try both orders (the server ignores it in production). */
  abOrder?: AbOrder;
  /** End-to-end test builds only: cut every audio file to this many seconds (EngineOptions). */
  maxBufferSeconds?: number;
}

export function createBrowserSession(options: BrowserSessionOptions): { session: PlayerSession; dispose: () => void } {
  const audio = new AudioEngine({ maxBufferSeconds: options.maxBufferSeconds });
  const api = new PlayerApi({ token: options.token });
  const events = new EventQueue({ send: (batch) => api.postEvents(batch) });
  const detach = events.attachPageLifecycle(window, document);
  const session = new PlayerSession({
    loadStory: () => loadStory({ baseUrl: options.storyBaseUrl, storyId: options.storyId }),
    audio,
    api,
    events,
    phase: options.phase,
    platform: platformFromUserAgent(navigator.userAgent, navigator.maxTouchPoints),
    abOrder: options.abOrder,
  });
  // Survey answers that the network lost wait in the session: try them once more when the page hides.
  const onHide = (event: Event): void => {
    if (event.type === "pagehide" || document.visibilityState === "hidden") session.sendWaitingAnswers();
  };
  document.addEventListener("visibilitychange", onHide);
  window.addEventListener("pagehide", onHide);
  void session.load();
  return {
    session,
    dispose: () => {
      session.dispose();
      detach();
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", onHide);
      void audio.close();
    },
  };
}
