/**
 * lib/player/load.ts: current.json and manifest loading, URL resolution, shape checks, the next node
 * of a scene and the prefetch lists of PRD 14.3.
 */

import { describe, expect, it } from "vitest";
import type { Manifest } from "@/lib/runtime/manifest";
import { StoryRuntime } from "@/lib/runtime/story";
import {
  checkManifestShape,
  currentJsonUrl,
  loadStory,
  nextNodeAfterScene,
  parseCurrent,
  StoryLoadError,
  upcomingAudio,
} from "@/lib/player/load";
import { freshManifest } from "./fixtures/ep00-mini.manifest";

const CURRENT = {
  schema: "earscape.current/1",
  id: "ep00-la-crue",
  version: "0.1.0",
  manifest: "0.1.0/manifest.json",
  published_at: "2026-12-15T10:00:00.000Z",
};

/** A fetch that serves JSON bodies by absolute URL and records what was asked. */
function jsonFetch(files: Record<string, unknown>) {
  const asked: { url: string; init?: RequestInit }[] = [];
  const impl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    asked.push({ url, init });
    if (!(url in files)) return new Response("not found", { status: 404 });
    return Response.json(files[url]);
  }) as typeof fetch;
  return { impl, asked };
}

async function loadError(promise: Promise<unknown>): Promise<StoryLoadError> {
  try {
    await promise;
  } catch (error) {
    if (error instanceof StoryLoadError) return error;
    throw error;
  }
  throw new Error("expected a StoryLoadError");
}

describe("story URLs", () => {
  it("builds current.json under an absolute base URL, with or without a trailing slash", () => {
    const blob = "https://abc.public.blob.vercel-storage.com";
    expect(currentJsonUrl(blob, "ep00-la-crue")).toBe(`${blob}/stories/ep00-la-crue/current.json`);
    expect(currentJsonUrl(`${blob}/`, "ep00-la-crue")).toBe(`${blob}/stories/ep00-la-crue/current.json`);
  });

  it("resolves a base that is a path on the site (npm run dev:story)", () => {
    expect(currentJsonUrl("/dev-story", "ep00-la-crue", "http://localhost:3000")).toBe(
      "http://localhost:3000/dev-story/stories/ep00-la-crue/current.json",
    );
  });

  it("refuses an empty base URL or a story id that is not kebab-case", () => {
    expect(() => currentJsonUrl("", "ep00-la-crue")).toThrow(StoryLoadError);
    expect(() => currentJsonUrl("/dev-story", "../secret")).toThrow("kebab-case");
  });
});

describe("loadStory", () => {
  const base = "https://cdn.test/root";
  const currentUrl = `${base}/stories/ep00-la-crue/current.json`;
  const manifestUrl = `${base}/stories/ep00-la-crue/0.1.0/manifest.json`;

  it("reads current.json, then the manifest it points to, and resolves audio relative to the manifest", async () => {
    const { impl, asked } = jsonFetch({ [currentUrl]: CURRENT, [manifestUrl]: freshManifest() });
    const story = await loadStory({ baseUrl: base, storyId: "ep00-la-crue", fetch: impl });
    expect(asked.map((call) => call.url)).toEqual([currentUrl, manifestUrl]);
    expect(asked[0]?.init?.cache).toBe("no-cache");
    expect(story.manifestUrl).toBe(manifestUrl);
    expect(story.version).toBe("0.1.0");
    expect(story.audioUrl("intro.rich.000000.m4a")).toBe(`${base}/stories/ep00-la-crue/0.1.0/intro.rich.000000.m4a`);
    expect(story.upcoming("path", "plain")).toEqual([
      `${base}/stories/ep00-la-crue/0.1.0/bridge.plain.000000.m4a`,
      `${base}/stories/ep00-la-crue/0.1.0/willows.plain.000000.m4a`,
    ]);
  });

  it("reports a story that is not published", async () => {
    const { impl } = jsonFetch({});
    const error = await loadError(loadStory({ baseUrl: base, storyId: "ep00-la-crue", fetch: impl }));
    expect(error.code).toBe("not_found");
  });

  it("reports a network failure", async () => {
    const impl = (async () => {
      throw new TypeError("Failed to fetch");
    }) as typeof fetch;
    const error = await loadError(loadStory({ baseUrl: base, storyId: "ep00-la-crue", fetch: impl }));
    expect(error.code).toBe("network");
  });

  it("refuses a current.json of another story or pointing outside its folder", () => {
    expect(() => parseCurrent({ ...CURRENT, id: "other" }, "ep00-la-crue")).toThrow("id is not ep00-la-crue");
    expect(() => parseCurrent({ ...CURRENT, manifest: "https://evil.test/manifest.json" }, "ep00-la-crue")).toThrow(
      "relative path",
    );
    expect(() => parseCurrent({ ...CURRENT, manifest: "../0.1.0/manifest.json" }, "ep00-la-crue")).toThrow("relative path");
    expect(() => parseCurrent({ ...CURRENT, schema: "x" }, "ep00-la-crue")).toThrow(StoryLoadError);
    expect(parseCurrent(CURRENT, "ep00-la-crue")).toEqual({ version: "0.1.0", manifest: "0.1.0/manifest.json" });
  });
});

describe("checkManifestShape", () => {
  const shape = (change: (manifest: Manifest & Record<string, unknown>) => void): StoryLoadError => {
    const manifest = freshManifest() as Manifest & Record<string, unknown>;
    change(manifest);
    try {
      checkManifestShape(manifest, "ep00-la-crue");
    } catch (error) {
      if (error instanceof StoryLoadError) return error;
      throw error;
    }
    throw new Error("expected the manifest to be refused");
  };

  it("accepts the fixture manifest", () => {
    expect(checkManifestShape(freshManifest(), "ep00-la-crue").start).toBe("intro");
  });

  it("needs both variants for the A/B test", () => {
    expect(shape((m) => (m.variants = ["rich"])).message).toContain("both variants");
  });

  it("accepts a node id or a reply id named src, which the schema allows", () => {
    const renamed = JSON.parse(
      JSON.stringify(freshManifest()).replaceAll('"end-success"', '"src"').replaceAll('"r_order"', '"src"'),
    ) as Manifest;
    expect(Object.keys(renamed.nodes)).toContain("src");
    const manifest = checkManifestShape(renamed, "ep00-la-crue");
    const talk = manifest.nodes.bastien;
    expect(talk?.type === "talk" && Object.keys(talk.replies)).toContain("src");
  });

  it("still refuses an audio reference without a duration or with a src that is not text", () => {
    const noDuration = shape((m) => {
      const intro = m.nodes.intro;
      if (intro?.type === "scene" && intro.audio.rich) delete (intro.audio.rich as Partial<{ duration: number }>).duration;
    });
    expect(noDuration.message).toContain("intro.audio.rich: duration must be above 0");
    const numberSrc = shape((m) => {
      const intro = m.nodes.intro;
      if (intro?.type === "scene" && intro.audio.rich) (intro.audio.rich as unknown as { src: number }).src = 5;
    });
    expect(numberSrc.message).toContain("intro.audio.rich: '5' is not an audio file name");
  });

  it("refuses an audio name that leaves the story folder", () => {
    const error = shape((m) => {
      const intro = m.nodes.intro;
      if (intro?.type === "scene" && intro.audio.rich) intro.audio.rich.src = "https://evil.test/a.m4a";
    });
    expect(error.code).toBe("invalid_manifest");
    expect(error.message).toContain("intro.audio.rich");
  });

  it("refuses a node of unknown type or a talk without its lists", () => {
    expect(shape((m) => ((m.nodes as Record<string, unknown>).odd = { type: "video" })).message).toContain("odd: unknown node type");
    expect(
      shape((m) => {
        const talk = m.nodes.bastien as unknown as Record<string, unknown>;
        delete talk.tap_options;
      }).message,
    ).toContain("bastien: tap_options must be a list");
  });

  it("runs the runtime checks for both variants", () => {
    const error = shape((m) => {
      const lock = m.nodes.lock;
      if (lock?.type === "scene") delete lock.audio.plain;
    });
    expect(error.message).toContain("lock: no plain audio");
  });

  it("refuses another story's manifest", () => {
    expect(shape((m) => (m.story.id = "ep01")).message).toContain("story.id is not ep00-la-crue");
  });
});

describe("nextNodeAfterScene", () => {
  it("gives the node StoryRuntime goes to, before the segment ends", () => {
    const manifest = freshManifest();
    const runtime = new StoryRuntime(manifest, "rich");
    runtime.start();
    expect(nextNodeAfterScene(manifest, "intro", runtime.snapshot().flags)).toBe("path");
    runtime.segmentEnded("intro");
    runtime.choose(0);
    expect(nextNodeAfterScene(manifest, "bridge", runtime.snapshot().flags)).toBe("lock");
    expect(nextNodeAfterScene(manifest, "end-success", [])).toBe("END");
  });

  it("applies the scene's own set before reading the conditions", () => {
    const manifest = freshManifest();
    const bridge = manifest.nodes.bridge;
    if (bridge?.type !== "scene") throw new Error("fixture");
    bridge.next = [
      { to: "end-success", if: "clue_lantern" },
      { to: "lock", if: null },
    ];
    expect(nextNodeAfterScene(manifest, "bridge", [])).toBe("end-success");
    const runtime = new StoryRuntime(manifest, "plain");
    runtime.start();
    runtime.segmentEnded("intro");
    runtime.choose(0);
    expect(runtime.segmentEnded("bridge")).toEqual([{ kind: "playSegment", node: "end-success" }]);
  });
});

describe("upcomingAudio (prefetch, PRD 14.3 and 17.1)", () => {
  const manifest = freshManifest();

  it("prefetches the loop, the reprompt and both branches while the scene before a choice plays", () => {
    expect(upcomingAudio(manifest, "intro", "rich")).toEqual([
      "intro.loop.rich.000000.flac",
      "path.reprompt.rich.000000.m4a",
      "bridge.rich.000000.m4a",
      "willows.rich.000000.m4a",
    ]);
  });

  it("uses the current variant only: the plain variant has no loop", () => {
    expect(upcomingAudio(manifest, "intro", "plain")).toEqual([
      "path.reprompt.plain.000000.m4a",
      "bridge.plain.000000.m4a",
      "willows.plain.000000.m4a",
    ]);
  });

  it("prefetches the next scene of a scene", () => {
    expect(upcomingAudio(manifest, "bridge", "rich")).toEqual(["lock.rich.000000.m4a"]);
  });

  it("prefetches the bed, every clip of the talk and its three endings while the scene before it plays", () => {
    const files = upcomingAudio(manifest, "lock", "rich");
    expect(files[0]).toBe("lock.loop.rich.000000.flac");
    expect(files).toContain("bastien.r_accept.rich.000000.m4a");
    expect(files).toContain("bastien.idle.rich.000000.m4a");
    expect(files.slice(-3)).toEqual(["end-success.rich.000000.m4a", "end-partial.rich.000000.m4a", "end-failure.rich.000000.m4a"]);
    expect(files.every((file) => file.includes(".rich."))).toBe(true);
  });

  it("prefetches the branches of a choice and of a talk when they start", () => {
    expect(upcomingAudio(manifest, "path", "rich")).toEqual(["bridge.rich.000000.m4a", "willows.rich.000000.m4a"]);
    expect(upcomingAudio(manifest, "bastien", "plain").slice(-3)).toEqual([
      "end-success.plain.000000.m4a",
      "end-partial.plain.000000.m4a",
      "end-failure.plain.000000.m4a",
    ]);
  });

  it("follows at most 3 branches and nothing for END or an unknown node", () => {
    const wide = freshManifest();
    const path = wide.nodes.path;
    if (path?.type !== "choice") throw new Error("fixture");
    path.options = ["bridge", "willows", "lock", "end-success"].map((to) => ({ label: to, to, set: [], unset: [], if: null }));
    expect(upcomingAudio(wide, "path", "plain")).toEqual([
      "bridge.plain.000000.m4a",
      "willows.plain.000000.m4a",
      "lock.plain.000000.m4a",
    ]);
    expect(upcomingAudio(manifest, "end-success", "rich")).toEqual([]);
    expect(upcomingAudio(manifest, "nowhere", "rich")).toEqual([]);
  });
});
