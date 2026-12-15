/**
 * POST /api/events (PRD 14.8): store a batch of 1 to 100 player events, in order.
 *
 * Body `{ events: [{ t_client, type, variant, node, data }] }`, `t_client` in milliseconds since
 * 1970. A `headphone_check` event sets the session's result and a `consent` event sets its consent
 * time and transcript opt-in. The whole batch is refused (400) if one event is invalid. Returns 204.
 */

import { parseEventsBody } from "@/lib/server/contract";
import { apiRoute, invalidBody, noContent } from "@/lib/server/http";

export const runtime = "nodejs";

export const POST = apiRoute({ name: "api/events", maxBytes: 64 * 1024, needsSession: true }, async ({ store, session, body }) => {
  const parsed = parseEventsBody(body);
  if (!parsed.ok) throw invalidBody(parsed.error);
  await store.recordEvents(session!.id, parsed.value);
  return noContent();
});
