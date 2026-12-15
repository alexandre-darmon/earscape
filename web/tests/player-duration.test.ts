/**
 * lib/player/duration.ts: the « environ N minutes » of the Accueil screen, from the manifest.
 */

import { describe, expect, it } from "vitest";
import { longestPathSeconds, SCREENS_SECONDS, sessionMinutes } from "@/lib/player/duration";
import type { ChoiceNode, Manifest } from "@/lib/runtime/manifest";
import { freshManifest } from "./fixtures/ep00-mini.manifest";

describe("session duration", () => {
  it("adds the longest scene of each branch and every talk turn with the longest reply", () => {
    const manifest = freshManifest();
    // plain: intro 47.3 + willows 35.5 + lock 22.4 + 3 turns x r_accept 8.8 + end-success 28.0
    expect(longestPathSeconds(manifest, "plain")).toBeCloseTo(159.6, 6);
    // rich: intro 52.1 + willows 41.0 + lock 25.9 + 3 x 8.8 + end-success 34.5
    expect(longestPathSeconds(manifest, "rich")).toBeCloseTo(179.9, 6);
  });

  it("rounds both versions and the screens up to whole minutes", () => {
    expect(SCREENS_SECONDS).toBe(90);
    expect(sessionMinutes(freshManifest())).toBe(8);
  });

  it("stops on a loop back through a choice instead of counting it forever", () => {
    const manifest: Manifest = freshManifest();
    const path = manifest.nodes.path as ChoiceNode;
    path.options.push({ label: "Revenir au début", to: "intro", set: [], unset: [], if: null });
    expect(longestPathSeconds(manifest, "plain")).toBeCloseTo(159.6, 6);
  });

  it("counts a missing audio of a variant as zero instead of failing", () => {
    const manifest = freshManifest();
    const intro = manifest.nodes.intro;
    if (intro?.type !== "scene") throw new Error("fixture changed");
    delete intro.audio.rich;
    expect(longestPathSeconds(manifest, "rich")).toBeCloseTo(179.9 - 52.1, 6);
  });
});
