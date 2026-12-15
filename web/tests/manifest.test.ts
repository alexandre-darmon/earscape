import Ajv2020 from "ajv/dist/2020";
import addFormats from "ajv-formats";
import { describe, expect, it } from "vitest";
import { fixtureManifest, freshManifest } from "./fixtures/ep00-mini.manifest";
import { readSpec } from "./spec";

const ajv = new Ajv2020({ allErrors: true, strict: true, allowUnionTypes: true });
addFormats(ajv);
const validate = ajv.compile(readSpec<object>("manifest.schema.json"));

function errors(data: unknown): string {
  return validate(data) ? "" : ajv.errorsText(validate.errors);
}

describe("spec/manifest.schema.json", () => {
  it("accepts the fixture manifest, as written to JSON", () => {
    expect(errors(JSON.parse(JSON.stringify(fixtureManifest)))).toBe("");
  });

  it("accepts a choice without reprompt and a talk without idle", () => {
    const manifest = freshManifest();
    const path = manifest.nodes.path;
    const talk = manifest.nodes.bastien;
    if (path?.type !== "choice" || talk?.type !== "talk") throw new Error("fixture changed");
    path.reprompt = null;
    talk.idle = null;
    expect(errors(manifest)).toBe("");
  });

  it("accepts a plain-only render without loops", () => {
    const manifest = freshManifest();
    manifest.variants = ["plain"];
    for (const node of Object.values(manifest.nodes)) {
      if (node.type === "scene") {
        delete node.audio.rich;
        delete node.loop;
      } else {
        delete node.bed;
      }
    }
    expect(errors(manifest)).toBe("");
  });

  it("rejects a field the contract does not define", () => {
    const manifest = freshManifest() as unknown as { nodes: Record<string, Record<string, unknown>> };
    const intro = manifest.nodes.intro;
    if (intro === undefined) throw new Error("fixture changed");
    intro.autoplay = true;
    expect(errors(manifest)).not.toBe("");
  });

  it("rejects a bad rendered_at date and an unknown outcome", () => {
    const manifest = freshManifest();
    manifest.story.rendered_at = "yesterday";
    expect(errors(manifest)).toMatch(/date-time/);

    const other = freshManifest() as unknown as { nodes: { bastien: { end_rules: { outcome: string }[] } } };
    const rule = other.nodes.bastien.end_rules[0];
    if (rule === undefined) throw new Error("fixture changed");
    rule.outcome = "draw";
    expect(errors(other)).not.toBe("");
  });
});
