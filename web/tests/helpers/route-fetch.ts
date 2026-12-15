/**
 * A fetch that sends the player's requests to the real route handlers of app/api, so player tests
 * check their bodies and headers against the server contract. Use with useMemoryStore().
 */

import { POST as postEvents } from "@/app/api/events/route";
import { POST as postSession } from "@/app/api/session/route";
import { POST as postSignup } from "@/app/api/signup/route";
import { POST as postSurvey } from "@/app/api/survey/route";

const ROUTES: Record<string, (request: Request) => Promise<Response>> = {
  "/api/events": postEvents,
  "/api/session": postSession,
  "/api/signup": postSignup,
  "/api/survey": postSurvey,
};

export interface RoutedCall {
  path: string;
  status: number;
  headers: Record<string, string>;
  keepalive: boolean;
  body: unknown;
}

export function routeFetch(): { fetch: typeof fetch; calls: RoutedCall[] } {
  const calls: RoutedCall[] = [];
  const impl = async (input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> => {
    const url = new URL(String(input), "http://localhost");
    const handler = ROUTES[url.pathname];
    const response = handler === undefined ? new Response(null, { status: 404 }) : await handler(new Request(url, init));
    calls.push({
      path: url.pathname,
      status: response.status,
      headers: { ...(init.headers as Record<string, string>) },
      keepalive: init.keepalive === true,
      body: JSON.parse(String(init.body)) as unknown,
    });
    return response;
  };
  return { fetch: impl as typeof fetch, calls };
}
