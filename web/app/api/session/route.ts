/**
 * POST /api/session (PRD 14.5, 14.7): start a test session for the token's tester.
 *
 * Body `{ platform }`. The server picks the A/B order (rule in lib/server/db.ts): a tester who
 * starts again keeps the order of their first session; a new tester gets plain-rich when the number
 * of testers so far is even, rich-plain when it is odd; EVAL dry runs alternate among themselves.
 * Outside production, an explicit `ab_order` in the body is honored so both flows can be tried.
 * Returns 201 `{ session_id, ab_order }`. The session stores the tester label, never a name.
 */

import { parseSessionBody } from "@/lib/server/contract";
import { apiRoute, invalidBody } from "@/lib/server/http";

export const runtime = "nodejs";

export const POST = apiRoute({ name: "api/session", maxBytes: 1024, needsSession: false }, async ({ store, tester, body }) => {
  const parsed = parseSessionBody(body, { allowAbOrder: process.env.NODE_ENV !== "production" });
  if (!parsed.ok) throw invalidBody(parsed.error);

  const session = await store.createSession({ tester, platform: parsed.value.platform, abOrder: parsed.value.ab_order });
  return Response.json(
    { session_id: session.id, ab_order: session.ab_order },
    { status: 201, headers: { "Cache-Control": "no-store" } },
  );
});
