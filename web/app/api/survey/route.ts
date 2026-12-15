/**
 * POST /api/survey (PRD 14.5): store survey answers.
 *
 * Body `{ answers: [{ variant, question, answer }] }`. Q1 and Q2 come after each version with its
 * variant; Q3 to Q6 and Q8 come at the end with variant null; Q7 (the email) goes to /api/signup.
 * Sending an answer again replaces it. Returns 204.
 */

import { parseSurveyBody } from "@/lib/server/contract";
import { apiRoute, invalidBody, noContent } from "@/lib/server/http";

export const runtime = "nodejs";

export const POST = apiRoute({ name: "api/survey", maxBytes: 16 * 1024, needsSession: true }, async ({ store, session, body }) => {
  const parsed = parseSurveyBody(body);
  if (!parsed.ok) throw invalidBody(parsed.error);
  if (parsed.value.length > 0) await store.saveSurvey(session!.id, parsed.value);
  return noContent();
});
