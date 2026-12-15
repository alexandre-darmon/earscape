/** The published manifest as /api/talk reads it (lib/server/story.ts): fetch, disk, cache, errors. */

import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { clearManifestCache, getPublishedManifest, MANIFEST_TTL_MS, STORY_FETCH_TIMEOUT_MS, StoryUnavailableError } from "@/lib/server/story";
import { freshManifest } from "./fixtures/ep00-mini.manifest";
import { BLOB, CURRENT, CURRENT_URL, fakeNetwork, MANIFEST_URL } from "./helpers/talk";

const settings = { baseUrl: BLOB, storyId: "ep00-la-crue" };

beforeEach(() => clearManifestCache());
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function failure(promise: Promise<unknown>): Promise<StoryUnavailableError> {
  const error = await promise.then(
    () => null,
    (caught: unknown) => caught,
  );
  expect(error).toBeInstanceOf(StoryUnavailableError);
  return error as StoryUnavailableError;
}

describe("getPublishedManifest from a URL", () => {
  it("reads current.json, then the manifest it points to", async () => {
    const network = fakeNetwork();
    const manifest = await getPublishedManifest(settings);
    expect(manifest.nodes.bastien?.type).toBe("talk");
    expect(network.urls()).toEqual([CURRENT_URL, MANIFEST_URL]);
  });

  it("keeps the manifest for 60 seconds, and shares one load between calls", async () => {
    const network = fakeNetwork();
    let now = 1_000_000;
    const options = { now: () => now };
    await Promise.all([getPublishedManifest(settings, options), getPublishedManifest(settings, options)]);
    now += MANIFEST_TTL_MS - 1;
    await getPublishedManifest(settings, options);
    expect(network.urls()).toHaveLength(2);
    now += 1;
    await getPublishedManifest(settings, options);
    expect(network.urls()).toHaveLength(4);
  });

  it("does not keep a failure: the next call tries again", async () => {
    const network = fakeNetwork();
    network.fetch.mockImplementationOnce(async () => new Response("", { status: 503 }));
    const error = await failure(getPublishedManifest(settings));
    expect(error.message).toContain("http_error");
    expect((await getPublishedManifest(settings)).story.id).toBe("ep00-la-crue");
  });

  it("refuses a missing base URL, a wrong story and a broken manifest", async () => {
    const network = fakeNetwork();
    expect((await failure(getPublishedManifest({ baseUrl: "", storyId: "ep00-la-crue" }))).message).toContain("STORY_BASE_URL");
    expect((await failure(getPublishedManifest({ baseUrl: BLOB, storyId: "ep01-autre" }))).message).toContain("not_found");
    network.manifest = { ...network.manifest, nodes: {} };
    expect((await failure(getPublishedManifest(settings))).message).toContain("invalid_manifest");
  });

  it("gives up on a file after 5 seconds", async () => {
    vi.useFakeTimers();
    const network = fakeNetwork();
    network.fetch.mockImplementation(() => new Promise<Response>(() => {}));
    const check = failure(getPublishedManifest(settings));
    await vi.advanceTimersByTimeAsync(STORY_FETCH_TIMEOUT_MS);
    expect((await check).message).toContain("network");
  });
});

describe("getPublishedManifest from public/ (STORY_BASE_URL=/dev-story)", () => {
  const root = mkdtempSync(path.join(tmpdir(), "earscape-public-"));
  const folder = path.join(root, "dev-story", "stories", "ep00-la-crue");
  mkdirSync(path.join(folder, "0.1.0"), { recursive: true });
  writeFileSync(path.join(folder, "current.json"), JSON.stringify(CURRENT));
  writeFileSync(path.join(folder, "0.1.0", "manifest.json"), JSON.stringify(freshManifest()));
  writeFileSync(path.join(root, "secret.json"), "{}");
  afterAll(() => rmSync(root, { recursive: true, force: true }));

  it("reads the files from disk, without any request", async () => {
    const network = fakeNetwork();
    const manifest = await getPublishedManifest({ baseUrl: "/dev-story", storyId: "ep00-la-crue" }, { publicDir: root });
    expect(manifest.story.id).toBe("ep00-la-crue");
    expect(network.fetch).not.toHaveBeenCalled();
  });

  it("never reads outside the public folder", async () => {
    fakeNetwork();
    // An encoded "/" survives URL parsing: "/a%2F..%2F.." would reach dev-story/ from dev-story/inner/.
    const inner = path.join(root, "dev-story", "inner");
    mkdirSync(inner, { recursive: true });
    const error = await failure(getPublishedManifest({ baseUrl: "/a%2F..%2F..", storyId: "ep00-la-crue" }, { publicDir: inner }));
    expect(error.message).toContain("not_found");
    expect((await getPublishedManifest({ baseUrl: "/", storyId: "ep00-la-crue" }, { publicDir: path.join(root, "dev-story") })).story.id).toBe(
      "ep00-la-crue",
    );
  });
});
