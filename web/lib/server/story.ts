/**
 * The published manifest, read by the server (PRD 13.8, 15.2). /api/talk takes the talk definition
 * from here, never from the request.
 *
 * Same files and checks as the player (lib/player/load.ts): STORY_BASE_URL/stories/<id>/current.json,
 * then the manifest it points to. Where they come from:
 * - STORY_BASE_URL is an absolute URL (Vercel Blob in production): fetched, 5 seconds at most per file.
 * - STORY_BASE_URL is a path such as /dev-story (development, `npm run dev:story`): read from disk
 *   under web/public/, so the server never fetches its own pages or trusts the Host header.
 * The manifest is kept in memory for 60 seconds, the cache time of current.json on Vercel Blob, so a
 * new publish reaches /api/talk within a minute. A failed load is not kept: the next call tries again.
 */

import { readFile } from "node:fs/promises";
import path from "node:path";
import type { Manifest } from "../runtime/manifest";
import { loadStory, StoryLoadError } from "../player/load";
import { withTimeout } from "./provider";

export const MANIFEST_TTL_MS = 60_000;
export const STORY_FETCH_TIMEOUT_MS = 5000;
/** Origin given to the player's loader for a base URL that is a path: requests to it are read from disk. */
const DISK_ORIGIN = "http://public.invalid";

export class StoryUnavailableError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "StoryUnavailableError";
  }
}

export interface StorySettings {
  /** STORY_BASE_URL. */
  baseUrl: string;
  /** STORY_ID. */
  storyId: string;
}

/** STORY_BASE_URL and STORY_ID (default ep00-la-crue), as the test page reads them. */
export function storySettingsFromEnv(env: Record<string, string | undefined> = process.env): StorySettings {
  return { baseUrl: env.STORY_BASE_URL?.trim() ?? "", storyId: env.STORY_ID?.trim() || "ep00-la-crue" };
}

export interface ManifestLoadOptions {
  fetch?: typeof fetch;
  /** Folder served as the site root, for a base URL that is a path. Default: public/ of the web app. */
  publicDir?: string;
  /** Clock in milliseconds, for the cache. */
  now?: () => number;
}

interface CacheEntry {
  expires: number;
  manifest: Promise<Manifest>;
}

const cache = new Map<string, CacheEntry>();

/** Tests: forget every cached manifest. */
export function clearManifestCache(): void {
  cache.clear();
}

/** A fetch that answers URLs of DISK_ORIGIN from files under `publicDir`, and nothing else. */
function diskFetch(publicDir: string): typeof fetch {
  const root = path.resolve(publicDir);
  return (async (input: RequestInfo | URL) => {
    const url = new URL(String(input));
    if (url.origin !== DISK_ORIGIN) return new Response(null, { status: 404 });
    const file = path.resolve(root, `.${decodeURIComponent(url.pathname)}`);
    if (!file.startsWith(`${root}${path.sep}`)) return new Response(null, { status: 404 });
    try {
      // Development only (STORY_BASE_URL=/dev-story). The comment keeps the bundler from copying the
      // whole project, public/ and its audio included, into the deployed function.
      return new Response(await readFile(/*turbopackIgnore: true*/ file), { headers: { "content-type": "application/json" } });
    } catch {
      return new Response(null, { status: 404 });
    }
  }) as typeof fetch;
}

/** A fetch whose every request fails after `timeoutMs`. */
function timedFetch(fetchImpl: typeof fetch, timeoutMs: number): typeof fetch {
  return ((input: RequestInfo | URL, init?: RequestInit) =>
    withTimeout(timeoutMs, async (signal) => {
      const response = await fetchImpl(input, { ...init, signal });
      // Read the body inside the time limit, then hand back a response that is already complete.
      return new Response(await response.arrayBuffer(), { status: response.status, headers: response.headers });
    })) as typeof fetch;
}

async function load(settings: StorySettings, options: ManifestLoadOptions): Promise<Manifest> {
  if (settings.baseUrl === "") throw new StoryUnavailableError("STORY_BASE_URL is not set");
  const relative = settings.baseUrl.startsWith("/");
  const fetchImpl = relative
    ? diskFetch(options.publicDir ?? path.join(/*turbopackIgnore: true*/ process.cwd(), "public"))
    : timedFetch(options.fetch ?? fetch, STORY_FETCH_TIMEOUT_MS);
  try {
    const story = await loadStory({
      baseUrl: settings.baseUrl,
      storyId: settings.storyId,
      fetch: fetchImpl,
      origin: relative ? DISK_ORIGIN : undefined,
    });
    return story.manifest;
  } catch (error) {
    if (error instanceof StoryLoadError) throw new StoryUnavailableError(`${error.code}: ${error.message}`);
    throw new StoryUnavailableError(error instanceof Error ? `${error.name}: ${error.message}` : "unknown error");
  }
}

/**
 * The published manifest of the configured story, from the cache when it is younger than 60
 * seconds. Calls that arrive while it loads share the same load. Throws StoryUnavailableError.
 */
export async function getPublishedManifest(settings: StorySettings, options: ManifestLoadOptions = {}): Promise<Manifest> {
  const now = (options.now ?? Date.now)();
  const key = `${settings.baseUrl}\n${settings.storyId}`;
  const cached = cache.get(key);
  if (cached !== undefined && cached.expires > now) return cached.manifest;

  const manifest = load(settings, options);
  const entry = { expires: now + MANIFEST_TTL_MS, manifest };
  cache.set(key, entry);
  manifest.catch(() => {
    if (cache.get(key) === entry) cache.delete(key);
  });
  return manifest;
}
