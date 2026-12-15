/**
 * Which files of dist/<id>/ the player needs, and where they go (PRD 13.7, 13.8).
 *
 * Shared by scripts/upload.ts (Vercel Blob) and scripts/dev-story.ts (web/public/dev-story).
 * Published: manifest.json and the audio files it points to (the `src` of its audio references),
 * nothing else. Everything else in the folder stays on the owner's Mac: review.html and its takes,
 * casting candidates, reports, audio of older renders and hidden files. A manifest that points to
 * a missing file, or to anything but a plain relative .m4a or .flac name, stops the publish.
 */

import { existsSync, lstatSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

export const CURRENT_SCHEMA = "earscape.current/1";

/** current.json: points the player to the published version (paths relative to its folder). */
export interface CurrentPointer {
  schema: typeof CURRENT_SCHEMA;
  id: string;
  version: string;
  manifest: string;
  published_at: string;
}

export const MANIFEST_SCHEMA = "earscape.manifest/1";
/** Segments and talk clips are AAC, loops are FLAC (PRD 13.5.7, D14). */
const AUDIO_EXTENSIONS = [".m4a", ".flac"];

/** A plain audio file name relative to the manifest: no "..", no absolute path or URL, no hidden part. */
function isAudioFileName(src: string): boolean {
  if (!AUDIO_EXTENSIONS.includes(path.posix.extname(src).toLowerCase())) return false;
  return src.split("/").every((part) => part !== "" && !part.startsWith(".") && !/[\\:?#]/.test(part));
}

/** Every audio file a manifest points to: the `src` of each `{ src, duration }`, once each, sorted. */
export function manifestFiles(manifest: unknown): string[] {
  const files = new Set<string>();
  const visit = (value: unknown): void => {
    if (typeof value !== "object" || value === null) return;
    const record = value as Record<string, unknown>;
    if (typeof record.src === "string" && typeof record.duration === "number") {
      if (!isAudioFileName(record.src)) {
        throw new Error(`manifest.json: '${record.src}' is not an audio file name relative to the manifest`);
      }
      files.add(record.src);
    }
    for (const item of Object.values(record)) visit(item);
  };
  visit(manifest);
  return [...files].sort();
}

/** manifest.json and every file it points to, relative paths with forward slashes, sorted. */
export function listPublishedFiles(dir: string): string[] {
  const files = manifestFiles(readManifest(dir));
  for (const file of files) {
    const full = path.join(dir, ...file.split("/"));
    // lstat: a symbolic link is refused, so nothing outside the folder is ever uploaded.
    if (!existsSync(full) || !lstatSync(full).isFile()) {
      throw new Error(`manifest.json points to ${file}, which is not in ${dir}: render the story again`);
    }
  }
  return ["manifest.json", ...files].sort();
}

const CONTENT_TYPES: Record<string, string> = {
  ".m4a": "audio/mp4",
  ".flac": "audio/flac",
  ".json": "application/json",
  ".vtt": "text/vtt",
  ".txt": "text/plain; charset=utf-8",
};

export function contentTypeFor(file: string): string {
  return CONTENT_TYPES[path.extname(file).toLowerCase()] ?? "application/octet-stream";
}

/** The Blob path of a published file: stories/<id>/<version>/<file>. */
export function storyPath(id: string, version: string, relativePath: string): string {
  return `stories/${id}/${version}/${relativePath}`;
}

export function currentPath(id: string): string {
  return `stories/${id}/current.json`;
}

export function currentPointer(id: string, version: string, publishedAt: Date): CurrentPointer {
  return { schema: CURRENT_SCHEMA, id, version, manifest: `${version}/manifest.json`, published_at: publishedAt.toISOString() };
}

/** The patterns of story.id and story.version in spec/manifest.schema.json. */
const ID = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const VERSION = /^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$/;

/** Parse dist/<id>/manifest.json and check its format. Throws with a clear message. */
export function readManifest(dir: string): { schema?: unknown; story?: { id?: unknown; version?: unknown } } {
  const file = path.join(dir, "manifest.json");
  if (!existsSync(file) || !statSync(file).isFile()) throw new Error(`${file} not found: render the story first`);
  let manifest: unknown;
  try {
    manifest = JSON.parse(readFileSync(file, "utf8"));
  } catch {
    throw new Error(`${file} is not valid JSON: render the story again`);
  }
  if (typeof manifest !== "object" || manifest === null || (manifest as { schema?: unknown }).schema !== MANIFEST_SCHEMA) {
    throw new Error(`${file} is not a ${MANIFEST_SCHEMA} manifest`);
  }
  return manifest as { schema?: unknown; story?: { id?: unknown; version?: unknown } };
}

/** Read story.id and story.version from dist/<id>/manifest.json. Throws with a clear message. */
export function readManifestInfo(dir: string): { id: string; version: string } {
  const file = path.join(dir, "manifest.json");
  const manifest = readManifest(dir);
  const id = manifest.story?.id;
  const version = manifest.story?.version;
  if (typeof id !== "string" || !ID.test(id)) throw new Error(`${file}: story.id is missing or not kebab-case`);
  if (typeof version !== "string" || !VERSION.test(version)) throw new Error(`${file}: story.version is not a semantic version`);
  return { id, version };
}

/** Check the arguments of a publish against the manifest, so a wrong folder is never uploaded. */
export function checkStoryArgs(dir: string, id: string, version: string): void {
  if (!ID.test(id)) throw new Error(`--id '${id}' is not kebab-case`);
  if (!VERSION.test(version)) throw new Error(`--version '${version}' is not a semantic version`);
  const manifest = readManifestInfo(dir);
  if (manifest.id !== id || manifest.version !== version) {
    throw new Error(`the manifest in ${dir} is ${manifest.id} ${manifest.version}, not ${id} ${version}`);
  }
}
