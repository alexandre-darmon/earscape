/**
 * Upload a rendered story to Vercel Blob (PRD 13.8). `immerscore publish` runs it:
 *
 *   npx tsx web/scripts/upload.ts --dir dist/ep00-la-crue --id ep00-la-crue --version 0.1.0 [--dry-run]
 *
 * 1. Checks that dist/<id>/manifest.json has this id and version, and that every audio file it
 *    points to is in the folder.
 * 2. Uploads manifest.json and those audio files, nothing else (see story-files.ts), to
 *    stories/<id>/<version>/, public, without a random suffix, overwriting a file of the same name.
 * 3. Then, and only then, writes stories/<id>/current.json, so the player switches to the new
 *    version once all of its files are online.
 * 4. Prints every URL and the base URL to set as STORY_BASE_URL.
 *
 * BLOB_READ_WRITE_TOKEN comes from the environment, the repository's .env or web/.env.local.
 * With --dry-run, nothing is uploaded and no token is needed.
 */

import { readFileSync } from "node:fs";
import path from "node:path";
import { put } from "@vercel/blob";
import { isMain, parseArgs, readSetting, REPO_DIR, WEB_DIR } from "./env";
import { checkStoryArgs, contentTypeFor, currentPath, currentPointer, listPublishedFiles, storyPath } from "./story-files";

/** Files whose content can change under the same name are cached for one minute only. */
const SHORT_CACHE_SECONDS = 60;
const PARALLEL_UPLOADS = 4;

export interface PlannedUpload {
  /** Absolute path on disk, or null for current.json (built in memory). */
  local: string | null;
  pathname: string;
  contentType: string;
  /** Seconds; undefined keeps the Blob default (one month), fine for content-hashed audio names. */
  cacheControlMaxAge?: number;
  body?: string;
}

/** Everything to upload, current.json last. Reads the folder listing and the manifest, no network. */
export function planUpload(options: { dir: string; id: string; version: string; now?: Date }): PlannedUpload[] {
  const dir = path.resolve(options.dir);
  checkStoryArgs(dir, options.id, options.version);
  const files = listPublishedFiles(dir).map(
    (file): PlannedUpload => ({
      local: path.join(dir, file),
      pathname: storyPath(options.id, options.version, file),
      contentType: contentTypeFor(file),
      ...(file === "manifest.json" ? { cacheControlMaxAge: SHORT_CACHE_SECONDS } : {}),
    }),
  );
  const pointer = currentPointer(options.id, options.version, options.now ?? new Date());
  files.push({
    local: null,
    pathname: currentPath(options.id),
    contentType: "application/json",
    cacheControlMaxAge: SHORT_CACHE_SECONDS,
    body: `${JSON.stringify(pointer, null, 2)}\n`,
  });
  return files;
}

/** The STORY_BASE_URL for a story: the URL of its current.json without `/stories/<id>/current.json`. */
export function baseUrlFrom(currentUrl: string, id: string): string {
  const suffix = `/${currentPath(id)}`;
  return currentUrl.endsWith(suffix) ? currentUrl.slice(0, -suffix.length) : new URL(currentUrl).origin;
}

export type PutFunction = (
  pathname: string,
  body: Buffer | string,
  options: {
    access: "public";
    addRandomSuffix: false;
    allowOverwrite: true;
    contentType: string;
    cacheControlMaxAge?: number;
    token: string;
  },
) => Promise<{ url: string }>;

/** Upload the plan: story files a few at a time, then current.json alone. Returns the URLs in plan order. */
export async function uploadPlan(plan: PlannedUpload[], token: string, putFile: PutFunction = put as PutFunction): Promise<string[]> {
  const send = async (item: PlannedUpload) => {
    const body = item.local === null ? (item.body ?? "") : readFileSync(item.local);
    const result = await putFile(item.pathname, body, {
      access: "public",
      addRandomSuffix: false,
      allowOverwrite: true,
      contentType: item.contentType,
      token,
      ...(item.cacheControlMaxAge === undefined ? {} : { cacheControlMaxAge: item.cacheControlMaxAge }),
    });
    console.log(result.url);
    return result.url;
  };

  const files = plan.slice(0, -1);
  const pointer = plan.at(-1);
  const urls: string[] = new Array<string>(files.length);
  let next = 0;
  const worker = async () => {
    while (next < files.length) {
      const index = next++;
      urls[index] = await send(files[index] as PlannedUpload);
    }
  };
  await Promise.all(Array.from({ length: Math.min(PARALLEL_UPLOADS, files.length) }, worker));
  if (pointer !== undefined) urls.push(await send(pointer));
  return urls;
}

async function main(argv: readonly string[]): Promise<number> {
  const args = parseArgs(argv);
  for (const name of args.keys()) {
    if (!["dir", "id", "version", "dry-run"].includes(name)) throw new Error(`unknown option --${name}`);
  }
  const [dir, id, version] = (["dir", "id", "version"] as const).map((name) => {
    const value = args.get(name);
    if (typeof value !== "string" || value === "") throw new Error(`--${name} is required`);
    return value;
  }) as [string, string, string];

  const plan = planUpload({ dir, id, version });
  if (args.get("dry-run") === true) {
    for (const item of plan) console.log(`would upload ${item.pathname} (${item.contentType})`);
    console.log(`dry run: ${plan.length} files, nothing uploaded`);
    return 0;
  }

  const token = readSetting("BLOB_READ_WRITE_TOKEN", [path.join(REPO_DIR, ".env"), path.join(WEB_DIR, ".env.local")]);
  if (token === null) throw new Error("BLOB_READ_WRITE_TOKEN is not set (environment, .env or web/.env.local)");

  console.log(`uploading ${plan.length} files of ${id} ${version} to Vercel Blob`);
  const urls = await uploadPlan(plan, token.value);
  const currentUrl = urls.at(-1) ?? "";
  console.log(`uploaded ${urls.length} files`);
  console.log(`STORY_BASE_URL=${baseUrlFrom(currentUrl, id)}`);
  return 0;
}

if (isMain(import.meta.url)) {
  main(process.argv.slice(2)).then(
    (code) => process.exit(code),
    (error: unknown) => {
      console.error(`upload: error: ${error instanceof Error ? error.message : String(error)}`);
      process.exit(1);
    },
  );
}
