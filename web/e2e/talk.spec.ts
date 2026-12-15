/**
 * End-to-end test of the phase 2 talk scene in Chromium (PRD 8.2, 14.4, 14.6, 15.3): the
 * microphone, the text field and the fallback to the tap options, on the server started with
 * TEST_PHASE=2 (playwright.config.ts, project phase-2).
 *
 * Chromium fakes the microphone (a generated beep, no permission prompt). No transcription or
 * classifier API is called: each test answers /api/talk itself with page.route, after checking
 * what the player sent (the meta, the typed text, the recorded WAV).
 *
 * Set E2E_SCREENSHOTS to a folder to save the phase 2 screens (names start with p2-).
 */

import { expect, test, type Page, type Route } from "@playwright/test";
import { fr } from "../components/typography";
import { readWav } from "../lib/talk/wav";
import { button, instrumentAudio, read, readBack, shot, startSession, tapOption } from "./helpers";
import { STORY_ID } from "./settings";

/** The player gives up on /api/talk after this long (lib/player/session.ts TALK_TIMEOUT_MS). */
const TALK_TIMEOUT_MS = 6_000;
const GOAL = "Convaincre Bastien d'ouvrir la vanne.";

interface TalkCall {
  meta: Record<string, unknown>;
  text: string | null;
  audio: Uint8Array | null;
  route: Route;
}

/**
 * Answer /api/talk from the test. Each call waits in a queue until the test takes it with next(),
 * checks it and answers it (or never does, to test the timeout).
 */
async function interceptTalk(page: Page): Promise<{ next: () => Promise<TalkCall> }> {
  const calls: TalkCall[] = [];
  const takers: ((call: TalkCall) => void)[] = [];
  await page.route("**/api/talk", async (route) => {
    const request = route.request();
    const form = await new Response(new Uint8Array(request.postDataBuffer() ?? []), {
      headers: { "content-type": request.headers()["content-type"] ?? "" },
    }).formData();
    const audio = form.get("audio");
    const text = form.get("text");
    const call: TalkCall = {
      meta: JSON.parse(String(form.get("meta"))) as Record<string, unknown>,
      text: typeof text === "string" ? text : null,
      audio: audio instanceof Blob ? new Uint8Array(await audio.arrayBuffer()) : null,
      route,
    };
    const taker = takers.shift();
    if (taker === undefined) calls.push(call);
    else taker(call);
  });
  return {
    next: () =>
      new Promise<TalkCall>((resolve) => {
        const call = calls.shift();
        if (call === undefined) takers.push(resolve);
        else resolve(call);
      }),
  };
}

/** A classification as /api/talk returns it (lib/server/contract.ts TalkResponse). */
async function answer(call: TalkCall, intent: string, transcript: string): Promise<void> {
  await call.route.fulfill({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify({
      transcript,
      intent,
      confidence: 0.9,
      quote: transcript,
      latency_ms: { stt: call.audio === null ? null : 400, llm: 300, total: call.audio === null ? 300 : 700 },
      fallback: false,
      reason: null,
      guards: [],
    }),
  });
}

/** The header of the recorded file, read field by field (PRD 14.6: 16-bit PCM, 16 kHz, mono). */
function checkWav(bytes: Uint8Array): { seconds: number; peak: number } {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const tag = (at: number) => String.fromCharCode(...bytes.subarray(at, at + 4));
  expect(tag(0)).toBe("RIFF");
  expect(view.getUint32(4, true)).toBe(bytes.length - 8);
  expect(tag(8)).toBe("WAVE");
  expect(tag(12)).toBe("fmt ");
  expect(view.getUint32(16, true)).toBe(16);
  expect(view.getUint16(20, true)).toBe(1); // PCM
  expect(view.getUint16(22, true)).toBe(1); // mono
  expect(view.getUint32(24, true)).toBe(16_000);
  expect(view.getUint32(28, true)).toBe(32_000); // bytes per second
  expect(view.getUint16(32, true)).toBe(2); // bytes per sample
  expect(view.getUint16(34, true)).toBe(16);
  expect(tag(36)).toBe("data");
  expect(view.getUint32(40, true)).toBe(bytes.length - 44);
  // The check of the server accepts it too.
  expect(readWav(bytes)).toMatchObject({ sampleRate: 16_000, channels: 1, bitsPerSample: 16 });
  let peak = 0;
  for (let at = 44; at + 1 < bytes.length; at += 2) peak = Math.max(peak, Math.abs(view.getInt16(at, true)));
  return { seconds: (bytes.length - 44) / 32_000, peak };
}

async function acceptConsent(page: Page, transcripts: boolean): Promise<void> {
  await expect(page.getByRole("heading", { name: "Avant de commencer" })).toBeVisible();
  await expect(page.getByText(fr("ce que tu dis est envoyé à Mistral AI"), { exact: false })).toBeVisible();
  const box = page.getByRole("checkbox", { name: fr("J'accepte que ce que je dis aux personnages soit conservé pour améliorer le jeu") });
  await expect(box).not.toBeChecked(); // unticked by default (PRD 17.4)
  if (transcripts) {
    await box.check();
    await shot(page, "p2-03-consentement");
  }
  await button(page, "J'accepte").click();
}

/** Take the bridge with the key 1 and wait for the talk scene, the microphone ready. */
async function reachTalk(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { name: fr("Quel chemin prends-tu ?") })).toBeVisible();
  await page.keyboard.press("1");
  await expect(page.getByRole("heading", { name: fr(GOAL) })).toBeVisible();
}

const mic = (page: Page) => button(page, "Appuie pour parler");
const status = (page: Page, text: string) => page.locator("main").getByText(fr(text), { exact: true });

test("phase 2: speaks with the microphone, then writes; the replies play and Q8 is asked", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await instrumentAudio(page);
  const talk = await interceptTalk(page);

  const { sessionId } = await startSession(page, "p2-");
  await acceptConsent(page, true);
  await reachTalk(page);

  // Turn 1, by voice: « Appuie pour parler », the timer, « Appuie pour arrêter ».
  await expect(mic(page)).toBeEnabled();
  await expect(status(page, "À toi : parle-lui.")).toBeVisible();
  await expect(page.getByText(fr("20 secondes au plus"), { exact: true })).toBeVisible();
  await expect(button(page, "Écrire plutôt")).toBeVisible();
  await expect(button(page, "Je ne peux pas parler")).toBeVisible();
  await shot(page, "p2-04-parole-micro");
  await mic(page).click();
  const stop = button(page, "Appuie pour arrêter");
  await expect(stop).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("timer")).toHaveAccessibleName(fr("1 seconde sur 20"));
  await shot(page, "p2-05-parole-enregistrement");
  await page.waitForTimeout(500);
  await stop.click();

  // The thinking clip plays at once; the reply waits for the answer of /api/talk.
  await expect(status(page, "Bastien réfléchit…")).toBeVisible();
  const spoken = await talk.next();
  await shot(page, "p2-06-parole-reflexion");
  expect(spoken.text).toBeNull();
  expect(spoken.meta).toMatchObject({ story_id: STORY_ID, node: "bastien", turn: 0, history: [] });
  expect(typeof spoken.meta.flags).toBe("object");
  expect(spoken.audio).not.toBeNull();
  const wav = checkWav(spoken.audio ?? new Uint8Array());
  expect(wav.seconds).toBeGreaterThan(1);
  expect(wav.seconds).toBeLessThan(20);
  // The fake microphone beeps: the file holds sound, not silence.
  expect(wav.peak).toBeGreaterThan(300);
  await answer(spoken, "open_question", "Qu'est-ce qui te retient ?");

  // Turn 2, written: digits and spaces go into the field, not to the shortcuts or the pause.
  await expect(mic(page)).toBeEnabled();
  await read(page);
  await button(page, "Écrire plutôt").click();
  const field = page.getByRole("textbox", { name: fr("Ce que tu dis à Bastien") });
  await expect(field).toBeFocused();
  await expect(status(page, "À toi : écris-lui.")).toBeVisible();
  const words = "On sonne 3 coups de cloche pour prévenir Lise, et après tu ouvres.";
  await page.keyboard.type(words);
  await expect(field).toHaveValue(words);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await shot(page, "p2-07-parole-ecrire");
  await page.keyboard.press("Enter");
  await expect(status(page, "Bastien réfléchit…")).toBeVisible();
  const written = await talk.next();
  expect(written.audio).toBeNull();
  expect(written.text).toBe(words);
  expect(written.meta).toMatchObject({
    story_id: STORY_ID,
    node: "bastien",
    turn: 1,
    history: [{ input: "Qu'est-ce qui te retient ?", reply: "r_reveal" }],
  });
  await answer(written, "fit_proposal", words);

  await expect(page.getByRole("heading", { name: "Réussite" })).toBeVisible();
  await button(page, "Continuer").click();
  await expect(page.getByText("Question 1 sur 2", { exact: true })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "4", exact: true }).click();
  await expect(page.getByText("Question 2 sur 2", { exact: true })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "4", exact: true }).click();

  // Version 2: the microphone again, then « Je ne peux pas parler » and three orders.
  await expect(page.locator("main").getByText("Version 2", { exact: true }).first()).toBeVisible();
  await button(page, "Le chemin des saules").click();
  await expect(mic(page)).toBeEnabled();
  await read(page);
  await button(page, "Je ne peux pas parler").click();
  await expect(button(page, "Lui ordonner d'ouvrir la vanne")).toBeVisible();
  await expect(button(page, "Parler plutôt")).toBeVisible();
  await shot(page, "p2-08-parole-choix");
  for (let turn = 0; turn < 3; turn += 1) await tapOption(page, "Lui ordonner d'ouvrir la vanne");
  await expect(page.getByRole("heading", { name: "Échec" })).toBeVisible();
  await button(page, "Continuer").click();
  await expect(page.getByText("Question 1 sur 2", { exact: true })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: /^2$/ }).click();
  await expect(page.getByText("Question 2 sur 2", { exact: true })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "3", exact: true }).click();

  // The final questions, then Q8 (phase 2 only).
  await expect(page.getByRole("heading", { name: fr("Laquelle préfères-tu ?") })).toBeVisible();
  await read(page);
  await button(page, "Version 1").click();
  await expect(page.getByRole("heading", { name: fr("À quel point ?") })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "3", exact: true }).click();
  await expect(button(page, "Passer")).toBeVisible();
  await read(page);
  await button(page, "Passer").click();
  await expect(page.getByRole("radio", { name: "Chez moi" })).toBeVisible();
  await read(page);
  await page.getByRole("radio", { name: "Chez moi" }).check();
  await page.getByRole("radio", { name: "Casque" }).check();
  await button(page, "Continuer").click();
  await expect(page.getByRole("heading", { name: fr("La réaction de Bastien t'a paru juste ?") })).toBeVisible();
  await shot(page, "p2-09-question-8");
  await read(page);
  await page.getByRole("button", { name: "4", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Une dernière chose" })).toBeVisible();
  await read(page);
  await button(page, "Non merci").click();
  await expect(page.getByRole("heading", { name: fr("Merci !") })).toBeVisible();

  await expect
    .poll(async () => (await readBack(page, sessionId)).events.filter((event) => event.type === "version_end").length)
    .toBe(2);
  const stored = await readBack(page, sessionId);
  expect(stored.session.consent_transcripts).toBe(true);
  const of = (type: string) => stored.events.filter((event) => event.type === type);
  expect(of("talk_turn").map((event) => [event.data.mode, event.data.intent, event.data.else_applied])).toEqual([
    ["voice", "open_question", false],
    ["text", "fit_proposal", false],
    ["tap", "order", false],
    ["tap", "order", false],
    ["tap", "order", false],
  ]);
  const [voiceTurn, textTurn] = of("talk_turn");
  expect(voiceTurn?.data.confidence).toBe(0.9);
  expect(voiceTurn?.data.latency_ms).toEqual(expect.any(Number));
  expect(textTurn?.data.latency_ms).toEqual(expect.any(Number));
  // What the listener said never goes into the events (PRD 17.4: transcripts only with consent, server side).
  expect(JSON.stringify(stored.events)).not.toContain("cloche");
  expect(of("talk_fallback")).toEqual([]);
  expect(of("talk_outcome").map((event) => event.data.outcome)).toEqual(["success", "failure"]);
  expect(stored.surveys.filter((answer) => answer.question === "q8")).toEqual([
    { session_id: sessionId, variant: null, question: "q8", answer: "4" },
  ]);
  expect(pageErrors).toEqual([]);
});

test("phase 2: after 6 s without an answer from /api/talk, the tap options take over this turn", async ({ page }) => {
  await instrumentAudio(page);
  const talk = await interceptTalk(page);
  const { sessionId } = await startSession(page, "p2-");
  await acceptConsent(page, false);
  await reachTalk(page);

  await expect(mic(page)).toBeEnabled();
  await mic(page).click();
  const stop = button(page, "Appuie pour arrêter");
  await expect(stop).toBeVisible();
  await page.waitForTimeout(1_000);
  await stop.click();
  const stoppedAt = Date.now();
  await talk.next(); // never answered

  const notice = page.getByText(fr("Ça n'a pas marché cette fois. Choisis ce que tu lui dis."), { exact: true });
  await expect(notice).toBeVisible({ timeout: TALK_TIMEOUT_MS + 5_000 });
  expect(Date.now() - stoppedAt).toBeGreaterThanOrEqual(TALK_TIMEOUT_MS - 200);
  await expect(button(page, "Lui demander ce qui le retient")).toBeEnabled();
  // This turn has only the tap options: no switch back to the microphone or the field.
  await expect(button(page, "Écrire plutôt")).toHaveCount(0);
  await expect(mic(page)).toHaveCount(0);
  await shot(page, "p2-10-parole-secours");
  await tapOption(page, "Lui demander ce qui le retient");

  // The next turn offers the microphone again.
  await expect(mic(page)).toBeEnabled();
  await expect(notice).toHaveCount(0);

  await expect
    .poll(async () => (await readBack(page, sessionId)).events.filter((event) => event.type === "talk_turn").length)
    .toBe(1);
  const events = (await readBack(page, sessionId)).events;
  const fallbacks = events.filter((event) => event.type === "talk_fallback");
  expect(fallbacks.map((event) => [event.node, event.data.mode, event.data.reason, event.data.turn])).toEqual([["bastien", "voice", "timeout", 0]]);
  expect(Number(fallbacks[0]?.data.latency_ms)).toBeGreaterThanOrEqual(TALK_TIMEOUT_MS);
  const turn = events.find((event) => event.type === "talk_turn");
  expect([turn?.data.mode, turn?.data.intent]).toEqual(["tap", "open_question"]);
});

test("phase 2: a refused microphone leaves the field and the tap options for the rest of the session", async ({ page }) => {
  await instrumentAudio(page);
  await page.addInitScript(() => {
    MediaDevices.prototype.getUserMedia = () => Promise.reject(new DOMException("Permission denied", "NotAllowedError"));
  });
  await interceptTalk(page);
  const { sessionId } = await startSession(page, "p2-");
  await acceptConsent(page, false);
  await reachTalk(page);

  await expect(mic(page)).toBeEnabled();
  await mic(page).click();
  await expect(
    page.getByText(fr("Le micro n'est pas disponible. Tu peux écrire ou choisir ce que tu lui dis."), { exact: true }),
  ).toBeVisible();
  await expect(button(page, "Lui demander ce qui le retient")).toBeEnabled();
  await expect(button(page, "Écrire plutôt")).toBeVisible();
  await expect(button(page, "Parler plutôt")).toHaveCount(0);
  await shot(page, "p2-11-micro-refuse");
  // The options now sit where the microphone button was: a tap right away would count as a double tap.
  await read(page);
  await tapOption(page, "Lui demander ce qui le retient");

  // Next turn: the tap options again, without asking for the microphone.
  await expect(button(page, "Lui proposer de prévenir Lise avant d'ouvrir")).toBeEnabled();
  await expect(mic(page)).toHaveCount(0);
  await expect
    .poll(async () => (await readBack(page, sessionId)).events.filter((event) => event.type === "talk_fallback").map((event) => event.data.reason))
    .toEqual(["mic_denied"]);
});

test("phase 2: the microphone is released after each turn and when the page is hidden", async ({ page }) => {
  await instrumentAudio(page);
  // Keep every microphone track the page opens, to check that each one is stopped.
  await page.addInitScript(() => {
    const tracks: MediaStreamTrack[] = [];
    (window as unknown as { __tracks: MediaStreamTrack[] }).__tracks = tracks;
    const native = MediaDevices.prototype.getUserMedia;
    MediaDevices.prototype.getUserMedia = async function (this: MediaDevices, constraints?: MediaStreamConstraints) {
      const stream = await native.call(this, constraints);
      tracks.push(...stream.getTracks());
      return stream;
    };
  });
  const setHidden = (hidden: boolean) =>
    page.evaluate((value) => {
      Object.defineProperty(document, "visibilityState", { configurable: true, get: () => (value ? "hidden" : "visible") });
      document.dispatchEvent(new Event("visibilitychange"));
    }, hidden);
  const trackStates = () => page.evaluate(() => (window as unknown as { __tracks: MediaStreamTrack[] }).__tracks.map((track) => track.readyState));
  const talk = await interceptTalk(page);
  let calls = 0;
  page.on("request", (request) => {
    if (request.url().endsWith("/api/talk")) calls += 1;
  });
  const { sessionId } = await startSession(page, "p2-");
  await acceptConsent(page, false);
  await reachTalk(page);

  // Hidden while recording: the microphone is released and nothing is sent, even after 20 seconds.
  await expect(mic(page)).toBeEnabled();
  await mic(page).click();
  await expect(button(page, "Appuie pour arrêter")).toBeVisible();
  expect(await trackStates()).toEqual(["live"]);
  await setHidden(true);
  await expect(mic(page)).toBeVisible();
  expect(await trackStates()).toEqual(["ended"]);
  await setHidden(false);
  await page.waitForTimeout(1_000);
  expect(calls).toBe(0);

  // A whole turn: the microphone is released as soon as the listener stops.
  await read(page);
  await mic(page).click();
  const stop = button(page, "Appuie pour arrêter");
  await expect(stop).toBeVisible();
  await page.waitForTimeout(500);
  await stop.click();
  const spoken = await talk.next();
  expect(await trackStates()).toEqual(["ended", "ended"]);
  await answer(spoken, "open_question", "Qu'est-ce qui te retient ?");
  await expect(mic(page)).toBeEnabled();
  expect(calls).toBe(1);

  const events = (await readBack(page, sessionId)).events;
  expect(events.filter((event) => event.type === "talk_fallback")).toEqual([]);
});

test("phase 2: by keyboard, space on « Appuie pour parler » starts the recording and space again stops it", async ({ page }) => {
  await instrumentAudio(page);
  const talk = await interceptTalk(page);
  const { sessionId } = await startSession(page, "p2-");
  await acceptConsent(page, false);
  await reachTalk(page);

  await expect(mic(page)).toBeEnabled();
  await mic(page).focus();
  await page.keyboard.press(" ");
  const stop = button(page, "Appuie pour arrêter");
  await expect(stop).toBeVisible();
  // The button keeps the focus while the microphone opens, so the next key press reaches it.
  await expect(stop).toBeFocused();
  await page.waitForTimeout(800);
  await page.keyboard.press(" ");
  await expect(status(page, "Bastien réfléchit…")).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const spoken = await talk.next();
  expect(spoken.audio).not.toBeNull();
  await answer(spoken, "open_question", "Qu'est-ce qui te retient ?");
  await expect(mic(page)).toBeEnabled();

  const events = (await readBack(page, sessionId)).events;
  expect(events.filter((event) => event.type === "pause")).toEqual([]);
});

test("phase 2: while the microphone permission waits, « Je ne peux pas parler » still shows the tap options", async ({ page }) => {
  await instrumentAudio(page);
  // A permission prompt the listener leaves unanswered: getUserMedia never settles.
  await page.addInitScript(() => {
    MediaDevices.prototype.getUserMedia = () => new Promise<MediaStream>(() => undefined);
  });
  await interceptTalk(page);
  await startSession(page, "p2-");
  await acceptConsent(page, false);
  await reachTalk(page);

  await expect(mic(page)).toBeEnabled();
  await mic(page).click();
  await expect(status(page, "Ouverture du micro…")).toBeVisible();
  await expect(button(page, "Écrire plutôt")).toBeEnabled();
  await expect(button(page, "Je ne peux pas parler")).toBeEnabled();
  await read(page);
  await button(page, "Je ne peux pas parler").click();
  await expect(button(page, "Lui demander ce qui le retient")).toBeEnabled();
  await expect(button(page, "Parler plutôt")).toBeEnabled();
  await expect(status(page, "Ouverture du micro…")).toHaveCount(0);
});
