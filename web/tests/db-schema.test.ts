/** web/db/schema.sql holds the tables and columns of PRD 14.8, and nothing else. */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("../db/schema.sql", import.meta.url)), "utf8");
const sql = source.replace(/--.*$/gm, "");

/** Columns of each `create table`, in order. Constraint lines are skipped. */
function tables(source: string): Record<string, string[]> {
  const result: Record<string, string[]> = {};
  for (const match of source.matchAll(/create table if not exists (\w+) \(([\s\S]*?)\n\);/gi)) {
    const [, name, body] = match;
    if (name === undefined || body === undefined) continue;
    result[name] = body
      .split("\n")
      .map((line) => line.trim())
      .filter((line) => line !== "" && !/^(primary key|unique|check|constraint|foreign key)\b/i.test(line))
      .map((line) => line.split(/\s+/)[0] ?? "");
  }
  return result;
}

describe("db/schema.sql", () => {
  it("has the tables and columns of PRD 14.8", () => {
    expect(tables(sql)).toEqual({
      sessions: ["id", "tester", "created_at", "ab_order", "platform", "headphone_check", "consent_at", "consent_transcripts"],
      events: ["id", "session_id", "t_client", "t_server", "type", "variant", "node", "data"],
      surveys: ["session_id", "variant", "question", "answer"],
      signups: ["email", "created_at", "session_id"],
      transcripts: ["session_id", "node", "turn", "text", "intent", "created_at"],
    });
  });

  it("limits enumerated values to those of the PRD", () => {
    expect(sql).toMatch(/ab_order\s+text\s+not null\s+check \(ab_order in \('plain-rich', 'rich-plain'\)\)/);
    expect(sql).toMatch(/platform\s+text\s+check \(platform in \('ios', 'android', 'desktop'\)\)/);
    expect(sql).toMatch(/headphone_check\s+text\s+check \(headphone_check in \('pass', 'fail', 'retry_pass'\)\)/);
  });

  it("can be run twice and never stores a name, an IP address or audio", () => {
    expect(sql.match(/create table (?!if not exists)/gi)).toBeNull();
    expect(sql.match(/create index (?!if not exists)/gi)).toBeNull();
    expect(sql).not.toMatch(/\b(ip|ip_address|user_agent|audio|name)\b\s+\w/i);
  });
});
