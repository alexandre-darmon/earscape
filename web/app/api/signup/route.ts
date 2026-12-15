/**
 * POST /api/signup (PRD 14.5 Q7): keep the email of a listener who wants the next episode.
 *
 * Body `{ email }`. The address is trimmed and lowercased, and stored with the session id. It is
 * never logged and never shown in the report (only the count). Returns 204.
 */

import { parseSignupBody } from "@/lib/server/contract";
import { apiRoute, invalidBody, noContent } from "@/lib/server/http";

export const runtime = "nodejs";

export const POST = apiRoute({ name: "api/signup", maxBytes: 1024, needsSession: true }, async ({ store, session, body }) => {
  const parsed = parseSignupBody(body);
  if (!parsed.ok) throw invalidBody(parsed.error);
  await store.saveSignup(session!.id, parsed.value.email);
  return noContent();
});
