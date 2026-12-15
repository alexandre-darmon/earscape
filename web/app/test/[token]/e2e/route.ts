/**
 * Test-only read back of one session, for the end-to-end test (web/e2e). It answers 404 unless
 * all of these hold:
 *   - the app was built for the test, with NEXT_PUBLIC_E2E=1 (`npm run e2e`; production never sets it)
 *   - the store is the in-memory store (no DATABASE_URL): the real database is never read here
 *   - the token is a dry-run tester's (label starting with EVAL)
 *   - the session id (`?session=`) belongs to that tester
 * It returns what the report would read for that session: the session row, its events, its answers
 * and whether it left an email (never the email itself).
 */

import { getStore } from "@/lib/server/db";
import { testerForToken } from "@/lib/server/tokens";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const notFound = () => new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });

export async function GET(request: Request, { params }: { params: Promise<{ token: string }> }): Promise<Response> {
  if (process.env.NEXT_PUBLIC_E2E !== "1") return notFound();
  const { token } = await params;
  const tester = testerForToken(token);
  const store = getStore();
  if (tester === null || !/^eval/i.test(tester) || store.kind !== "memory") return notFound();

  const sessionId = new URL(request.url).searchParams.get("session") ?? "";
  const rows = await store.readReportRows();
  const session = rows.sessions.find((row) => row.id === sessionId && row.tester === tester);
  if (session === undefined) return notFound();
  return Response.json(
    {
      session,
      events: rows.events.filter((row) => row.session_id === sessionId),
      surveys: rows.surveys.filter((row) => row.session_id === sessionId),
      signups: rows.signups.filter((row) => row.session_id === sessionId).length,
    },
    { headers: { "Cache-Control": "no-store" } },
  );
}
