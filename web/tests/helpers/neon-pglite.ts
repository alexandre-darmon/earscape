/**
 * Run PgStore against PGlite (Postgres compiled to WebAssembly) instead of Neon.
 *
 * The Neon driver sends each query over HTTP as JSON. `neonFetchFor` answers those requests from a
 * PGlite database, in the format the driver expects (rows as arrays of raw text, plus the field
 * types), so the driver's own parameter and type handling runs unchanged. This tests the real SQL
 * of PgStore and db/schema.sql without a network or a Postgres server.
 */

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { PGlite, type Transaction } from "@electric-sql/pglite";
import { neonConfig } from "@neondatabase/serverless";
import { afterAll, beforeAll } from "vitest";
import { MemoryStore, PgStore, type Store } from "@/lib/server/db";

const SCHEMA = fileURLToPath(new URL("../../db/schema.sql", import.meta.url));

/** Any connection string works: the fetch below never leaves the process. */
export const FAKE_DATABASE_URL = "postgresql://tester:secret@ep-test-123456.eu-central-1.aws.neon.tech/neondb";

/** Every type is returned as raw text; the Neon driver parses it. */
const RAW_TEXT = new Proxy({}, { get: () => (value: string) => value });

export async function createDatabase(): Promise<PGlite> {
  const db = new PGlite();
  await db.exec(readFileSync(SCHEMA, "utf8"));
  return db;
}

interface NeonQuery {
  query: string;
  params: unknown[];
}

export function neonFetchFor(db: PGlite) {
  const run = async (target: PGlite | Transaction, { query, params }: NeonQuery) => {
    const result = await target.query<unknown[]>(query, params, { rowMode: "array", parsers: RAW_TEXT });
    return { command: "", rowCount: result.affectedRows ?? result.rows.length, fields: result.fields, rows: result.rows, rowAsArray: true };
  };

  return async (_url: string, init: RequestInit): Promise<Response> => {
    const body = JSON.parse(String(init.body)) as NeonQuery | { queries: NeonQuery[] };
    const headers = new Headers(init.headers);
    try {
      if ("queries" in body) {
        const results = await db.transaction(async (tx) => {
          if (headers.get("Neon-Batch-Read-Only") === "true") await tx.query("set transaction read only");
          const out = [];
          for (const query of body.queries) out.push(await run(tx, query));
          return out;
        });
        return Response.json({ results });
      }
      return Response.json(await run(db, body));
    } catch (error) {
      const { message, code } = error as { message: string; code?: string };
      return Response.json({ message, code }, { status: 400 });
    }
  };
}

/**
 * Register hooks that start one PGlite database for a test file, and return the two stores to run
 * the same tests on: a fresh MemoryStore, and a PgStore on an emptied PGlite database.
 */
export function storeBackends(): { name: string; make: () => Promise<Store> }[] {
  let db: PGlite | undefined;
  const originalFetch = neonConfig.fetchFunction as unknown;
  beforeAll(async () => {
    db = await createDatabase();
    neonConfig.fetchFunction = neonFetchFor(db);
  });
  afterAll(async () => {
    neonConfig.fetchFunction = originalFetch;
    await db?.close();
  });
  return [
    { name: "MemoryStore", make: async () => new MemoryStore() },
    {
      name: "PgStore on PGlite",
      make: async () => {
        if (db === undefined) throw new Error("PGlite is not started");
        await db.exec("truncate sessions cascade");
        return new PgStore(FAKE_DATABASE_URL);
      },
    },
  ];
}
