/**
 * Story loading for the player (PRD 13.7, 13.8, 14.3, 17.1).
 *
 *   const story = await loadStory({ baseUrl: STORY_BASE_URL, storyId: STORY_ID });
 *   story.manifest                         checked manifest (both variants playable)
 *   story.audioUrl("intro.rich.3f9a1c.m4a") absolute URL, resolved against the manifest's URL
 *   story.upcoming("intro", "rich")        URLs to prefetch when the node starts
 *
 * Layout under the base URL (web/scripts/upload.ts on Vercel Blob, web/scripts/dev-story.ts in
 * development with STORY_BASE_URL=/dev-story):
 *   stories/<id>/current.json   { schema: "earscape.current/1", id, version, manifest: "<version>/manifest.json", published_at }
 *   stories/<id>/<version>/manifest.json and the audio files it names, relative to it
 *
 * Errors are StoryLoadError with a short code; the screens show one French message for all of them.
 */

import { END } from "@/lib/runtime/manifest";
import type { AudioRef, Manifest, RichOnlyAudio, StoryNode, Variant, VariantAudio } from "@/lib/runtime/manifest";
import { applyFlags } from "@/lib/runtime/talk";
import { evalCondition } from "@/lib/runtime/expr";
import { checkManifest, checkVariantAudio } from "@/lib/runtime/story";

export const CURRENT_SCHEMA = "earscape.current/1";
export const MANIFEST_SCHEMA = "earscape.manifest/1";
/** Prefetch follows at most this many branches from one node (PRD 14.3). */
export const MAX_BRANCHES = 3;

export type StoryLoadErrorCode = "invalid_config" | "network" | "not_found" | "http_error" | "invalid_current" | "invalid_manifest";

export class StoryLoadError extends Error {
  constructor(
    readonly code: StoryLoadErrorCode,
    message: string,
  ) {
    super(message);
    this.name = "StoryLoadError";
  }
}

export interface LoadedStory {
  manifest: Manifest;
  /** Absolute URL of manifest.json: audio names resolve against it. */
  manifestUrl: string;
  version: string;
  audioUrl(src: string): string;
  /** URLs to prefetch when `nodeId` starts, for one variant, most urgent first. */
  upcoming(nodeId: string, variant: Variant): string[];
}

export interface LoadOptions {
  /** STORY_BASE_URL: an absolute URL (Vercel Blob) or a path on this site (/dev-story). */
  baseUrl: string;
  /** STORY_ID, kebab-case. */
  storyId: string;
  fetch?: typeof fetch;
  /** Origin used to resolve a base URL that is a path. Defaults to the page's origin. */
  origin?: string;
}

const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/** A plain relative path: no scheme, no "..", no hidden part, no query. Same rule as scripts/story-files.ts. */
function isRelativeFile(path: string, extensions: readonly string[]): boolean {
  if (!extensions.some((extension) => path.toLowerCase().endsWith(extension))) return false;
  return path.split("/").every((part) => part !== "" && !part.startsWith(".") && !/[\\:?#%]/.test(part));
}

export function isAudioFileName(src: string): boolean {
  return isRelativeFile(src, [".m4a", ".flac"]);
}

function pageOrigin(): string {
  return typeof location !== "undefined" ? location.origin : "http://localhost";
}

/** URL of stories/<id>/current.json under the base URL. */
export function currentJsonUrl(baseUrl: string, storyId: string, origin: string = pageOrigin()): string {
  if (baseUrl.trim() === "") throw new StoryLoadError("invalid_config", "STORY_BASE_URL is empty");
  if (!ID.test(storyId)) throw new StoryLoadError("invalid_config", `STORY_ID '${storyId}' is not kebab-case`);
  const base = new URL(baseUrl.endsWith("/") ? baseUrl : `${baseUrl}/`, origin);
  return new URL(`stories/${storyId}/current.json`, base).href;
}

async function fetchJson(url: string, fetchImpl: typeof fetch): Promise<unknown> {
  let response: Response;
  try {
    response = await fetchImpl(url, { cache: "no-cache" });
  } catch (error) {
    throw new StoryLoadError("network", `${url}: ${(error as Error).message}`);
  }
  if (response.status === 404) throw new StoryLoadError("not_found", `${url}: 404`);
  if (!response.ok) throw new StoryLoadError("http_error", `${url}: HTTP ${response.status}`);
  try {
    return (await response.json()) as unknown;
  } catch {
    throw new StoryLoadError("http_error", `${url}: not JSON`);
  }
}

const isObject = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);
const isStringArray = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every((item) => typeof item === "string");

/** Check current.json and return the manifest path, relative to current.json. */
export function parseCurrent(value: unknown, storyId: string): { version: string; manifest: string } {
  const bad = (why: string): never => {
    throw new StoryLoadError("invalid_current", `current.json: ${why}`);
  };
  if (!isObject(value) || value.schema !== CURRENT_SCHEMA) return bad(`schema is not ${CURRENT_SCHEMA}`);
  if (value.id !== storyId) return bad(`id is not ${storyId}`);
  if (typeof value.version !== "string") return bad("version is missing");
  if (typeof value.manifest !== "string" || !isRelativeFile(value.manifest, ["manifest.json"])) {
    return bad("manifest is not a relative path to manifest.json");
  }
  return { version: value.version, manifest: value.manifest };
}

/**
 * Check the shape the player relies on, then the story rules of the runtime for both variants.
 * The engine writes manifests that validate against spec/manifest.schema.json; this catches a
 * wrong or truncated file with a clear message instead of a crash in the middle of a session.
 */
export function checkManifestShape(value: unknown, storyId: string): Manifest {
  const problems: string[] = [];
  const bad = (why: string): never => {
    throw new StoryLoadError("invalid_manifest", `manifest.json: ${why}`);
  };
  if (!isObject(value) || value.schema !== MANIFEST_SCHEMA) return bad(`schema is not ${MANIFEST_SCHEMA}`);
  if (!isObject(value.story) || value.story.id !== storyId) return bad(`story.id is not ${storyId}`);
  if (typeof value.story.version !== "string") return bad("story.version is missing");
  if (typeof value.start !== "string") return bad("start is missing");
  if (!isStringArray(value.flags)) return bad("flags must be a list");
  if (!isStringArray(value.variants) || !value.variants.includes("plain") || !value.variants.includes("rich")) {
    return bad("the A/B test needs both variants, plain and rich");
  }
  if (!isObject(value.cast)) return bad("cast is missing");
  if (!isObject(value.nodes)) return bad("nodes is missing");

  for (const [id, node] of Object.entries(value.nodes)) {
    if (!isObject(node)) {
      problems.push(`${id}: not an object`);
      continue;
    }
    if (node.type === "scene") {
      if (!isObject(node.audio) || !Array.isArray(node.next) || !isStringArray(node.set) || !isStringArray(node.unset)) {
        problems.push(`${id}: a scene needs audio, next, set and unset`);
      }
      if (!isObject(node.captions)) problems.push(`${id}: captions is missing`);
    } else if (node.type === "choice") {
      if (typeof node.prompt !== "string" || !Array.isArray(node.options)) problems.push(`${id}: a choice needs prompt and options`);
    } else if (node.type === "talk") {
      for (const field of ["intents", "end_rules", "tap_options"]) {
        if (!Array.isArray(node[field])) problems.push(`${id}: ${field} must be a list`);
      }
      for (const field of ["replies", "outcomes", "debrief", "thinking", "not_understood"]) {
        if (!isObject(node[field])) problems.push(`${id}: ${field} is missing`);
      }
      if (typeof node.goal !== "string" || typeof node.character !== "string") problems.push(`${id}: goal or character is missing`);
    } else {
      problems.push(`${id}: unknown node type`);
    }
  }
  visitAudio(value, (ref, where) => {
    if (!isAudioFileName(ref.src)) problems.push(`${where}: '${ref.src}' is not an audio file name relative to the manifest`);
    if (!(ref.duration > 0)) problems.push(`${where}: duration must be above 0`);
  });
  if (problems.length > 0) return bad(problems.slice(0, 5).join("; "));

  const manifest = value as unknown as Manifest;
  try {
    checkManifest(manifest);
    checkVariantAudio(manifest, "plain");
    checkVariantAudio(manifest, "rich");
  } catch (error) {
    return bad((error as Error).message);
  }
  return manifest;
}

/**
 * Every { src, duration } of a manifest, with a path for messages. An object counts as an audio
 * reference when its `src` is not itself an object: `src` is also a valid node id and reply id, and
 * then it names a node or a reply (an object), not a file.
 */
function visitAudio(value: unknown, visit: (ref: { src: string; duration: number }, where: string) => void, where = ""): void {
  if (!isObject(value) && !Array.isArray(value)) return;
  if (isObject(value) && "src" in value && !isObject(value.src)) {
    visit({ src: String(value.src), duration: Number(value.duration) }, where || "manifest");
    return;
  }
  for (const [key, item] of Object.entries(value)) visitAudio(item, visit, where === "" ? key : `${where}.${key}`);
}

/** Fetch current.json, then the manifest it points to, and check both. */
export async function loadStory(options: LoadOptions): Promise<LoadedStory> {
  const fetchImpl = options.fetch ?? fetch;
  const currentUrl = currentJsonUrl(options.baseUrl, options.storyId, options.origin);
  const current = parseCurrent(await fetchJson(currentUrl, fetchImpl), options.storyId);
  const manifestUrl = new URL(current.manifest, currentUrl).href;
  const manifest = checkManifestShape(await fetchJson(manifestUrl, fetchImpl), options.storyId);
  return storyFromManifest(manifest, manifestUrl);
}

/** A LoadedStory around a checked manifest. Tests build one from the fixture manifest. */
export function storyFromManifest(manifest: Manifest, manifestUrl: string): LoadedStory {
  const audioUrl = (src: string): string => new URL(src, manifestUrl).href;
  return {
    manifest,
    manifestUrl,
    version: manifest.story.version,
    audioUrl,
    upcoming: (nodeId, variant) => upcomingAudio(manifest, nodeId, variant).map(audioUrl),
  };
}

/** Own property only, so ids such as "constructor" never match. */
export function nodeOf(manifest: Manifest, id: string): StoryNode | undefined {
  return Object.hasOwn(manifest.nodes, id) ? manifest.nodes[id] : undefined;
}

/** The audio of one variant: loops and beds exist only in rich, so plain gets undefined. */
export function variantRef(audio: VariantAudio | RichOnlyAudio | undefined, variant: Variant): AudioRef | undefined {
  return (audio as VariantAudio | undefined)?.[variant];
}

/**
 * The node a scene leads to with these flags, as StoryRuntime.segmentEnded() will decide: apply the
 * scene's set and unset, then take the first true transition. The player needs it before the
 * segment ends, to start the loop or the next segment in the segment's tail. END when the story ends.
 */
export function nextNodeAfterScene(manifest: Manifest, sceneId: string, flags: Iterable<string>): string {
  const scene = nodeOf(manifest, sceneId);
  if (scene?.type !== "scene") return END;
  const after = applyFlags(flags, scene.set, scene.unset);
  return scene.next.find((transition) => evalCondition(transition.if, after))?.to ?? END;
}

/**
 * Audio files to prefetch when `nodeId` starts, for one variant (PRD 14.3, 17.1). Most urgent first:
 *   scene   the segment of each next scene; for a next choice its bed (the loop), its reprompt and
 *           the segments of its options, so the branches are ready when the choice appears; for a
 *           next talk its bed, every clip and the segments of its outcomes
 *   choice  the segments of its options
 *   talk    every clip and the segments of its outcomes
 * Every list of branches is cut at MAX_BRANCHES distinct targets. END has no audio.
 */
export function upcomingAudio(manifest: Manifest, nodeId: string, variant: Variant): string[] {
  const files = new Set<string>();
  const add = (audio: VariantAudio | RichOnlyAudio | undefined): void => {
    const ref = variantRef(audio, variant);
    if (ref !== undefined) files.add(ref.src);
  };
  const branches = (targets: readonly string[]): void => {
    for (const target of [...new Set(targets)].filter((id) => id !== END).slice(0, MAX_BRANCHES)) {
      const node = nodeOf(manifest, target);
      if (node?.type === "scene") add(node.audio);
    }
  };
  const talkClips = (talk: Extract<StoryNode, { type: "talk" }>): void => {
    for (const reply of Object.values(talk.replies)) add(reply.audio);
    add(talk.idle?.audio);
    add(talk.thinking.audio);
    add(talk.not_understood.audio);
  };

  const node = nodeOf(manifest, nodeId);
  if (node === undefined) return [];
  if (node.type === "choice") {
    branches(node.options.map((option) => option.to));
  } else if (node.type === "talk") {
    talkClips(node);
    branches(Object.values(node.outcomes));
  } else {
    const targets = [...new Set(node.next.map((transition) => transition.to))].filter((id) => id !== END);
    for (const target of targets.slice(0, MAX_BRANCHES)) {
      const next = nodeOf(manifest, target);
      if (next?.type === "scene") {
        add(next.audio);
      } else if (next?.type === "choice") {
        add(next.bed ?? node.loop);
        add(next.reprompt?.audio);
        branches(next.options.map((option) => option.to));
      } else if (next?.type === "talk") {
        add(next.bed ?? node.loop);
        talkClips(next);
        branches(Object.values(next.outcomes));
      }
    }
  }
  return [...files];
}
