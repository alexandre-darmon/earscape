/**
 * lib/runtime must stay pure TypeScript with no browser or Node API (PRD 14.1), so the same
 * code runs in the player and in tests. `npm run typecheck` compiles it without DOM or Node
 * types; this test also runs in `npm test` and catches what a type cast can hide.
 */

import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const runtimeDir = fileURLToPath(new URL("../lib/runtime/", import.meta.url));

/** Every .ts file under lib/runtime, subfolders included. */
function runtimeFiles(dir: string = runtimeDir): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return runtimeFiles(path);
    return entry.name.endsWith(".ts") ? [path] : [];
  });
}

/** Source without comments, so a comment may name a browser API. */
function code(path: string): string {
  return readFileSync(path, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");
}

/** Source without comments and without quoted strings, so a message may name one too. */
function codeWithoutStrings(path: string): string {
  return code(path).replace(/"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'/g, '""');
}

const FORBIDDEN = [
  "window",
  "document",
  "navigator",
  "globalThis",
  "self",
  "fetch",
  "XMLHttpRequest",
  "WebSocket",
  "localStorage",
  "sessionStorage",
  "AudioContext",
  "setTimeout",
  "setInterval",
  "requestAnimationFrame",
  "performance",
  "process",
  "require",
  "Buffer",
  "__dirname",
  "console",
];

describe("lib/runtime purity", () => {
  const files = runtimeFiles();

  it("finds the runtime modules", () => {
    expect(files.map((path) => relative(runtimeDir, path)).sort()).toEqual(
      expect.arrayContaining(["expr.ts", "manifest.ts", "story.ts", "talk.ts"]),
    );
  });

  it.each(files.map((path) => [relative(runtimeDir, path), path]))("%s imports only runtime modules", (_name, path) => {
    const specifiers = [...code(path).matchAll(/\bfrom\s+["']([^"']+)["']|\bimport\s*\(\s*["']([^"']+)["']/g)].map(
      (match) => match[1] ?? match[2],
    );
    for (const specifier of specifiers) {
      expect(specifier, `import of '${specifier}'`).toMatch(/^\.\.?\//);
      expect(specifier, `import of '${specifier}'`).not.toMatch(/^\.\.\//);
    }
  });

  it.each(files.map((path) => [relative(runtimeDir, path), path]))("%s uses no browser or Node API", (_name, path) => {
    const source = codeWithoutStrings(path);
    for (const name of FORBIDDEN) {
      expect(source, `'${name}' in ${path}`).not.toMatch(new RegExp(`(?<![\\w.$])${name}\\b`));
    }
  });

  it("compiles every file under lib/runtime, subfolders included", () => {
    const config = JSON.parse(readFileSync(join(runtimeDir, "tsconfig.json"), "utf8")) as {
      include: string[];
      compilerOptions: { lib: string[]; types: string[] };
    };
    expect(config.include).toEqual(["./**/*.ts"]);
    expect(config.compilerOptions.lib).toEqual(["ES2022"]);
    expect(config.compilerOptions.types).toEqual([]);
  });
});
