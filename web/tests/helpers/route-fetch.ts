/**
 * A fetch that sends the player's requests to the real route handlers of app/api, so player tests
 * check their bodies and headers against the server contract. Use with useMemoryStore(); calls to
 * /api/talk also need the talk settings and fake providers of tests/helpers/talk.ts.
 */

import { POST as postEvents } from "@/app/api/events/route";
import { POST as postSession } from "@/app/api/session/route";
import { POST as postSignup } from "@/app/api/signup/route";
import { POST as postSurvey } from "@/app/api/survey/route";
import { POST as postTalk } from "@/app/api/talk/route";

const ROUTES: Record<string, (request: Request) => Promise<Response>> = {
  "/api/events": postEvents,
  "/api/session": postSession,
  "/api/signup": postSignup,
  "/api/survey": postSurvey,
  "/api/talk": postTalk,
};

/** A multipart body as the tests read it: the meta as JSON, the text, and the audio file's bytes. */
export interface TalkForm {
  meta: unknown;
  text?: string;
  audio?: Uint8Array;
}

export async function readTalkForm(form: FormData): Promise<TalkForm> {
  const meta = form.get("meta");
  const text = form.get("text");
  const audio = form.get("audio");
  const read: TalkForm = { meta: typeof meta === "string" ? JSON.parse(meta) : meta };
  if (typeof text === "string") read.text = text;
  if (audio instanceof Blob) read.audio = new Uint8Array(await audio.arrayBuffer());
  return read;
}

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
      body: init.body instanceof FormData ? await readTalkForm(init.body) : (JSON.parse(String(init.body)) as unknown),
    });
    return response;
  };
  return { fetch: impl as typeof fetch, calls };
}
