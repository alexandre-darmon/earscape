/**
 * End-to-end test of a whole Test 1 session in Chromium (PRD 8.1, 14.4, 14.5, 14.8), on the fake
 * render of the reference story. The test build cuts every audio file to about a second
 * (NEXT_PUBLIC_E2E), so both versions play in seconds with the real audio engine and scheduling.
 *
 * What the listener does: headphone check, consent, Version 1 (choice with the key 1, talk scene
 * with taps, success), Q1 (a double tap) and Q2, Version 2 (choice with a tap, three orders,
 * failure), Q1 and Q2, the final questions (double taps on « Continuer »), the email, « Merci ! ».
 * Then the test reads the session back from the server (app/test/[token]/e2e) and checks the
 * events and answers the report will read.
 *
 * Set E2E_SCREENSHOTS to a folder to save one screenshot per screen.
 */

import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { DOUBLE_TAP_MS } from "../components/tap-guard";
import { fr } from "../components/typography";
import { E2E_TOKEN, STORY_ID } from "./settings";

interface StoredEvent {
  type: string;
  variant: "plain" | "rich" | null;
  node: string | null;
  data: Record<string, unknown>;
}

interface Readback {
  session: { ab_order: "plain-rich" | "rich-plain"; headphone_check: string | null; consent_at: string | null; consent_transcripts: boolean };
  events: StoredEvent[];
  surveys: { variant: string | null; question: string; answer: string }[];
  signups: number;
}

/**
 * Before any script of the page: note the ear of each headphone check sound (the input of the
 * channel merger it is connected to), and keep every AudioContext so a test can suspend it as a
 * phone call would. The page itself never says which side plays: that is the test.
 */
async function instrumentAudio(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const state = { sides: [] as string[], contexts: [] as AudioContext[] };
    (window as unknown as { __e2e: typeof state }).__e2e = state;
    const connect = AudioNode.prototype.connect as (this: AudioNode, ...args: unknown[]) => unknown;
    (AudioNode.prototype as unknown as { connect: typeof connect }).connect = function (this: AudioNode, ...args: unknown[]) {
      if (this instanceof AudioBufferSourceNode && args[0] instanceof ChannelMergerNode) {
        state.sides.push(args[2] === 1 ? "right" : "left");
      }
      return connect.apply(this, args);
    };
    const Native = window.AudioContext;
    window.AudioContext = class extends Native {
      constructor(options?: AudioContextOptions) {
        super(options);
        state.contexts.push(this);
      }
    };
  });
}

/** Save a screenshot when E2E_SCREENSHOTS is set (the screens at 390 x 844). */
async function shot(page: Page, name: string): Promise<void> {
  const folder = process.env.E2E_SCREENSHOTS;
  if (folder === undefined || folder === "") return;
  mkdirSync(folder, { recursive: true });
  // Ends the color transitions, so a radio just checked shows as checked.
  await page.screenshot({ path: path.join(folder, `${name}.png`), animations: "disabled" });
}

const button = (page: Page, name: string) => page.getByRole("button", { name: fr(name), exact: true });

/**
 * A person reads a screen before tapping it. Player.tsx ignores a tap on a new screen that comes
 * less than DOUBLE_TAP_MS after the tap that opened it, at the same place (the second tap of a
 * double tap), so after a tap the test waits that long before it taps the next screen.
 */
async function read(page: Page): Promise<void> {
  await page.waitForTimeout(DOUBLE_TAP_MS);
}

/** Start a session and pass the headphone check. Returns the session id and A/B order from /api/session. */
async function startSession(page: Page): Promise<{ sessionId: string; order: string }> {
  await page.goto(`/test/${E2E_TOKEN}`);
  await expect(page.getByRole("heading", { name: "Earscape" })).toBeVisible();
  await expect(page.getByText(/environ \d+ minutes\./)).toBeVisible();
  await shot(page, "01-accueil");

  const started = page.waitForResponse((response) => response.url().endsWith("/api/session"));
  await button(page, "Commencer").click();
  const session = (await (await started).json()) as { session_id: string; ab_order: string };

  await expect(page.getByRole("heading", { name: "Test du casque" })).toBeVisible();
  await shot(page, "02-casque");
  for (const sound of [1, 2]) {
    await expect(page.getByText(`Son ${sound} sur 2`, { exact: true })).toBeVisible();
    // The answers are enabled once the sound has played.
    await expect(button(page, "À gauche")).toBeEnabled();
    const sides = await page.evaluate(() => (window as unknown as { __e2e: { sides: string[] } }).__e2e.sides);
    expect(sides).toHaveLength(sound);
    await button(page, sides.at(-1) === "left" ? "À gauche" : "À droite").click();
  }
  return { sessionId: session.session_id, order: session.ab_order };
}

async function acceptConsent(page: Page): Promise<void> {
  await expect(page.getByRole("heading", { name: "Avant de commencer" })).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(0); // phase 1: no transcript box
  await shot(page, "03-consentement");
  await button(page, "J'accepte").click();
}

/** Tap a talk option once it is enabled (the reply before it has played). */
async function tapOption(page: Page, label: string): Promise<void> {
  const option = button(page, label);
  await expect(option).toBeEnabled();
  await option.click();
}

async function readBack(page: Page, sessionId: string): Promise<Readback> {
  const response = await page.request.get(`/test/${E2E_TOKEN}/e2e?session=${sessionId}`);
  expect(response.status()).toBe(200);
  return (await response.json()) as Readback;
}

const short = (event: StoredEvent): string => [event.type, event.variant ?? "-", event.node ?? "-"].join(" ");

test("a whole Test 1 session reaches the server: events, answers and email", async ({ page }) => {
  const apiStatuses: string[] = [];
  page.on("response", (response) => {
    const url = new URL(response.url());
    if (url.pathname.startsWith("/api/")) apiStatuses.push(`${url.pathname} ${response.status()}`);
  });
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  await instrumentAudio(page);

  const { sessionId, order } = await startSession(page);
  const [first, second] = order.split("-") as ["plain" | "rich", "plain" | "rich"];
  await acceptConsent(page);

  // Version 1: the bridge with the key 1, then the open question and the fitting proposal.
  await expect(page.locator("main").getByText("Version 1", { exact: true }).first()).toBeVisible();
  await shot(page, "04-ecoute");
  await expect(page.getByRole("switch", { name: "Sous-titres" })).toHaveAttribute("aria-checked", "false");
  await expect(page.getByRole("heading", { name: fr("Quel chemin prends-tu ?") })).toBeVisible();
  await shot(page, "05-choix");
  await page.keyboard.press("1");
  await expect(page.getByRole("heading", { name: fr("Convaincre Bastien d'ouvrir la vanne.") })).toBeVisible();
  await expect(button(page, "Lui parler de la lanterne sur le marais")).toBeVisible();
  await shot(page, "06-parole");
  await tapOption(page, "Lui demander ce qui le retient");
  await tapOption(page, "Lui proposer de prévenir Lise avant d'ouvrir");

  await expect(page.getByRole("heading", { name: "Réussite" })).toBeVisible();
  await expect(page.getByText(fr("Une question au bon moment vaut mieux qu'un ordre."), { exact: false })).toBeVisible();
  await shot(page, "07-fin");
  await button(page, "Continuer").click();

  await expect(page.getByRole("heading", { name: fr("Tu as aimé cette version ?") })).toBeVisible();
  await expect(page.getByText("Question 1 sur 2", { exact: true })).toBeVisible();
  await shot(page, "08-question-note");
  await read(page);
  // A double tap: Q2 has its buttons in the same place, but only Q1 is answered (Player.tsx).
  await page.getByRole("button", { name: "4", exact: true }).dblclick();
  await expect(page.getByRole("heading", { name: fr("Pendant l'écoute, tu avais envie de connaître la suite ?") })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: /^5,/ }).click();

  // Version 2: the willows with a tap, then three orders: the turns run out without the need found.
  await expect(page.locator("main").getByText("Version 2", { exact: true }).first()).toBeVisible();
  await button(page, "Le chemin des saules").click();
  await expect(button(page, "Lui dire que Lise est passée chez la mère Joubert")).toBeVisible();
  for (let turn = 0; turn < 3; turn += 1) await tapOption(page, "Lui ordonner d'ouvrir la vanne");
  await expect(page.getByRole("heading", { name: "Échec" })).toBeVisible();
  await button(page, "Continuer").click();

  await expect(page.getByText("Question 1 sur 2", { exact: true })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: /^2$/ }).click();
  await expect(page.getByText("Question 2 sur 2", { exact: true })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "3", exact: true }).click();

  await expect(page.getByRole("heading", { name: fr("Laquelle préfères-tu ?") })).toBeVisible();
  await shot(page, "09-question-preference");
  await read(page);
  await button(page, "Version 2").click();
  await expect(page.getByRole("heading", { name: fr("À quel point ?") })).toBeVisible();
  await read(page);
  await page.getByRole("button", { name: "4", exact: true }).click();
  await expect(button(page, "Passer")).toBeVisible();
  await page.getByLabel(fr("Qu'est-ce qui a fait la différence ?")).fill("Le son de la pluie autour de moi.");
  await shot(page, "10-question-texte");
  await read(page);
  // Double taps on « Continuer »: « Passer » of Q6, then « Non merci » of the email, sit in the same place.
  await button(page, "Continuer").dblclick();
  await expect(page.getByRole("radio", { name: "Chez moi" })).toBeVisible();
  await read(page);
  await page.getByRole("radio", { name: "Chez moi" }).check();
  await page.getByRole("radio", { name: "Casque" }).check();
  await shot(page, "11-question-ecoute");
  await button(page, "Continuer").dblclick();

  await expect(page.getByRole("heading", { name: "Une dernière chose" })).toBeVisible();
  await read(page);
  await page.getByLabel(fr("Ton adresse e-mail")).fill("e2e@example.com");
  await shot(page, "12-merci-email");
  await button(page, "Envoyer").click();
  await expect(page.getByRole("heading", { name: fr("Merci !") })).toBeVisible();
  await shot(page, "13-merci");

  // Read the session back from the server once the last batch of events has arrived.
  await expect
    .poll(async () => (await readBack(page, sessionId)).events.filter((event) => event.type === "version_end").length)
    .toBe(2);
  const stored = await readBack(page, sessionId);

  expect(stored.session).toMatchObject({ ab_order: order, headphone_check: "pass", consent_transcripts: false });
  expect(stored.session.consent_at).not.toBeNull();
  const flow = ["session_start", "headphone_check", "consent", "version_start", "choice_made", "talk_turn", "talk_outcome", "version_end"];
  expect(stored.events.filter((event) => flow.includes(event.type)).map(short)).toEqual([
    "session_start - -",
    "headphone_check - -",
    "consent - -",
    `version_start ${first} -`,
    `choice_made ${first} path`,
    `talk_turn ${first} bastien`,
    `talk_turn ${first} bastien`,
    `talk_outcome ${first} bastien`,
    `version_end ${first} -`,
    `version_start ${second} -`,
    `choice_made ${second} path`,
    `talk_turn ${second} bastien`,
    `talk_turn ${second} bastien`,
    `talk_turn ${second} bastien`,
    `talk_outcome ${second} bastien`,
    `version_end ${second} -`,
  ]);
  const of = (type: string) => stored.events.filter((event) => event.type === type);
  expect(of("choice_made").map((event) => event.data.option)).toEqual([0, 1]);
  expect(of("talk_turn").map((event) => [event.data.mode, event.data.intent])).toEqual([
    ["tap", "open_question"],
    ["tap", "fit_proposal"],
    ["tap", "order"],
    ["tap", "order"],
    ["tap", "order"],
  ]);
  expect(of("talk_outcome").map((event) => event.data.outcome)).toEqual(["success", "failure"]);
  expect(of("version_end").map((event) => event.data.ending)).toEqual(["end-success", "end-failure"]);
  expect(of("segment_start").map(short)).toEqual([
    `segment_start ${first} intro`,
    `segment_start ${first} bridge`,
    `segment_start ${first} lock`,
    `segment_start ${first} end-success`,
    `segment_start ${second} intro`,
    `segment_start ${second} willows`,
    `segment_start ${second} lock`,
    `segment_start ${second} end-failure`,
  ]);

  expect(stored.surveys).toEqual([
    { session_id: sessionId, variant: first, question: "q1", answer: "4" },
    { session_id: sessionId, variant: first, question: "q2", answer: "5" },
    { session_id: sessionId, variant: second, question: "q1", answer: "2" },
    { session_id: sessionId, variant: second, question: "q2", answer: "3" },
    { session_id: sessionId, variant: null, question: "q3", answer: "version_2" },
    { session_id: sessionId, variant: null, question: "q4", answer: "4" },
    { session_id: sessionId, variant: null, question: "q5", answer: "Le son de la pluie autour de moi." },
    { session_id: sessionId, variant: null, question: "q6", answer: JSON.stringify({ place: "chez_moi", device: "casque" }) },
  ]);
  expect(stored.signups).toBe(1);

  // Every file played. A Chromium without AAC support (some open-source builds) skips the .m4a
  // segments with a decode_failed event; the session still goes through, so only that is allowed.
  const aac = await page.evaluate(() => document.createElement("audio").canPlayType('audio/mp4; codecs="mp4a.40.2"') !== "");
  const errors = of("error");
  if (aac) {
    expect(errors).toEqual([]);
  } else {
    test.info().annotations.push({ type: "warning", description: "This Chromium cannot decode AAC: segments were skipped." });
    expect(errors.every((event) => event.data.code === "decode_failed" && String(event.data.message).includes(".m4a"))).toBe(true);
  }
  expect(apiStatuses.filter((status) => !/ 20[14]$/.test(status))).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("pauses with the space bar, shows « Reprendre » after an interruption, and resumes", async ({ page }) => {
  await instrumentAudio(page);
  const { sessionId } = await startSession(page);
  await acceptConsent(page);
  const prompt = page.getByRole("heading", { name: fr("Quel chemin prends-tu ?") });
  await expect(prompt).toBeVisible();

  await page.keyboard.press(" ");
  await expect(page.getByRole("dialog", { name: "En pause" })).toBeVisible();
  await page.keyboard.press(" ");
  await expect(page.getByRole("dialog")).toHaveCount(0);

  // A phone call suspends the audio without the player asking for it.
  await page.evaluate(() => (window as unknown as { __e2e: { contexts: AudioContext[] } }).__e2e.contexts[0]?.suspend());
  const dialog = page.getByRole("dialog", { name: "Lecture interrompue" });
  await expect(dialog).toBeVisible();
  await shot(page, "14-reprendre");
  await expect(button(page, "Le vieux pont de bois")).toHaveCount(0); // the screen under it is inert
  await button(page, "Reprendre").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(prompt).toBeVisible();
  // AudioContext.resume() settles a little after the overlay closes.
  await expect.poll(() => page.evaluate(() => (window as unknown as { __e2e: { contexts: AudioContext[] } }).__e2e.contexts[0]?.state)).toBe("running");

  await page.keyboard.press("2");
  await expect(page.getByRole("heading", { name: fr("Convaincre Bastien d'ouvrir la vanne.") })).toBeVisible();

  await expect
    .poll(async () => {
      const events = (await readBack(page, sessionId)).events;
      return events.filter((event) => event.type === "pause" || event.type === "resume").map((event) => `${event.type} ${String(event.data.reason)}`);
    })
    .toEqual(["pause button", "resume button", "pause interruption", "resume interruption"]);
});

test("ignores the second tap of a double tap on a choice: the next scene does not pause", async ({ page }) => {
  await instrumentAudio(page);
  const { sessionId } = await startSession(page);
  await acceptConsent(page);
  await expect(page.getByRole("heading", { name: fr("Quel chemin prends-tu ?") })).toBeVisible();
  // The first option sits where the large pause button of the next scene appears.
  await button(page, "Le vieux pont de bois").dblclick();
  await expect(page.getByRole("heading", { name: fr("Convaincre Bastien d'ouvrir la vanne.") })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect
    .poll(async () => (await readBack(page, sessionId)).events.filter((event) => event.type === "talk_start").length)
    .toBe(1);
  const events = (await readBack(page, sessionId)).events;
  expect(events.filter((event) => event.type === "choice_made").map((event) => event.data.option)).toEqual([0]);
  expect(events.filter((event) => event.type === "pause")).toEqual([]);
});

test("shows a clear error screen when the story cannot load, and loads it on retry", async ({ page }) => {
  let fail = true;
  await page.route(`**/dev-story/stories/${STORY_ID}/current.json`, (route) => (fail ? route.fulfill({ status: 404, body: "" }) : route.continue()));
  await page.goto(`/test/${E2E_TOKEN}`);
  await expect(page.getByRole("heading", { name: "Histoire indisponible" })).toBeVisible();
  await expect(page.getByRole("status")).toHaveText("Histoire indisponible");
  await shot(page, "15-erreur-chargement");
  fail = false;
  await button(page, "Réessayer").click();
  await expect(button(page, "Commencer")).toBeEnabled();
});

test("answers 404 for an unknown link", async ({ page }) => {
  const response = await page.goto("/test/not-a-token");
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Lien introuvable" })).toBeVisible();
});
