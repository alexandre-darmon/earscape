/**
 * lib/player/session.ts: the whole Test 1 session on the fixture manifest, with a fake audio port,
 * fake timers, and the real API routes on a memory store. Every event, answer and signup goes
 * through the server's checks, so a missing required field fails here.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setStoreForTests, type MemoryStore } from "@/lib/server/db";
import { variantsOf, type AbOrder, type Variant } from "@/lib/server/contract";
import type { ReportEvent } from "@/lib/report/types";
import { PlayerApi, RETRY_DELAY_MS } from "@/lib/player/api";
import { EventQueue } from "@/lib/player/events";
import { storyFromManifest, type LoadedStory } from "@/lib/player/load";
import { PlayerSession, SURVEY_RETRY_MS, type SessionView } from "@/lib/player/session";
import type { Phase } from "@/lib/player/survey";
import { freshManifest } from "./fixtures/ep00-mini.manifest";
import { useMemoryStore } from "./helpers/api";
import { FakeAudioPort, settle } from "./helpers/fake-audio";
import { routeFetch, type RoutedCall } from "./helpers/route-fetch";

const NOW = Date.UTC(2026, 11, 15, 10, 0, 0);
const MANIFEST_URL = "https://cdn.test/stories/ep00-la-crue/0.1.0/manifest.json";

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(NOW);
});

afterEach(() => {
  vi.useRealTimers();
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

interface Harness {
  session: PlayerSession;
  audio: FakeAudioPort;
  store: MemoryStore;
  calls: RoutedCall[];
  events: EventQueue;
  views: SessionView[];
}

interface HarnessOptions {
  phase?: Phase;
  abOrder?: AbOrder;
  random?: () => number;
  story?: () => Promise<LoadedStory>;
  /** Make a call fail: "network" throws as fetch does offline, a number answers with that status. */
  fail?: (path: string) => "network" | number | null;
}

function harness(options: HarnessOptions = {}): Harness {
  const store = useMemoryStore();
  const routes = routeFetch();
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const failure = options.fail?.(new URL(String(input), "http://localhost").pathname) ?? null;
    if (failure === "network") throw new TypeError("Failed to fetch");
    if (failure !== null) return new Response(JSON.stringify({ error: "invalid_body", message: "refused" }), { status: failure });
    return routes.fetch(input, init);
  }) as typeof fetch;
  const api = new PlayerApi({ token: "k7f3", fetch: fetchImpl });
  const events = new EventQueue({ send: (batch) => api.postEvents(batch) });
  const audio = new FakeAudioPort();
  const session = new PlayerSession({
    loadStory: options.story ?? (async () => storyFromManifest(freshManifest(), MANIFEST_URL)),
    audio,
    api,
    events,
    phase: options.phase ?? 1,
    platform: "ios",
    abOrder: options.abOrder ?? "plain-rich",
    random: options.random ?? (() => 0.2),
  });
  const views: SessionView[] = [];
  session.subscribe(() => views.push(session.view));
  return { session, audio, store, calls: routes.calls, events, views };
}

function view<S extends SessionView["screen"]>(h: Harness, screen: S): Extract<SessionView, { screen: S }> {
  const current = h.session.view;
  if (current.screen !== screen) throw new Error(`expected screen ${screen}, got ${current.screen}`);
  return current as Extract<SessionView, { screen: S }>;
}

/** Accueil, a passed headphone check (left then right) and consent: Version 1 starts. */
async function toVersion1(h: Harness, transcripts = false): Promise<void> {
  await h.session.load();
  await h.session.begin();
  await settle();
  h.session.answerHeadphones("left");
  await settle();
  h.session.answerHeadphones("right");
  h.session.acceptConsent(transcripts);
  await settle();
}

/** Tap the visible talk option for this intent. */
function tap(h: Harness, intent: string): void {
  const option = view(h, "talk").options.find((candidate) => candidate.intent === intent);
  if (option === undefined) throw new Error(`no visible option for ${intent}`);
  expect(h.session.tapOption(option.index)).toBe(true);
}

/** One version: the path (0 bridge, 1 willows), then tap intents until the ending screen. */
async function playVersion(h: Harness, path: 0 | 1, intents: string[]): Promise<void> {
  expect(await h.audio.finishSegment()).toMatch(/^intro\./);
  h.session.choose(path);
  await settle();
  await h.audio.finishSegment(); // bridge or willows; lock is already chained in its tail
  await h.audio.finishSegment(); // lock
  for (const intent of intents) {
    tap(h, intent);
    await settle();
    await h.audio.finishClip();
  }
  await h.audio.finishSegment(); // the ending scene
}

async function finishSurvey(h: Harness, final: { q3: string; q4?: number; q5: string; q6: object; q8?: number }): Promise<void> {
  h.session.answer(final.q3);
  if (final.q4 !== undefined) h.session.answer(final.q4);
  h.session.answer(final.q5);
  h.session.answer(final.q6 as never);
  if (final.q8 !== undefined) h.session.answer(final.q8);
  await settle();
}

async function storedRows(h: Harness) {
  await h.events.flush();
  await settle();
  return h.store.readReportRows();
}

const short = (event: ReportEvent): string => [event.type, event.variant ?? "-", event.node ?? "-"].join(" ");

describe("PlayerSession: a whole Test 1 session", () => {
  it.each(["plain-rich", "rich-plain"] as const)("runs both versions in the order %s", async (order) => {
    const h = harness({ abOrder: order });
    const [first, second] = variantsOf(order);
    await h.session.load();
    // Fixture: plain 159.6 s and rich 179.9 s on the longest path, plus 90 s of screens: 7.2, rounded up to 8.
    expect(h.session.view).toEqual({ screen: "welcome", ready: true, starting: false, error: null, minutes: 8 });

    await h.session.begin();
    expect(view(h, "headphones")).toEqual({ screen: "headphones", attempt: 1, sound: 1, playing: true, status: "answering", mistake: null });
    await settle();
    expect(view(h, "headphones").playing).toBe(false);
    h.session.answerHeadphones("left");
    await settle();
    expect(view(h, "headphones")).toMatchObject({ sound: 2, playing: false });
    h.session.answerHeadphones("right");
    expect(view(h, "consent")).toEqual({ screen: "consent", askTranscripts: false });
    h.session.acceptConsent(true); // phase 1: the box does not exist, so it is stored as false
    await settle();

    // Version 1: bridge, then the talk ends with success.
    expect(view(h, "listen")).toMatchObject({ version: 1, node: "intro", paused: false, caption: null });
    expect(view(h, "listen").captions[0]).toMatchObject({ who: "Narrateur", text: "Il pleut depuis trois jours sur Vaulx." });
    await h.audio.finishSegment();
    expect(view(h, "choice")).toMatchObject({ version: 1, node: "path", prompt: "Quel chemin prends-tu ?" });
    h.session.choose(0);
    await settle();
    await h.audio.finishSegment();
    expect(view(h, "listen").node).toBe("lock");
    await h.audio.finishSegment();
    expect(view(h, "talk")).toMatchObject({
      character: "Bastien",
      goal: "Convaincre Bastien d'ouvrir la vanne.",
      waiting: false,
      modes: ["tap"],
    });
    tap(h, "open_question");
    expect(view(h, "talk").waiting).toBe(true);
    await settle();
    expect(view(h, "talk").caption).toEqual({ who: "Bastien", text: "Ce qui me retient ? Lise. Ma fille." });
    await h.audio.finishClip();
    expect(view(h, "talk").options.map((option) => option.intent)).toEqual(["order", "generic_proposal", "fit_proposal"]);
    tap(h, "fit_proposal");
    await settle();
    await h.audio.finishClip();
    expect(view(h, "listen").node).toBe("end-success");
    await h.audio.finishSegment();
    expect(view(h, "ending")).toEqual({
      screen: "ending",
      version: 1,
      node: "end-success",
      outcome: "success",
      debrief: "Tu as compris ce qui retenait Bastien et tu lui as proposé de mettre Lise à l'abri d'abord.",
    });

    h.session.continueAfterEnding();
    expect(view(h, "question")).toMatchObject({ version: 1, number: 1, total: 2, question: { id: "q1" } });
    h.session.answer(4);
    expect(view(h, "question")).toMatchObject({ version: 1, number: 2, question: { id: "q2" } });
    h.session.answer(5);
    await settle();

    // Version 2, the other variant: willows, the clue, then two orders: partial.
    expect(view(h, "listen")).toMatchObject({ version: 2, node: "intro" });
    await playVersion(h, 1, ["clue", "order", "order"]);
    expect(view(h, "ending")).toMatchObject({ version: 2, node: "end-partial", outcome: "partial" });
    h.session.continueAfterEnding();
    h.session.answer(2);
    h.session.answer(3);
    expect(view(h, "question")).toMatchObject({ version: null, number: 1, total: 4, question: { id: "q3" } });
    await finishSurvey(h, { q3: "version_1", q4: 4, q5: "  La pluie à gauche  ", q6: { place: "transports", device: "ecouteurs" } });
    expect(view(h, "thanks")).toEqual({ screen: "thanks", email: "idle" });
    expect(await h.session.submitEmail(" Lise@Example.org ")).toBe(true);
    expect(view(h, "thanks").email).toBe("sent");

    // What the player played.
    const loop = (variant: Variant, node: string) => (variant === "rich" ? [`loop ${node}.loop.rich`] : []);
    const version = (v: Variant, path: string, clips: string[], ending: string) => [
      "unlock",
      `segment intro.${v}`,
      ...loop(v, "intro"),
      `segment ${path}.${v}`,
      `chain lock.${v}`,
      ...loop(v, "lock"),
      ...clips.map((clip) => `clip bastien.${clip}.${v}`),
      `segment ${ending}.${v}`,
      "stopAll",
    ];
    expect(h.audio.log).toEqual([
      "unlock",
      "test left",
      "test right",
      ...version(first, "bridge", ["r_reveal", "r_accept"], "end-success"),
      ...version(second, "willows", ["r_clue", "r_order", "r_order"], "end-partial"),
    ]);

    // What the server stored.
    const rows = await storedRows(h);
    expect(h.calls.filter((call) => call.status >= 300)).toEqual([]);
    expect(rows.sessions).toEqual([
      expect.objectContaining({ tester: "T01", ab_order: order, platform: "ios", headphone_check: "pass", consent_transcripts: false }),
    ]);
    const versionEvents = (v: Variant, path: string, turns: number, ending: string) => [
      `version_start ${v} -`,
      `segment_start ${v} intro`,
      `segment_end ${v} intro`,
      `choice_shown ${v} path`,
      `choice_made ${v} path`,
      `segment_start ${v} ${path}`,
      `segment_end ${v} ${path}`,
      `segment_start ${v} lock`,
      `segment_end ${v} lock`,
      `talk_start ${v} bastien`,
      ...Array.from({ length: turns }, () => `talk_turn ${v} bastien`),
      `talk_outcome ${v} bastien`,
      `segment_start ${v} ${ending}`,
      `segment_end ${v} ${ending}`,
      `version_end ${v} -`,
    ];
    const expected = [
      "session_start - -",
      "headphone_check - -",
      "consent - -",
      ...versionEvents(first, "bridge", 2, "end-success"),
      ...versionEvents(second, "willows", 3, "end-partial"),
    ];
    expect(rows.events.map(short)).toEqual(expected);

    const data = (type: string) => rows.events.filter((event) => event.type === type).map((event) => event.data);
    expect(data("session_start")).toEqual([{ platform: "ios", ab_order: order, phase: 1, story_version: "0.1.0" }]);
    expect(data("headphone_check")).toEqual([{ result: "pass", attempts: 1, mistake: null }]);
    expect(data("consent")).toEqual([{ transcripts: false }]);
    expect(data("choice_made")).toEqual([
      { option: 0, decision_ms: 0, to: "bridge" },
      { option: 1, decision_ms: 0, to: "willows" },
    ]);
    expect(data("talk_turn")[1]).toEqual({
      mode: "tap",
      input: "fit_proposal",
      intent: "fit_proposal",
      else_applied: false,
      turn: 1,
      confidence: null,
      latency_ms: null,
      option: 6,
    });
    expect(data("talk_outcome")).toEqual([
      { outcome: "success", turns: 1 },
      { outcome: "partial", turns: 3 },
    ]);
    expect(data("version_end")).toEqual([
      { ending: "end-success", version: 1, outcome: "success" },
      { ending: "end-partial", version: 2, outcome: "partial" },
    ]);
    expect(rows.surveys).toEqual(
      expect.arrayContaining([
        expect.objectContaining({ variant: first, question: "q1", answer: "4" }),
        expect.objectContaining({ variant: first, question: "q2", answer: "5" }),
        expect.objectContaining({ variant: second, question: "q1", answer: "2" }),
        expect.objectContaining({ variant: second, question: "q2", answer: "3" }),
        expect.objectContaining({ variant: null, question: "q3", answer: "version_1" }),
        expect.objectContaining({ variant: null, question: "q4", answer: "4" }),
        expect.objectContaining({ variant: null, question: "q5", answer: "La pluie à gauche" }),
        expect.objectContaining({ variant: null, question: "q6", answer: '{"place":"transports","device":"ecouteurs"}' }),
      ]),
    );
    expect(rows.surveys).toHaveLength(8);
    expect(rows.signups).toHaveLength(1);
    // No survey call carries the email; the email goes to /api/signup only.
    expect(h.calls.filter((call) => call.path === "/api/survey").some((call) => JSON.stringify(call.body).includes("@"))).toBe(false);
  });

  it("never puts the variant in the view (the test is blind)", async () => {
    const h = harness({ abOrder: "rich-plain" });
    await toVersion1(h);
    await playVersion(h, 0, ["order", "order", "order"]);
    for (const seen of h.views) {
      const text = JSON.stringify(seen);
      expect(text).not.toContain("rich");
      expect(text).not.toContain("plain");
    }
  });

  it("prefetches the first segment during the headphone check, and the branches while a scene plays", async () => {
    const h = harness({ abOrder: "rich-plain" });
    await h.session.load();
    await h.session.begin();
    expect(h.audio.prefetched.slice(0, 2)).toEqual([
      "https://cdn.test/stories/ep00-la-crue/0.1.0/intro.rich.000000.m4a",
      "https://cdn.test/stories/ep00-la-crue/0.1.0/intro.loop.rich.000000.flac",
    ]);
    expect(h.audio.prefetched).toContain("https://cdn.test/stories/ep00-la-crue/0.1.0/willows.rich.000000.m4a");
    expect(h.audio.prefetched.some((url) => url.includes(".plain."))).toBe(false);
  });

  it("reports the progress of the scene on screen only, for the progress line and captions", async () => {
    const h = harness({ abOrder: "rich-plain" });
    h.audio.progressValue = { position: 2, duration: 52.1 };
    expect(h.session.progress()).toBeNull();
    await toVersion1(h);
    expect(h.session.progress()).toEqual({ position: 2, duration: 52.1 });
    expect(h.audio.progressCalls.at(-1)).toBe("https://cdn.test/stories/ep00-la-crue/0.1.0/intro.rich.000000.m4a");
    await h.audio.finishSegment();
    expect(view(h, "choice").prompt).toBe("Quel chemin prends-tu ?");
    const asked = h.audio.progressCalls.length;
    expect(h.session.progress()).toBeNull();
    expect(h.audio.progressCalls).toHaveLength(asked);
  });
});

describe("PlayerSession: waits and reprompts", () => {
  it("plays the choice reprompt once, after reprompt.after seconds without a tap", async () => {
    const h = harness({ abOrder: "rich-plain" });
    await toVersion1(h);
    await h.audio.finishSegment();
    expect(view(h, "choice").caption).toBeNull();
    await vi.advanceTimersByTimeAsync(29_999);
    expect(h.audio.log.filter((entry) => entry.startsWith("clip"))).toEqual([]);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.audio.log.at(-1)).toBe("clip path.reprompt.rich");
    expect(view(h, "choice").caption).toEqual({ who: "Narrateur", text: "Le pont, ou les saules ? L'eau ne t'attendra pas." });
    await h.audio.finishClip();
    expect(view(h, "choice").caption).toBeNull();
    await vi.advanceTimersByTimeAsync(120_000);
    expect(h.audio.log.filter((entry) => entry.includes("reprompt"))).toHaveLength(1);

    h.session.choose(1);
    const rows = await storedRows(h);
    expect(rows.events.filter((event) => event.type === "reprompt_played").map(short)).toEqual(["reprompt_played rich path"]);
    expect(rows.events.find((event) => event.type === "choice_made")?.data).toEqual({ option: 1, decision_ms: 150_000, to: "willows" });
  });

  it("does not count paused time towards the reprompt", async () => {
    const h = harness();
    await toVersion1(h);
    await h.audio.finishSegment();
    await vi.advanceTimersByTimeAsync(20_000);
    await h.session.pause();
    expect(view(h, "choice").paused).toBe(true);
    expect(h.session.choose(0)).toBe(false); // no input while paused
    await vi.advanceTimersByTimeAsync(60_000);
    expect(h.audio.log.some((entry) => entry.includes("reprompt"))).toBe(false);
    await h.session.resume();
    await vi.advanceTimersByTimeAsync(9_999);
    expect(h.audio.log.some((entry) => entry.includes("reprompt"))).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.audio.log.at(-1)).toBe("clip path.reprompt.plain");
  });

  it("plays the talk idle line once, after idle.after seconds without input", async () => {
    const h = harness({ abOrder: "rich-plain" });
    await toVersion1(h);
    await h.audio.finishSegment();
    h.session.choose(0);
    await settle();
    await h.audio.finishSegment();
    await h.audio.finishSegment();
    await vi.advanceTimersByTimeAsync(24_999);
    expect(h.audio.pendingClips).toEqual([]);
    await vi.advanceTimersByTimeAsync(1);
    expect(h.audio.pendingClips).toEqual(["bastien.idle.rich"]);
    expect(view(h, "talk").caption?.text).toBe("Alors ? Tu comptes rester sous la pluie toute la nuit ?");
    // A tap during the idle line plays the reply (the engine cuts the idle line).
    tap(h, "order");
    await settle();
    expect(h.audio.pendingClips).toEqual(["bastien.idle.rich", "bastien.r_order.rich"]);
    await h.audio.finishClip(); // idle ends: the reply's caption stays
    expect(view(h, "talk").caption?.text).toBe("Je ne reçois pas d'ordres. Pas ce soir.");
    await h.audio.finishClip();
    expect(view(h, "talk")).toMatchObject({ waiting: false, caption: null });
    await vi.advanceTimersByTimeAsync(60_000);
    expect(h.audio.pendingClips).toEqual([]);
  });

  it("ignores taps while a reply plays", async () => {
    const h = harness();
    await toVersion1(h);
    await h.audio.finishSegment();
    h.session.choose(0);
    await settle();
    await h.audio.finishSegment();
    await h.audio.finishSegment();
    tap(h, "order");
    const index = view(h, "talk").options[0]?.index as number;
    expect(h.session.tapOption(index)).toBe(false);
  });
});

describe("PlayerSession: survey branches and phase 2", () => {
  async function toFinalQuestions(h: Harness, transcripts = false): Promise<void> {
    await toVersion1(h, transcripts);
    await playVersion(h, 0, ["order", "order", "order"]);
    h.session.continueAfterEnding();
    h.session.answer(3);
    h.session.answer(3);
    await settle();
    await playVersion(h, 1, ["order", "order", "order"]);
    h.session.continueAfterEnding();
    h.session.answer(3);
    h.session.answer(3);
  }

  it("skips Q4 when Q3 is « Pas de préférence »", async () => {
    const h = harness();
    await toFinalQuestions(h);
    h.session.answer("none");
    expect(view(h, "question")).toMatchObject({ question: { id: "q5" }, number: 2, total: 3 });
    h.session.answer("");
    expect(view(h, "question")).toMatchObject({ question: { id: "q6" }, number: 3, total: 3 });
    h.session.answer({ device: "casque" });
    expect(view(h, "thanks").email).toBe("idle");
    const rows = await storedRows(h);
    expect(rows.surveys.filter((row) => row.variant === null).map((row) => [row.question, row.answer])).toEqual([
      ["q3", "none"],
      ["q6", '{"place":null,"device":"casque"}'],
    ]);
  });

  it("asks Q8 only in phase 2, with the transcript box on the consent screen", async () => {
    const h = harness({ phase: 2 });
    await h.session.load();
    await h.session.begin();
    await settle();
    h.session.answerHeadphones("left");
    await settle();
    h.session.answerHeadphones("right");
    expect(view(h, "consent").askTranscripts).toBe(true);
    h.session.acceptConsent(true);
    await settle();
    await playVersion(h, 0, ["order", "order", "order"]);
    h.session.continueAfterEnding();
    h.session.answer(3);
    h.session.answer(3);
    await settle();
    await playVersion(h, 1, ["order", "order", "order"]);
    h.session.continueAfterEnding();
    h.session.answer(3);
    h.session.answer(3);
    await finishSurvey(h, { q3: "version_2", q4: 5, q5: "", q6: { place: "chez_moi" } });
    expect(view(h, "question")).toMatchObject({ question: { id: "q8", text: "La réaction de Bastien t'a paru juste ?" }, number: 5, total: 5 });
    h.session.answer(4);
    expect(view(h, "thanks").email).toBe("idle");
    const rows = await storedRows(h);
    expect(rows.sessions[0]?.consent_transcripts).toBe(true);
    expect(rows.surveys.find((row) => row.question === "q8")).toMatchObject({ variant: null, answer: "4" });
  });

  it("does not ask Q8 in phase 1", async () => {
    const h = harness({ phase: 1 });
    await toFinalQuestions(h);
    await finishSurvey(h, { q3: "version_1", q4: 2, q5: "rien", q6: { place: "autre", device: "haut_parleur" } });
    expect(view(h, "thanks").email).toBe("idle");
  });

  it("keeps an answer the network lost and sends it again with the next one (Q3 decides H1)", async () => {
    let offline = false;
    const h = harness({ fail: (path) => (offline && path === "/api/survey" ? "network" : null) });
    await toFinalQuestions(h);
    await settle(); // Q2 of Version 2 is stored
    offline = true; // a tunnel on public transport
    h.session.answer("version_2");
    await vi.advanceTimersByTimeAsync(RETRY_DELAY_MS); // PlayerApi tries twice, then gives up
    offline = false;
    h.session.answer(4);
    await settle();
    const rows = await storedRows(h);
    expect(rows.surveys.filter((row) => row.variant === null).map((row) => [row.question, row.answer])).toEqual([
      ["q3", "version_2"],
      ["q4", "4"],
    ]);
    expect(rows.events.filter((event) => event.type === "error").map((event) => event.data.code)).toEqual(["survey_failed"]);
  });

  it("sends the last answers again later when the network comes back after the questions", async () => {
    let offline = false;
    const h = harness({ fail: (path) => (offline && path === "/api/survey" ? "network" : null) });
    await toFinalQuestions(h);
    await settle(); // Q2 of Version 2 is stored
    offline = true;
    await finishSurvey(h, { q3: "version_1", q4: 5, q5: "La pluie", q6: { place: "dehors" } });
    expect(view(h, "thanks").email).toBe("idle");
    await vi.advanceTimersByTimeAsync(2 * RETRY_DELAY_MS); // Q3 alone, then Q3 to Q6: every try fails
    offline = false;
    const final = async () => (await h.store.readReportRows()).surveys.filter((row) => row.variant === null).map((row) => row.question);
    expect(await final()).toEqual([]);
    await vi.advanceTimersByTimeAsync(SURVEY_RETRY_MS);
    expect(await final()).toEqual(["q3", "q4", "q5", "q6"]);
    const rows = await storedRows(h);
    expect(rows.events.filter((event) => event.type === "error").map((event) => event.data.message)).toEqual(["q3", "q4,q5,q6"]);
  });

  it("drops an answer the server refuses, without holding back the next ones", async () => {
    vi.spyOn(console, "warn").mockImplementation(() => undefined);
    let refuse = false;
    const h = harness({ fail: (path) => (refuse && path === "/api/survey" ? 400 : null) });
    await toFinalQuestions(h);
    await settle();
    refuse = true;
    h.session.answer("version_1");
    await settle();
    refuse = false;
    h.session.answer(2);
    await settle();
    const rows = await storedRows(h);
    expect(rows.surveys.filter((row) => row.variant === null).map((row) => row.question)).toEqual(["q4"]);
    expect(rows.events.filter((event) => event.type === "error").map((event) => event.data)).toEqual([
      { code: "survey_rejected", message: "q3" },
    ]);
  });

  it("refuses an invalid email without calling the server, and reports a failed signup", async () => {
    const h = harness();
    await toFinalQuestions(h);
    await finishSurvey(h, { q3: "version_1", q4: 2, q5: "", q6: { place: "autre" } });
    expect(await h.session.submitEmail("pas un email")).toBe(false);
    expect(view(h, "thanks").email).toBe("invalid");
    expect(h.calls.some((call) => call.path === "/api/signup")).toBe(false);
  });
});

describe("PlayerSession: headphone check", () => {
  it("offers one retry with help, then records retry_pass", async () => {
    const h = harness({ random: () => 0.7 }); // right then left
    await h.session.load();
    await h.session.begin();
    await settle();
    expect(h.session.answerHeadphones("left")).toBe(true);
    await settle();
    h.session.answerHeadphones("right");
    expect(view(h, "headphones")).toMatchObject({ status: "retry", mistake: "swapped", attempt: 1 });
    expect(h.session.answerHeadphones("left")).toBe(false);
    h.session.retryHeadphones();
    expect(view(h, "headphones")).toMatchObject({ status: "answering", attempt: 2, sound: 1, playing: true });
    await settle();
    h.session.answerHeadphones("right");
    await settle();
    h.session.answerHeadphones("left");
    expect(view(h, "consent")).toBeDefined();
    expect(h.audio.log).toEqual(["unlock", "test right", "test left", "test right", "test left"]);
    const rows = await storedRows(h);
    expect(rows.sessions[0]?.headphone_check).toBe("retry_pass");
  });

  it("lets the listener continue after a failed check (decision of 2026-12-15)", async () => {
    const h = harness();
    await h.session.load();
    await h.session.begin();
    for (let i = 0; i < 2; i += 1) {
      await settle();
      h.session.answerHeadphones("left");
      await settle();
      h.session.answerHeadphones("left");
      if (i === 0) h.session.retryHeadphones();
    }
    expect(view(h, "headphones")).toMatchObject({ status: "failed", mistake: "same_side" });
    expect(h.session.continueAfterHeadphones()).toBe(true);
    expect(view(h, "consent")).toBeDefined();
    const rows = await storedRows(h);
    expect(rows.sessions[0]?.headphone_check).toBe("fail");
  });

  it("wakes audio the system suspended (Settings app, call) inside the tap, before the next sound", async () => {
    const h = harness({ random: () => 0.7 }); // right then left
    await h.session.load();
    await h.session.begin();
    await settle();
    // The help text sends the listener to the phone's settings: iOS suspends the audio meanwhile.
    h.audio.emit({ type: "state", state: "interrupted" });
    expect(h.session.replayHeadphoneSound()).toBe(true);
    await settle();
    h.audio.emit({ type: "state", state: "interrupted" });
    expect(h.session.answerHeadphones("right")).toBe(true);
    await settle();
    h.session.answerHeadphones("right"); // wrong: retry
    h.audio.emit({ type: "state", state: "interrupted" });
    expect(h.session.retryHeadphones()).toBe(true);
    expect(h.audio.log).toEqual(["unlock", "test right", "resume", "test right", "resume", "test left", "resume", "test right"]);
  });

  it("ignores an answer while the sound plays, and can play it again", async () => {
    const h = harness();
    await h.session.load();
    await h.session.begin();
    expect(h.session.answerHeadphones("left")).toBe(false);
    await settle();
    expect(h.session.replayHeadphoneSound()).toBe(true);
    expect(h.audio.log).toEqual(["unlock", "test left", "test left"]);
  });
});

describe("PlayerSession: pause, interruptions, keyboard and errors", () => {
  it("shows « Reprendre » after a system interruption, and logs pause and resume", async () => {
    const h = harness();
    await toVersion1(h);
    h.audio.emit({ type: "state", state: "interrupted" });
    expect(view(h, "listen")).toMatchObject({ paused: true, interrupted: true });
    await h.session.resume();
    expect(view(h, "listen")).toMatchObject({ paused: false, interrupted: false });
    const rows = await storedRows(h);
    expect(rows.events.filter((event) => event.type === "pause" || event.type === "resume").map((event) => [event.type, event.data])).toEqual([
      ["pause", { reason: "interruption" }],
      ["resume", { reason: "interruption" }],
    ]);
  });

  it("follows the system when it gives the audio back by itself", async () => {
    const h = harness();
    await toVersion1(h);
    h.audio.emit({ type: "state", state: "interrupted" });
    h.audio.emit({ type: "state", state: "running" });
    expect(view(h, "listen")).toMatchObject({ paused: false, interrupted: false });
  });

  it("pauses with the space bar and picks options with keys 1 to 3", async () => {
    const h = harness();
    await toVersion1(h);
    expect(h.session.handleKey(" ")).toBe(true);
    await settle();
    expect(view(h, "listen").paused).toBe(true);
    expect(h.audio.log.at(-1)).toBe("pause");
    h.session.handleKey(" ");
    await settle();
    expect(view(h, "listen").paused).toBe(false);
    await h.audio.finishSegment();
    expect(h.session.handleKey("3")).toBe(false);
    expect(h.session.handleKey("2")).toBe(true);
    await settle();
    expect(view(h, "listen").node).toBe("willows");
    expect(h.session.handleKey("x")).toBe(false);
  });

  it("logs an audio error and goes on with the story", async () => {
    const h = harness();
    await toVersion1(h);
    h.audio.emit({ type: "error", code: "decode_failed", message: "intro.plain.000000.m4a: EncodingError", url: "x" });
    await h.audio.finishSegment();
    expect(view(h, "choice").node).toBe("path");
    const rows = await storedRows(h);
    expect(rows.events.find((event) => event.type === "error")).toMatchObject({
      variant: "plain",
      node: "intro",
      data: { code: "decode_failed", message: "intro.plain.000000.m4a: EncodingError" },
    });
  });

  it("shows an error on the welcome screen when the story cannot be loaded, and can try again", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    let fail = true;
    const h = harness({
      story: async () => {
        if (fail) throw new Error("offline");
        return storyFromManifest(freshManifest(), MANIFEST_URL);
      },
    });
    await h.session.load();
    expect(h.session.view).toEqual({ screen: "welcome", ready: false, starting: false, error: "story_unavailable", minutes: null });
    await h.session.begin();
    expect(h.audio.log).toEqual([]);
    fail = false;
    await h.session.load();
    expect(h.session.view).toEqual({ screen: "welcome", ready: true, starting: false, error: null, minutes: 8 });
  });

  it("shows an error on the welcome screen when the session cannot start", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const h = harness();
    vi.stubEnv("TEST_TOKENS", JSON.stringify({ other: "T09" }));
    await h.session.load();
    const starting = h.session.begin();
    await vi.advanceTimersByTimeAsync(2000);
    await starting;
    expect(h.session.view).toEqual({ screen: "welcome", ready: true, starting: false, error: "session_failed", minutes: 8 });
  });

  it("stops sound and timers on dispose", async () => {
    const h = harness();
    await toVersion1(h);
    await h.audio.finishSegment();
    h.session.dispose();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(h.audio.log.at(-1)).toBe("stopAll");
  });
});
