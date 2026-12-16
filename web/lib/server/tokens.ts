/**
 * Test tokens (PRD 14.7).
 *
 * TEST_TOKENS is a JSON object that maps each private link token to a tester label, for example
 * {"k7f3": "T01"}. The database stores the label, never a name. Server code only: the variable
 * never reaches the browser.
 */

export type TestTokens = ReadonlyMap<string, string>;

/** sessions.tester holds 1 to 64 characters (db/schema.sql). */
export const MAX_LABEL_CHARS = 64;

/**
 * Parse TEST_TOKENS. A missing or malformed value gives an empty map, so every test link returns
 * 404 instead of crashing the page. A Map (not a plain object) keeps keys such as "constructor"
 * from matching inherited properties.
 */
export function parseTestTokens(raw: string | undefined): TestTokens {
  const tokens = new Map<string, string>();
  if (raw === undefined || raw.trim() === "") {
    return tokens;
  }

  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    console.error("TEST_TOKENS is not valid JSON: every test link returns 404.");
    return tokens;
  }
  if (typeof data !== "object" || data === null || Array.isArray(data)) {
    console.error("TEST_TOKENS must be a JSON object of token to tester label: every test link returns 404.");
    return tokens;
  }

  for (const [token, value] of Object.entries(data)) {
    // Trimmed, as immerscore reads it (is_dry_run_label): " EVAL01" is an EVAL dry run on both sides.
    const label = typeof value === "string" ? value.trim() : value;
    // A label the database cannot store would make every session of that link fail: the link is closed instead.
    const storable = typeof label === "string" && label.length <= MAX_LABEL_CHARS && !label.includes("\u0000");
    if (token.trim() !== "" && storable && label !== "") {
      tokens.set(token, label);
    }
  }
  return tokens;
}

/** The tester label for a token, or null when the token is not valid. */
export function testerForToken(token: string, raw: string | undefined = process.env.TEST_TOKENS): string | null {
  return parseTestTokens(raw).get(token) ?? null;
}
