/**
 * scripts/upload.ts, scripts/dev-story.ts and scripts/env.ts (PRD 13.8): which files are published,
 * where they go and in which order, without any network call.
 */

import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { copyDevStory } from "@/scripts/dev-story";
import { parseArgs, parseEnvFile, readSetting } from "@/scripts/env";
import { parseReportArgs } from "@/scripts/report";
import { contentTypeFor, listPublishedFiles, manifestFiles } from "@/scripts/story-files";
import { baseUrlFrom, planUpload, uploadPlan, type PutFunction } from "@/scripts/upload";

const NOW = new Date(Date.UTC(2026, 11, 20, 10, 0, 0));
let temp: string;
let dist: string;

function write(file: string, content = "x") {
  const full = path.join(dist, file);
  mkdirSync(path.dirname(full), { recursive: true });
  writeFileSync(full, content);
}

/** A shortened manifest of the reference story: one scene with its loop, a reprompt and a talk reply. */
function manifest(srcs: { reply?: string; version?: string; schema?: string } = {}) {
  const audio = (src: string, duration = 2) => ({ src, duration });
  return {
    schema: srcs.schema ?? "earscape.manifest/1",
    story: { id: "ep00-la-crue", title: "La crue", lang: "fr", version: srcs.version ?? "0.1.0", rendered_at: "2026-12-20T10:00:00Z" },
    nodes: {
      intro: {
        type: "scene",
        audio: { plain: audio("intro.plain.81c2d0.m4a", 47.3), rich: audio("intro.rich.3f9a1c.m4a", 52.1) },
        loop: { rich: audio("intro.loop.rich.c07e11.flac", 20) },
        captions: { rich: [{ t: 0, d: 4, who: "NARRATOR", text: "src" }] },
      },
      path: { type: "choice", reprompt: { after: 30, audio: { rich: audio("path.reprompt.rich.5d1e2f.m4a") } } },
      bastien: {
        type: "talk",
        replies: { src: { text: "Non.", audio: { rich: audio(srcs.reply ?? "talk/bastien.src.rich.aa11bb.m4a") } } },
      },
    },
  };
}

beforeEach(() => {
  temp = mkdtempSync(path.join(os.tmpdir(), "earscape-scripts-"));
  dist = path.join(temp, "dist", "ep00-la-crue");
  write("manifest.json", JSON.stringify(manifest()));
  write("intro.plain.81c2d0.m4a");
  write("intro.rich.3f9a1c.m4a");
  write("intro.loop.rich.c07e11.flac");
  write("path.reprompt.rich.5d1e2f.m4a");
  write("talk/bastien.src.rich.aa11bb.m4a");
  // Not referenced by the manifest: an older render, review and casting takes, reports, hidden files.
  write("intro.rich.000000.m4a");
  write("review.html");
  write("review/takes/intro-1.m4a");
  write("cast/BASTIEN-candidate-1.m4a");
  write("takes/intro-1.wav");
  write("eval-report.json");
  write("eval-report.md");
  write("render-report.json");
  write(".DS_Store");
});

afterEach(() => {
  rmSync(temp, { recursive: true, force: true });
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

const PUBLISHED = [
  "intro.loop.rich.c07e11.flac",
  "intro.plain.81c2d0.m4a",
  "intro.rich.3f9a1c.m4a",
  "manifest.json",
  "path.reprompt.rich.5d1e2f.m4a",
  "talk/bastien.src.rich.aa11bb.m4a",
];

describe("file selection", () => {
  it("publishes the manifest and the audio files it points to, and nothing else", () => {
    expect(listPublishedFiles(dist)).toEqual(PUBLISHED);
    expect(manifestFiles(manifest())).toEqual(PUBLISHED.filter((file) => file !== "manifest.json"));
  });

  it("refuses a manifest that points to a missing file", () => {
    rmSync(path.join(dist, "path.reprompt.rich.5d1e2f.m4a"));
    expect(() => listPublishedFiles(dist)).toThrow("path.reprompt.rich.5d1e2f.m4a, which is not in");
  });

  it.each(["../secret.m4a", "/etc/passwd", "https://cdn.example.org/a.m4a", "talk\\a.m4a", "./a.m4a", "talk//a.m4a", ".hidden.m4a", "review.html", "render-report.json"])(
    "refuses a manifest that points to %s",
    (src) => {
      write("manifest.json", JSON.stringify(manifest({ reply: src })));
      expect(() => listPublishedFiles(dist)).toThrow("is not an audio file name relative to the manifest");
    },
  );

  it("refuses a manifest of another format", () => {
    write("manifest.json", JSON.stringify(manifest({ schema: "earscape.manifest/2" })));
    expect(() => planUpload({ dir: dist, id: "ep00-la-crue", version: "0.1.0" })).toThrow("earscape.manifest/1");
    write("manifest.json", "{not json");
    expect(() => planUpload({ dir: dist, id: "ep00-la-crue", version: "0.1.0" })).toThrow("is not valid JSON");
  });

  it("gives each file its content type", () => {
    expect(contentTypeFor("talk/bastien.src.rich.aa11bb.m4a")).toBe("audio/mp4");
    expect(contentTypeFor("intro.rich.3f9a1c.m4a")).toBe("audio/mp4");
    expect(contentTypeFor("intro.loop.rich.c07e11.FLAC")).toBe("audio/flac");
    expect(contentTypeFor("manifest.json")).toBe("application/json");
    expect(contentTypeFor("notes.bin")).toBe("application/octet-stream");
  });
});

describe("upload.ts", () => {
  it("plans every file under stories/<id>/<version>/ and current.json last", () => {
    const plan = planUpload({ dir: dist, id: "ep00-la-crue", version: "0.1.0", now: NOW });
    expect(plan.map((item) => item.pathname)).toEqual([
      ...PUBLISHED.map((file) => `stories/ep00-la-crue/0.1.0/${file}`),
      "stories/ep00-la-crue/current.json",
    ]);
    expect(plan.find((item) => item.pathname.endsWith(".flac"))).toMatchObject({ contentType: "audio/flac", local: path.join(dist, "intro.loop.rich.c07e11.flac") });
    expect(plan.find((item) => item.pathname.endsWith("manifest.json"))?.cacheControlMaxAge).toBe(60);
    expect(plan.find((item) => item.pathname.endsWith(".m4a"))?.cacheControlMaxAge).toBeUndefined();

    const current = plan.at(-1);
    expect(current).toMatchObject({ local: null, contentType: "application/json", cacheControlMaxAge: 60 });
    expect(JSON.parse(current?.body ?? "")).toEqual({
      schema: "earscape.current/1",
      id: "ep00-la-crue",
      version: "0.1.0",
      manifest: "0.1.0/manifest.json",
      published_at: "2026-12-20T10:00:00.000Z",
    });
  });

  it("refuses a folder whose manifest does not match the arguments", () => {
    expect(() => planUpload({ dir: dist, id: "ep00-la-crue", version: "0.2.0" })).toThrow("not ep00-la-crue 0.2.0");
    expect(() => planUpload({ dir: dist, id: "other", version: "0.1.0" })).toThrow("not other 0.1.0");
    expect(() => planUpload({ dir: dist, id: "Bad Id", version: "0.1.0" })).toThrow("kebab-case");
    expect(() => planUpload({ dir: dist, id: "ep00-la-crue", version: "1" })).toThrow("semantic version");
    expect(() => planUpload({ dir: dist, id: "ep00-la-crue", version: "0.1.0+build" })).toThrow("semantic version");
    expect(() => planUpload({ dir: path.join(temp, "missing"), id: "ep00-la-crue", version: "0.1.0" })).toThrow("render the story first");
  });

  it("uploads public files without random suffix, then current.json once every file is up", async () => {
    const calls: { pathname: string; options: Parameters<PutFunction>[2]; size: number }[] = [];
    let inFlight = 0;
    let maxInFlight = 0;
    const fakePut: PutFunction = async (pathname, body, options) => {
      inFlight += 1;
      maxInFlight = Math.max(maxInFlight, inFlight);
      await new Promise((resolve) => setTimeout(resolve, 5));
      calls.push({ pathname, options, size: body.length });
      inFlight -= 1;
      return { url: `https://abc123.public.blob.vercel-storage.com/${pathname}` };
    };
    vi.spyOn(console, "log").mockImplementation(() => {});
    const plan = planUpload({ dir: dist, id: "ep00-la-crue", version: "0.1.0", now: NOW });
    const urls = await uploadPlan(plan, "vercel_blob_rw_test", fakePut);

    expect(calls).toHaveLength(plan.length);
    expect(calls.at(-1)?.pathname).toBe("stories/ep00-la-crue/current.json");
    expect(maxInFlight).toBeGreaterThan(1);
    expect(maxInFlight).toBeLessThanOrEqual(4);
    for (const call of calls) {
      expect(call.options).toMatchObject({ access: "public", addRandomSuffix: false, allowOverwrite: true, token: "vercel_blob_rw_test" });
    }
    expect(urls.at(-1)).toBe("https://abc123.public.blob.vercel-storage.com/stories/ep00-la-crue/current.json");
    expect(baseUrlFrom(urls.at(-1) ?? "", "ep00-la-crue")).toBe("https://abc123.public.blob.vercel-storage.com");
  });
});

describe("dev-story.ts", () => {
  it("copies the published files and writes current.json, removing stale files of the version", () => {
    const target = path.join(temp, "public", "dev-story");
    const stale = path.join(target, "stories", "ep00-la-crue", "0.1.0", "old.m4a");
    mkdirSync(path.dirname(stale), { recursive: true });
    writeFileSync(stale, "old");

    const result = copyDevStory({ source: dist, target, now: NOW });
    expect(result).toMatchObject({ id: "ep00-la-crue", version: "0.1.0" });
    expect(result.written).toEqual([...PUBLISHED.map((file) => `stories/ep00-la-crue/0.1.0/${file}`), "stories/ep00-la-crue/current.json"]);
    expect(existsSync(stale)).toBe(false);
    for (const file of ["review.html", "intro.rich.000000.m4a", "cast/BASTIEN-candidate-1.m4a"]) {
      expect(existsSync(path.join(target, "stories", "ep00-la-crue", "0.1.0", file)), file).toBe(false);
    }
    const current = JSON.parse(readFileSync(path.join(target, "stories", "ep00-la-crue", "current.json"), "utf8")) as Record<string, string>;
    expect(current.manifest).toBe("0.1.0/manifest.json");
  });

  it("leaves the last copy in place when the render is broken", () => {
    const target = path.join(temp, "public", "dev-story");
    copyDevStory({ source: dist, target, now: NOW });
    rmSync(path.join(dist, "intro.rich.3f9a1c.m4a"));
    expect(() => copyDevStory({ source: dist, target, now: NOW })).toThrow("intro.rich.3f9a1c.m4a, which is not in");
    expect(existsSync(path.join(target, "stories", "ep00-la-crue", "0.1.0", "intro.rich.3f9a1c.m4a"))).toBe(true);
  });

  it("writes into a folder that git ignores", () => {
    const gitignore = readFileSync(fileURLToPath(new URL("../../.gitignore", import.meta.url)), "utf8");
    expect(gitignore.split("\n")).toContain("web/public/dev-story/");
  });
});

describe("env.ts and arguments", () => {
  it("reads KEY=value lines with comments and quotes", () => {
    const values = parseEnvFile(`# comment\nA=1\nexport B="two words"\nC='{"k":"T01"}'\nD=plain # note\n\nbad line\n`);
    expect([...values]).toEqual([
      ["A", "1"],
      ["B", "two words"],
      ["C", '{"k":"T01"}'],
      ["D", "plain"],
    ]);
  });

  it("prefers the environment, then the files in order", () => {
    const first = path.join(temp, "first.env");
    const second = path.join(temp, "second.env");
    writeFileSync(first, "TOKEN=\n");
    writeFileSync(second, "TOKEN=from-second\n");
    vi.stubEnv("TOKEN", "");
    expect(readSetting("TOKEN", [first, second])?.value).toBe("from-second");
    expect(readSetting("TOKEN", [path.join(temp, "none.env")])).toBeNull();
    vi.stubEnv("TOKEN", "from-env");
    expect(readSetting("TOKEN", [first, second])).toEqual({ value: "from-env", source: "environment" });
  });

  it("parses the report arguments", () => {
    expect(parseArgs(["--test", "1", "--dry-run", "--id=x"])).toEqual(new Map<string, string | true>([["test", "1"], ["dry-run", true], ["id", "x"]]));
    expect(parseReportArgs(["--test", "2", "--since", "2026-12-18"])).toEqual({ test: 2, since: new Date("2026-12-18") });
    expect(parseReportArgs(["--test", "1"])).toEqual({ test: 1, since: null });
    expect(() => parseReportArgs([])).toThrow("--test must be 1 or 2");
    expect(() => parseReportArgs(["--test", "1", "--since", "yesterday"])).toThrow("--since");
    expect(() => parseReportArgs(["--test", "1", "--verbose"])).toThrow("unknown option");
  });
});
