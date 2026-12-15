/**
 * Serve a local render to the development player, without Vercel Blob.
 *
 *   npm run dev:story [-- --id ep00-la-crue]
 *
 * The story is --id, else STORY_ID (environment, web/.env.local or .env), else ep00-la-crue.
 * Copies the published files of ../dist/<id>/ (the same selection as upload.ts) into
 * web/public/dev-story/stories/<id>/<version>/, writes web/public/dev-story/stories/<id>/current.json,
 * and prints the STORY_BASE_URL to use. web/public/dev-story/ is ignored by git.
 */

import { copyFileSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { isMain, parseArgs, readSetting, REPO_DIR, WEB_DIR } from "./env";
import { currentPath, currentPointer, listPublishedFiles, readManifestInfo, storyPath } from "./story-files";

export const DEV_STORY_DIR = path.join(WEB_DIR, "public", "dev-story");

/** Copy a render into a dev-story folder. Returns the files written, relative to `target`. */
export function copyDevStory(options: { source: string; target: string; now?: Date }): { id: string; version: string; written: string[] } {
  const { id, version } = readManifestInfo(options.source);
  // Listed (and checked) before anything is deleted, so a broken render leaves the last copy in place.
  const files = listPublishedFiles(options.source);
  const versionDir = path.join(options.target, "stories", id, version);
  rmSync(versionDir, { recursive: true, force: true });

  const written: string[] = [];
  for (const file of files) {
    const relative = storyPath(id, version, file);
    const destination = path.join(options.target, ...relative.split("/"));
    mkdirSync(path.dirname(destination), { recursive: true });
    copyFileSync(path.join(options.source, ...file.split("/")), destination);
    written.push(relative);
  }

  const pointer = currentPointer(id, version, options.now ?? new Date());
  const pointerPath = currentPath(id);
  writeFileSync(path.join(options.target, ...pointerPath.split("/")), `${JSON.stringify(pointer, null, 2)}\n`);
  written.push(pointerPath);
  return { id, version, written };
}

function main(argv: readonly string[]): number {
  const args = parseArgs(argv);
  for (const name of args.keys()) {
    if (name !== "id") throw new Error(`unknown option --${name}`);
  }
  const idArg = args.get("id");
  const setting = readSetting("STORY_ID", [path.join(WEB_DIR, ".env.local"), path.join(REPO_DIR, ".env")]);
  const id = typeof idArg === "string" && idArg !== "" ? idArg : (setting?.value ?? "ep00-la-crue");
  const source = path.join(REPO_DIR, "dist", id);

  const manifest = readManifestInfo(source);
  if (manifest.id !== id) throw new Error(`${source}/manifest.json is the story ${manifest.id}, not ${id}`);
  const result = copyDevStory({ source, target: DEV_STORY_DIR });
  for (const file of result.written) console.log(`wrote ${path.relative(REPO_DIR, path.join(DEV_STORY_DIR, file))}`);
  console.log(`copied ${result.written.length - 1} files of ${result.id} ${result.version}`);
  console.log(`set STORY_BASE_URL=/dev-story and STORY_ID=${result.id} in web/.env.local, then run npm run dev`);
  return 0;
}

if (isMain(import.meta.url)) {
  try {
    process.exit(main(process.argv.slice(2)));
  } catch (error) {
    console.error(`dev:story: error: ${error instanceof Error ? error.message : String(error)}`);
    process.exit(1);
  }
}
