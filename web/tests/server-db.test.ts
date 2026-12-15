/**
 * The two stores of lib/server/db.ts follow the same rules (PRD 14.5, 14.8, 17.4). Every test runs
 * on the MemoryStore and on the PgStore, whose SQL runs on PGlite through the Neon driver.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { PGlite } from "@electric-sql/pglite";
import { neonConfig } from "@neondatabase/serverless";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import type { EventInput } from "@/lib/server/contract";
import { getStore, MemoryStore, PgStore, setStoreForTests, type Store } from "@/lib/server/db";
import { buildReport } from "@/lib/report/build";
import { dryRunRows } from "./fixtures/report-rows";
import { createDatabase, FAKE_DATABASE_URL, neonFetchFor } from "./helpers/neon-pglite";

let db: PGlite;
const originalFetch = neonConfig.fetchFunction as unknown;

beforeAll(async () => {
  db = await createDatabase();
  neonConfig.fetchFunction = neonFetchFor(db);
});

afterAll(async () => {
  neonConfig.fetchFunction = originalFetch;
  await db.close();
});

interface Backend {
  name: string;
  make: () => Promise<Store>;
  emailOf: (store: Store, sessionId: string) => Promise<string | null>;
  transcriptCount: (store: Store, sessionId: string) => Promise<number>;
}

const backends: Backend[] = [
  {
    name: "MemoryStore",
    make: async () => new MemoryStore(),
    emailOf: async (store, id) => (store as MemoryStore).signupEmail(id),
    transcriptCount: async (store, id) => (store as MemoryStore).transcriptsOf(id).length,
  },
  {
    name: "PgStore on PGlite",
    make: async () => {
      await db.exec("truncate sessions cascade");
      return new PgStore(FAKE_DATABASE_URL);
    },
    emailOf: async (_store, id) => (await db.query<{ email: string }>("select email from signups where session_id = $1", [id])).rows[0]?.email ?? null,
    transcriptCount: async (_store, id) =>
      (await db.query<{ n: number }>("select count(*)::int as n from transcripts where session_id = $1", [id])).rows[0]?.n ?? 0,
  },
];

const T0 = Date.UTC(2026, 11, 20, 18, 0, 0);

function event(type: EventInput["type"], data: Record<string, unknown> = {}, extra: Partial<EventInput> = {}): EventInput {
  return { t_client: T0 + 1000, type, variant: null, node: null, data, ...extra };
}

describe.each(backends)("$name", (backend) => {
  it("alternates the A/B order on the number of testers, EVAL testers left out", async () => {
    const store = await backend.make();
    const orders = [];
    for (const tester of ["T01", "T02", "EVAL01", "T03", "EVAL02", "T04"]) {
      orders.push((await store.createSession({ tester, platform: "ios" })).ab_order);
    }
    expect(orders).toEqual(["plain-rich", "rich-plain", "plain-rich", "plain-rich", "rich-plain", "rich-plain"]);
  });

  it("gives both orders to testers who start at the same time", async () => {
    const store = await backend.make();
    const testers = ["T01", "T02", "T03", "T04", "T05", "T06"];
    const created = await Promise.all(testers.map((tester) => store.createSession({ tester, platform: "ios" })));
    const orders = created.map((session) => session.ab_order);
    expect(orders.filter((order) => order === "plain-rich")).toHaveLength(3);
    expect(orders.filter((order) => order === "rich-plain")).toHaveLength(3);
  });

  it("keeps the order of a tester's first session when the tester starts again", async () => {
    const store = await backend.make();
    const orders = [];
    for (const tester of ["T01", "T02", "T01", "T02", "T01", "T03", "T04"]) {
      orders.push((await store.createSession({ tester, platform: "ios" })).ab_order);
    }
    // A reload must not give the other order (the listener has already heard Version 1), and must
    // not shift the alternation of the next testers.
    expect(orders).toEqual(["plain-rich", "rich-plain", "plain-rich", "rich-plain", "plain-rich", "plain-rich", "rich-plain"]);
  });

  it("alternates EVAL dry runs among themselves, so the owner can try both orders", async () => {
    const store = await backend.make();
    const orders = [];
    for (const tester of ["EVAL01", "EVAL01", "T01", "EVAL01", "eval02", "T02"]) {
      orders.push(`${tester}:${(await store.createSession({ tester, platform: "ios" })).ab_order}`);
    }
    expect(orders).toEqual([
      "EVAL01:plain-rich",
      "EVAL01:rich-plain",
      "T01:plain-rich",
      "EVAL01:plain-rich",
      "eval02:rich-plain",
      "T02:rich-plain",
    ]);
  });

  it("honors an explicit order and stores the tester label", async () => {
    const store = await backend.make();
    const created = await store.createSession({ tester: "T01", platform: "android", abOrder: "rich-plain" });
    expect(created.ab_order).toBe("rich-plain");
    const session = await store.getSession(created.id);
    expect(session).toMatchObject({
      id: created.id,
      tester: "T01",
      platform: "android",
      ab_order: "rich-plain",
      headphone_check: null,
      consent_at: null,
      consent_transcripts: false,
    });
    expect(session?.created_at).toBeInstanceOf(Date);
    expect(await store.getSession("00000000-0000-4000-8000-000000000000")).toBeNull();
  });

  it("stores events in order and applies headphone check and consent to the session", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    await store.recordEvents(id, [
      event("session_start"),
      event("headphone_check", { result: "fail" }),
      event("headphone_check", { result: "retry_pass" }),
      event("consent", { transcripts: true }),
      event("segment_start", { note: "é ü" }, { variant: "rich", node: "intro", t_client: T0 + 5000 }),
    ]);

    const session = await store.getSession(id);
    expect(session?.headphone_check).toBe("retry_pass");
    expect(session?.consent_transcripts).toBe(true);
    expect(session?.consent_at).toBeInstanceOf(Date);

    const rows = await store.readReportRows();
    expect(rows.events.map((row) => row.type)).toEqual(["session_start", "headphone_check", "headphone_check", "consent", "segment_start"]);
    const last = rows.events.at(-1);
    expect(last).toMatchObject({ session_id: id, variant: "rich", node: "intro", data: { note: "é ü" } });
    expect(last?.t_client?.getTime()).toBe(T0 + 5000);
    expect(last?.t_server).toBeInstanceOf(Date);

    await store.recordEvents(id, [event("consent", { transcripts: false })]);
    expect((await store.getSession(id))?.consent_transcripts).toBe(false);
  });

  it("replaces a survey answer sent twice, final questions included", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    await store.saveSurvey(id, [
      { variant: "plain", question: "q1", answer: "2" },
      { variant: "rich", question: "q1", answer: "4" },
      { variant: null, question: "q3", answer: "version_1" },
    ]);
    await store.saveSurvey(id, [
      { variant: "plain", question: "q1", answer: "3" },
      { variant: null, question: "q3", answer: "version_2" },
    ]);
    const rows = await store.readReportRows();
    const answers = rows.surveys.map((row) => `${row.variant ?? "final"}:${row.question}=${row.answer}`).sort();
    expect(answers).toEqual(["final:q3=version_2", "plain:q1=3", "rich:q1=4"]);
  });

  it("keeps one email per session and never returns it to the report", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    await store.saveSignup(id, "first@example.org");
    await store.saveSignup(id, "second@example.org");
    expect(await backend.emailOf(store, id)).toBe("second@example.org");
    const rows = await store.readReportRows();
    expect(rows.signups).toHaveLength(1);
    expect(rows.signups[0]?.session_id).toBe(id);
    expect(JSON.stringify(rows)).not.toContain("example.org");
  });

  it("stores a transcript only with the opt-in", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    const transcript = { node: "bastien", turn: 1, text: "Pourquoi tu refuses ?", intent: "open_question" };
    expect(await store.saveTranscript(id, transcript)).toBe(false);
    expect(await backend.transcriptCount(store, id)).toBe(0);
    await store.recordEvents(id, [event("consent", { transcripts: true })]);
    expect(await store.saveTranscript(id, transcript)).toBe(true);
    expect(await backend.transcriptCount(store, id)).toBe(1);
  });

  it("reads only sessions created since a date", async () => {
    const store = await backend.make();
    const { id } = await store.createSession({ tester: "T01", platform: "desktop" });
    await store.recordEvents(id, [event("session_start")]);
    await store.saveSurvey(id, [{ variant: null, question: "q3", answer: "none" }]);
    await store.saveSignup(id, "a@b.fr");
    const all = await store.readReportRows({ since: new Date(Date.now() - 60_000) });
    expect([all.sessions.length, all.events.length, all.surveys.length, all.signups.length]).toEqual([1, 1, 1, 1]);
    const none = await store.readReportRows({ since: new Date(Date.now() + 60_000) });
    expect([none.sessions.length, none.events.length, none.surveys.length, none.signups.length]).toEqual([0, 0, 0, 0]);
  });
});

describe("db/schema.sql constraints", () => {
  it("can be applied twice to the same database", async () => {
    const fresh = await createDatabase();
    await fresh.exec(readFileSync(fileURLToPath(new URL("../db/schema.sql", import.meta.url)), "utf8"));
    const { rows } = await fresh.query<{ n: number }>("select count(*)::int as n from information_schema.tables where table_schema = 'public'");
    expect(rows[0]?.n).toBe(5);
    await fresh.close();
  });

  it("rejects values outside the contract", async () => {
    await db.exec("truncate sessions cascade");
    const { rows } = await db.query<{ id: string }>("insert into sessions (tester, platform, ab_order) values ('T01', 'ios', 'plain-rich') returning id");
    const id = rows[0]?.id;
    const bad = [
      "insert into sessions (tester, platform, ab_order) values ('T01', 'ios', 'rich-rich')",
      "insert into sessions (tester, platform, ab_order) values ('T01', 'windows', 'plain-rich')",
      "insert into sessions (tester, ab_order) values ('T01', 'plain-rich')",
      `insert into events (session_id, type) values ('${id}', 'dance')`,
      `insert into events (session_id, type, data) values ('${id}', 'pause', '[1]')`,
      `insert into surveys (session_id, question, answer) values ('${id}', 'q7', 'a@b.fr')`,
      `insert into signups (email) values ('a@b.fr')`,
    ];
    for (const statement of bad) {
      await expect(db.exec(statement), statement).rejects.toThrow();
    }
    await db.exec(`insert into surveys (session_id, question, answer) values ('${id}', 'q3', 'none')`);
    await expect(db.exec(`insert into surveys (session_id, question, answer) values ('${id}', 'q3', 'version_1')`)).rejects.toThrow();
  });

  it("deletes everything of a session with the session", async () => {
    await db.exec("truncate sessions cascade");
    const store = new PgStore(FAKE_DATABASE_URL);
    const { id } = await store.createSession({ tester: "T01", platform: "ios" });
    await store.recordEvents(id, [event("consent", { transcripts: true })]);
    await store.saveSurvey(id, [{ variant: null, question: "q3", answer: "none" }]);
    await store.saveSignup(id, "a@b.fr");
    await store.saveTranscript(id, { node: "bastien", turn: 1, text: "Bonjour", intent: "greet" });
    await db.exec(`delete from sessions where id = '${id}'`);
    for (const table of ["events", "surveys", "signups", "transcripts"]) {
      const { rows } = await db.query<{ n: number }>(`select count(*)::int as n from ${table}`);
      expect(rows[0]?.n, table).toBe(0);
    }
  });
});

describe("report rows from Postgres", () => {
  it("give the same report as the rows that were stored (M4: report from 2 dry-run sessions)", async () => {
    await db.exec("truncate sessions cascade");
    const rows = dryRunRows();
    for (const row of rows.sessions) {
      await db.query(
        "insert into sessions (id, tester, created_at, ab_order, platform, headphone_check, consent_at, consent_transcripts) values ($1, $2, $3, $4, $5, $6, $7, $8)",
        [row.id, row.tester, row.created_at.toISOString(), row.ab_order, row.platform, row.headphone_check, row.consent_at?.toISOString() ?? null, row.consent_transcripts],
      );
    }
    for (const row of rows.events) {
      await db.query("insert into events (session_id, t_client, t_server, type, variant, node, data) values ($1, $2, $3, $4, $5, $6, $7)", [
        row.session_id,
        row.t_client?.toISOString() ?? null,
        row.t_server.toISOString(),
        row.type,
        row.variant,
        row.node,
        JSON.stringify(row.data),
      ]);
    }
    for (const row of rows.surveys) {
      await db.query("insert into surveys (session_id, variant, question, answer) values ($1, $2, $3, $4)", [row.session_id, row.variant, row.question, row.answer]);
    }
    await new PgStore(FAKE_DATABASE_URL).saveSignup(rows.signups[0]?.session_id ?? "", "someone@example.org");

    const fromDb = await new PgStore(FAKE_DATABASE_URL).readReportRows({ since: null });
    const options = { test: 1 as const, generatedAt: new Date(Date.UTC(2026, 11, 21)) };
    expect(buildReport(fromDb, options)).toBe(buildReport(rows, options));
    expect(fromDb.events).toEqual(rows.events);
  });
});

describe("getStore", () => {
  afterEach(() => {
    setStoreForTests(undefined);
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("uses one memory store without DATABASE_URL and says once that nothing is persisted", () => {
    setStoreForTests(undefined);
    vi.stubEnv("DATABASE_URL", "");
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const first = getStore();
    expect(first.kind).toBe("memory");
    expect(getStore()).toBe(first);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(String(warn.mock.calls[0]?.[0])).toContain("nothing is persisted");
  });

  it("uses Postgres when DATABASE_URL is set", () => {
    setStoreForTests(undefined);
    vi.stubEnv("DATABASE_URL", FAKE_DATABASE_URL);
    expect(getStore().kind).toBe("postgres");
  });
});
