/**
 * Read settings for the command-line scripts: the process environment first, then .env files.
 *
 * A tiny reader for KEY=value lines (comments, blank lines, optional quotes and `export`), so the
 * scripts need no extra dependency. A value already in the environment always wins.
 */

import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** web/ (this file is web/scripts/env.ts). */
export const WEB_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
/** The repository root, parent of web/. */
export const REPO_DIR = path.resolve(WEB_DIR, "..");

/** Parse the text of a .env file. */
export function parseEnvFile(text: string): Map<string, string> {
  const values = new Map<string, string>();
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (line === "" || line.startsWith("#")) continue;
    const match = /^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(line);
    if (match === null) continue;
    const [, key = "", rawValue = ""] = match;
    let value = rawValue.trim();
    const quote = value[0];
    if ((quote === '"' || quote === "'") && value.length >= 2 && value.endsWith(quote)) {
      value = value.slice(1, -1);
    } else {
      value = value.replace(/\s+#.*$/, "");
    }
    values.set(key, value);
  }
  return values;
}

/**
 * The value of `name`: from the environment, else from the first file (in order) that defines it
 * with a non-empty value. Returns the value and where it came from, or null.
 */
export function readSetting(name: string, files: readonly string[]): { value: string; source: string } | null {
  const fromEnv = process.env[name]?.trim();
  if (fromEnv) return { value: fromEnv, source: "environment" };
  for (const file of files) {
    if (!existsSync(file)) continue;
    const value = parseEnvFile(readFileSync(file, "utf8")).get(name)?.trim();
    if (value) return { value, source: path.relative(REPO_DIR, file) || file };
  }
  return null;
}

/** Parse `--name value` and `--flag` arguments. Unknown names are kept; callers check them. */
export function parseArgs(argv: readonly string[]): Map<string, string | true> {
  const args = new Map<string, string | true>();
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index] ?? "";
    if (!arg.startsWith("--")) throw new Error(`unexpected argument '${arg}'`);
    const [name = "", inline] = arg.slice(2).split("=", 2);
    if (inline !== undefined) {
      args.set(name, inline);
      continue;
    }
    const next = argv[index + 1];
    if (next !== undefined && !next.startsWith("--")) {
      args.set(name, next);
      index += 1;
    } else {
      args.set(name, true);
    }
  }
  return args;
}

/** True when this module is the script that Node was asked to run (not imported by a test). */
export function isMain(moduleUrl: string): boolean {
  const entry = process.argv[1];
  return entry !== undefined && path.resolve(entry) === fileURLToPath(moduleUrl);
}
