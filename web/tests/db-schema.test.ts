/** web/db/schema.sql holds the tables and columns of PRD 14.8, and nothing else. */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { AB_ORDERS, EVENT_TYPES, HEADPHONE_RESULTS, PLATFORMS, SURVEY_QUESTIONS } from "@/lib/server/contract";

const source = readFileSync(fileURLToPath(new URL("../db/schema.sql", import.meta.url)), "utf8");
const sql = source.replace(/--.*$/gm, "");

/** Split a table body on the commas that are not inside parentheses. */
function items(body: string): string[] {
  const parts: string[] = [];
  let depth = 0;
  let current = "";
  for (const char of body) {
    if (char === "(") depth += 1;
    if (char === ")") depth -= 1;
    if (char === "," && depth === 0) {
      parts.push(current);
      current = "";
    } else {
      current += char;
    }
  }
  parts.push(current);
  return parts.map((part) => part.trim()).filter((part) => part !== "");
}

/** Columns of each `create table`, in order. Table constraints are skipped. */
function tables(source: string): Record<string, string[]> {
  const result: Record<string, string[]> = {};
  for (const match of source.matchAll(/create table if not exists (\w+) \(([\s\S]*?)\n\);/gi)) {
    const [, name, body] = match;
    if (name === undefined || body === undefined) continue;
    result[name] = items(body)
      .filter((item) => !/^(primary key|unique|check|constraint|foreign key)\b/i.test(item))
      .map((item) => item.split(/\s+/)[0] ?? "");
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
    expect(sql).toMatch(/platform\s+text\s+not null\s+check \(platform in \('ios', 'android', 'desktop'\)\)/);
    expect(sql).toMatch(/headphone_check\s+text\s+check \(headphone_check in \('pass', 'fail', 'retry_pass'\)\)/);
  });

  it("keeps one answer per question and one email per session (PRD 14.5, 14.9)", () => {
    expect(sql).toMatch(/unique nulls not distinct \(session_id, variant, question\)/);
    expect(sql).toMatch(/session_id uuid\s+not null unique references sessions \(id\) on delete cascade/);
    expect(sql).toMatch(/question\s+text not null check \(question in \('q1', 'q2', 'q3', 'q4', 'q5', 'q6', 'q8'\)\)/);
  });

  it("deletes every row of a session with the session (PRD 17.4)", () => {
    expect(sql.match(/references sessions \(id\) on delete cascade/g)).toHaveLength(4);
  });

  it("allows exactly the values of the API contract", () => {
    const listOf = (column: string) => {
      const match = new RegExp(`check \\(${column} in \\(([^)]*)\\)\\)`).exec(sql);
      return [...(match?.[1] ?? "").matchAll(/'([^']+)'/g)].map((value) => value[1]);
    };
    expect(listOf("type")).toEqual([...EVENT_TYPES]);
    expect(listOf("question")).toEqual([...SURVEY_QUESTIONS]);
    expect(listOf("platform")).toEqual([...PLATFORMS]);
    expect(listOf("ab_order")).toEqual([...AB_ORDERS]);
    expect(listOf("headphone_check")).toEqual([...HEADPHONE_RESULTS]);
  });

  it("can be run twice and never stores a name, an IP address or audio", () => {
    expect(sql.match(/create table (?!if not exists)/gi)).toBeNull();
    expect(sql.match(/create index (?!if not exists)/gi)).toBeNull();
    expect(sql).not.toMatch(/\b(ip|ip_address|user_agent|audio|name)\b\s+\w/i);
  });
});
