/** POST /api/survey (PRD 14.5) and POST /api/signup (Q7). */

import { afterEach, describe, expect, it, vi } from "vitest";
import { setStoreForTests } from "@/lib/server/db";
import { POST as postSignup } from "@/app/api/signup/route";
import { POST as postSurvey } from "@/app/api/survey/route";
import { errorOf, request, startSession, useMemoryStore } from "./helpers/api";

afterEach(() => {
  setStoreForTests(undefined);
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("POST /api/survey", () => {
  it("stores the answers of both versions and the final questions", async () => {
    const store = useMemoryStore();
    const { headers } = await startSession();
    const after1 = [
      { variant: "plain", question: "q1", answer: 3 },
      { variant: "plain", question: "q2", answer: 4 },
    ];
    const final = [
      { variant: null, question: "q3", answer: "version_2" },
      { variant: null, question: "q4", answer: 5 },
      { variant: null, question: "q5", answer: "  La pluie, la rivière à gauche.  " },
      { variant: null, question: "q6", answer: { place: "transports", device: "ecouteurs" } },
      { variant: null, question: "q8", answer: 4 },
    ];
    expect((await postSurvey(request({ answers: after1 }, headers))).status).toBe(204);
    expect((await postSurvey(request({ answers: final }, headers))).status).toBe(204);
    const stored = (await store.readReportRows()).surveys.map((row) => [row.variant, row.question, row.answer]);
    expect(stored).toEqual([
      ["plain", "q1", "3"],
      ["plain", "q2", "4"],
      [null, "q3", "version_2"],
      [null, "q4", "5"],
      [null, "q5", "La pluie, la rivière à gauche."],
      [null, "q6", '{"place":"transports","device":"ecouteurs"}'],
      [null, "q8", "4"],
    ]);
  });

  it("replaces an answer sent again and skips a blank free text", async () => {
    const store = useMemoryStore();
    const { headers } = await startSession();
    await postSurvey(request({ answers: [{ variant: "rich", question: "q1", answer: 2 }] }, headers));
    const response = await postSurvey(
      request({ answers: [{ variant: "rich", question: "q1", answer: 5 }, { variant: null, question: "q5", answer: "   " }] }, headers),
    );
    expect(response.status).toBe(204);
    expect((await store.readReportRows()).surveys.map((row) => row.answer)).toEqual(["5"]);
  });

  it.each([
    ["no answers key", { replies: [] }],
    ["no answer", { answers: [] }],
    ["q1 without variant", { answers: [{ variant: null, question: "q1", answer: 3 }] }],
    ["q3 with a variant", { answers: [{ variant: "rich", question: "q3", answer: "none" }] }],
    ["a rating of 0", { answers: [{ variant: "plain", question: "q2", answer: 0 }] }],
    ["a rating of 6", { answers: [{ variant: "plain", question: "q1", answer: 6 }] }],
    ["a rating of 2.5", { answers: [{ variant: null, question: "q4", answer: 2.5 }] }],
    ["a rating as text", { answers: [{ variant: null, question: "q8", answer: "4" }] }],
    ["an unknown preference", { answers: [{ variant: null, question: "q3", answer: "rich" }] }],
    ["q4 after no preference", { answers: [{ variant: null, question: "q3", answer: "none" }, { variant: null, question: "q4", answer: 3 }] }],
    ["free text over 2000 characters", { answers: [{ variant: null, question: "q5", answer: "a".repeat(2001) }] }],
    ["free text that is not text", { answers: [{ variant: null, question: "q5", answer: 12 }] }],
    ["an unknown place", { answers: [{ variant: null, question: "q6", answer: { place: "bureau", device: "casque" } }] }],
    ["an unknown device", { answers: [{ variant: null, question: "q6", answer: { place: "dehors", device: "enceinte" } }] }],
    ["an empty context", { answers: [{ variant: null, question: "q6", answer: {} }] }],
    ["the email as Q7", { answers: [{ variant: null, question: "q7", answer: "a@b.fr" }] }],
    ["an unknown question", { answers: [{ variant: null, question: "q9", answer: 1 }] }],
    ["the same question twice", { answers: [{ variant: "rich", question: "q1", answer: 1 }, { variant: "rich", question: "q1", answer: 2 }] }],
  ])("rejects %s with 400", async (_label, body) => {
    const store = useMemoryStore();
    const { headers } = await startSession();
    expect(await errorOf(await postSurvey(request(body, headers)))).toMatchObject({ status: 400, error: "invalid_body" });
    expect((await store.readReportRows()).surveys).toHaveLength(0);
  });

  it("needs a valid token and the tester's own session", async () => {
    useMemoryStore();
    const { id } = await startSession("k7f3");
    const body = { answers: [{ variant: null, question: "q3", answer: "none" }] };
    expect((await postSurvey(request(body, { "x-earscape-token": "nope", "x-earscape-session": id }))).status).toBe(401);
    expect((await postSurvey(request(body, { "x-earscape-token": "p2m9", "x-earscape-session": id }))).status).toBe(403);
  });
});

describe("POST /api/signup", () => {
  it("stores the email trimmed and lowercased, and never logs it", async () => {
    const store = useMemoryStore();
    const { id, headers } = await startSession();
    const log = vi.spyOn(console, "log");
    const error = vi.spyOn(console, "error");
    const response = await postSignup(request({ email: "  Camille.Dupont@Example.FR " }, headers));
    expect(response.status).toBe(204);
    expect(store.signupEmail(id)).toBe("camille.dupont@example.fr");
    const logged = JSON.stringify([...log.mock.calls, ...error.mock.calls]);
    expect(logged).not.toContain("example");
  });

  it.each([
    ["no email", {}],
    ["a number", { email: 42 }],
    ["no at sign", { email: "camille.example.fr" }],
    ["no domain dot", { email: "camille@example" }],
    ["a space", { email: "camille dupont@example.fr" }],
    ["two at signs", { email: "a@b@example.fr" }],
    ["more than 254 characters", { email: `${"a".repeat(250)}@example.fr` }],
  ])("rejects %s with 400", async (_label, body) => {
    const store = useMemoryStore();
    const { id, headers } = await startSession();
    expect(await errorOf(await postSignup(request(body, headers)))).toMatchObject({ status: 400, error: "invalid_body" });
    expect(store.signupEmail(id)).toBeNull();
  });

  it("needs the tester's own session", async () => {
    useMemoryStore();
    const { id } = await startSession("k7f3");
    const response = await postSignup(request({ email: "a@b.fr" }, { "x-earscape-token": "p2m9", "x-earscape-session": id }));
    expect(await errorOf(response)).toMatchObject({ status: 403, error: "invalid_session" });
  });
});
