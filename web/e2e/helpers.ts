/**
 * Helpers shared by the end-to-end tests of phase 1 (session.spec.ts) and phase 2 (talk.spec.ts).
 *
 * Set E2E_SCREENSHOTS to a folder to save one screenshot per screen.
 */

import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, type Page } from "@playwright/test";
import { DOUBLE_TAP_MS } from "../components/tap-guard";
import { fr } from "../components/typography";
import { E2E_TOKEN } from "./settings";

export interface StoredEvent {
  type: string;
  variant: "plain" | "rich" | null;
  node: string | null;
  data: Record<string, unknown>;
}

export interface Readback {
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
export async function instrumentAudio(page: Page): Promise<void> {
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
export async function shot(page: Page, name: string): Promise<void> {
  const folder = process.env.E2E_SCREENSHOTS;
  if (folder === undefined || folder === "") return;
  mkdirSync(folder, { recursive: true });
  // Ends the color transitions, so a radio just checked shows as checked.
  await page.screenshot({ path: path.join(folder, `${name}.png`), animations: "disabled" });
}

export const button = (page: Page, name: string) => page.getByRole("button", { name: fr(name), exact: true });

/**
 * A person reads a screen before tapping it. Player.tsx ignores a tap on a new screen that comes
 * less than DOUBLE_TAP_MS after the tap that opened it, at the same place (the second tap of a
 * double tap), so after a tap the test waits that long before it taps the next screen.
 */
export async function read(page: Page): Promise<void> {
  await page.waitForTimeout(DOUBLE_TAP_MS);
}

/**
 * Start a session and pass the headphone check. Returns the session id and A/B order from
 * /api/session. `prefix` goes before the names of the screenshots.
 */
export async function startSession(page: Page, prefix = ""): Promise<{ sessionId: string; order: string }> {
  await page.goto(`/test/${E2E_TOKEN}`);
  await expect(page.getByRole("heading", { name: "Earscape" })).toBeVisible();
  await expect(page.getByText(/environ \d+ minutes\./)).toBeVisible();
  await shot(page, `${prefix}01-accueil`);

  const started = page.waitForResponse((response) => response.url().endsWith("/api/session"));
  await button(page, "Commencer").click();
  const session = (await (await started).json()) as { session_id: string; ab_order: string };

  await expect(page.getByRole("heading", { name: "Test du casque" })).toBeVisible();
  await shot(page, `${prefix}02-casque`);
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

/** Tap a talk option once it is enabled (the reply before it has played). */
export async function tapOption(page: Page, label: string): Promise<void> {
  const option = button(page, label);
  await expect(option).toBeEnabled();
  await option.click();
}

export async function readBack(page: Page, sessionId: string): Promise<Readback> {
  const response = await page.request.get(`/test/${E2E_TOKEN}/e2e?session=${sessionId}`);
  expect(response.status()).toBe(200);
  return (await response.json()) as Readback;
}

export const short = (event: StoredEvent): string => [event.type, event.variant ?? "-", event.node ?? "-"].join(" ");
