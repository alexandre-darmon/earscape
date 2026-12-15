/**
 * Storage for test sessions (PRD 14.8).
 *
 * Two stores behind one interface:
 * - PgStore writes to Neon Postgres through `@neondatabase/serverless` (HTTP, one round trip per
 *   call). Used when DATABASE_URL is set.
 * - MemoryStore keeps everything in memory. Used when DATABASE_URL is absent, so `npm run dev`
 *   works without Neon. Nothing is persisted: a restart loses every session.
 *
 * Both stores apply the same rules: the A/B order follows `orderRule` below, `headphone_check` and
 * `consent` events update the session, a survey answer or a signup sent twice replaces the first
 * one, a transcript is kept only when the session opted in, and each /api/talk call is one
 * `talk_call` event, which the rate limits of PRD 14.7 count (`reserveTalkCall`).
 *
 * A/B order (PRD 14.5), `orderRule`:
 * - A tester who already has a session keeps the order of their first session: after a reload
 *   they must not hear the other version first, and a reload must not shift the alternation.
 * - A new tester gets plain-rich when the number of testers who already have a session is even,
 *   rich-plain when it is odd. EVAL testers are not counted.
 * - EVAL sessions (dry runs) alternate among themselves on the number of EVAL sessions, so the
 *   owner can try both orders in a row without changing the balance of the real test.
 */

import { neon, type NeonQueryFunction } from "@neondatabase/serverless";
import type { ReportRows, ReportSession } from "../report/types";
import {
  abOrderForCount,
  isEvalTester,
  type AbOrder,
  type EventInput,
  type HeadphoneResult,
  type Platform,
  type SurveyAnswer,
} from "./contract";

export interface SessionRow {
  id: string;
  tester: string;
  created_at: Date;
  ab_order: AbOrder;
  platform: Platform;
  headphone_check: HeadphoneResult | null;
  consent_at: Date | null;
  consent_transcripts: boolean;
}

export interface NewSession {
  /** Tester label from TEST_TOKENS, never a name. */
  tester: string;
  platform: Platform;
  /** Development only. When absent, the store alternates the order. */
  abOrder?: AbOrder;
}

export interface TranscriptInput {
  node: string;
  turn: number;
  text: string;
  intent: string;
}

/** Rate limits of one /api/talk call (PRD 14.7). */
export interface TalkCallLimits {
  /** Calls allowed in one session. */
  perSession: number;
  /** Calls allowed in any 60 seconds. */
  perMinute: number;
  /** True for EVAL testers: the call is recorded but never refused. */
  exempt: boolean;
  /** Server clock of the call. */
  now: Date;
}

export type TalkCallReservation =
  | { ok: true; id: string }
  | { ok: false; limit: "session" | "minute"; retryAfterSeconds: number | null };

export const RATE_WINDOW_MS = 60_000;

/** Seconds until the oldest call of the last minute leaves the window, at least 1. */
export function retryAfterSeconds(oldest: Date, now: Date): number {
  return Math.max(1, Math.ceil((oldest.getTime() + RATE_WINDOW_MS - now.getTime()) / 1000));
}

export interface Store {
  readonly kind: "postgres" | "memory";
  /** Create a session. The order follows the A/B rule of this file's header unless `abOrder` is given. */
  createSession(input: NewSession): Promise<{ id: string; ab_order: AbOrder }>;
  getSession(id: string): Promise<SessionRow | null>;
  /** Store a batch in order. The last `headphone_check` and `consent` events also update the session. */
  recordEvents(sessionId: string, events: EventInput[]): Promise<void>;
  /** Store answers. An answer to the same question for the same variant replaces the earlier one. */
  saveSurvey(sessionId: string, answers: SurveyAnswer[]): Promise<void>;
  /** Store the email of a session. A second signup replaces the first. */
  saveSignup(sessionId: string, email: string): Promise<void>;
  /** Store a talk transcript (M5). Returns false, and stores nothing, without the opt-in. */
  saveTranscript(sessionId: string, transcript: TranscriptInput): Promise<boolean>;
  /**
   * Count the session's earlier `talk_call` events and, when the limits allow one more call, record
   * a new one with `data` and return its id. Two calls of one session never pass the count together.
   */
  reserveTalkCall(sessionId: string, call: { node: string; data: Record<string, unknown> }, limits: TalkCallLimits): Promise<TalkCallReservation>;
  /** Replace the data of a `talk_call` event of this session once the call is answered. */
  finishTalkCall(sessionId: string, id: string, data: Record<string, unknown>): Promise<void>;
  /** Everything the report needs, for sessions created at or after `since`. Signups come without email. */
  readReportRows(options?: { since?: Date | null }): Promise<ReportRows>;
}

/** Session fields that events change. */
interface SessionUpdate {
  headphone_check?: HeadphoneResult;
  consent_transcripts?: boolean;
}

/** The last headphone check and the last consent of a batch win. */
function sessionUpdateFrom(events: EventInput[]): SessionUpdate {
  const update: SessionUpdate = {};
  for (const event of events) {
    if (event.type === "headphone_check") update.headphone_check = event.data.result as HeadphoneResult;
    if (event.type === "consent") update.consent_transcripts = event.data.transcripts === true;
  }
  return update;
}

// ---------------------------------------------------------------------------------------------
// MemoryStore
// ---------------------------------------------------------------------------------------------

interface StoredEvent extends Omit<EventInput, "t_client"> {
  id: number;
  session_id: string;
  /** Null for events the server writes (talk_call). */
  t_client: number | null;
  t_server: Date;
}

export class MemoryStore implements Store {
  readonly kind = "memory" as const;
  private readonly sessions = new Map<string, SessionRow>();
  private readonly events: StoredEvent[] = [];
  private readonly surveys: (SurveyAnswer & { session_id: string })[] = [];
  private readonly signups = new Map<string, { email: string; created_at: Date }>();
  private readonly transcripts: (TranscriptInput & { session_id: string; created_at: Date })[] = [];
  private nextEventId = 1;

  async createSession(input: NewSession): Promise<{ id: string; ab_order: AbOrder }> {
    // Computed and inserted without an await in between, so two sessions started together never
    // see the same count.
    const ab_order = input.abOrder ?? this.nextOrder(input.tester);
    const row: SessionRow = {
      id: crypto.randomUUID(),
      tester: input.tester,
      created_at: new Date(),
      ab_order,
      platform: input.platform,
      headphone_check: null,
      consent_at: null,
      consent_transcripts: false,
    };
    this.sessions.set(row.id, row);
    return { id: row.id, ab_order };
  }

  async getSession(id: string): Promise<SessionRow | null> {
    const row = this.sessions.get(id);
    return row === undefined ? null : { ...row };
  }

  /** The A/B rule of this file's header. The Map keeps sessions in creation order. */
  private nextOrder(tester: string): AbOrder {
    const rows = [...this.sessions.values()];
    if (isEvalTester(tester)) return abOrderForCount(rows.filter((row) => isEvalTester(row.tester)).length);
    const first = rows.find((row) => row.tester === tester);
    if (first !== undefined) return first.ab_order;
    return abOrderForCount(new Set(rows.filter((row) => !isEvalTester(row.tester)).map((row) => row.tester)).size);
  }

  async recordEvents(sessionId: string, events: EventInput[]): Promise<void> {
    const session = this.requireSession(sessionId);
    const t_server = new Date();
    for (const event of events) {
      this.events.push({ ...event, data: structuredClone(event.data), id: this.nextEventId++, session_id: sessionId, t_server });
    }
    const update = sessionUpdateFrom(events);
    if (update.headphone_check !== undefined) session.headphone_check = update.headphone_check;
    if (update.consent_transcripts !== undefined) {
      session.consent_at = t_server;
      session.consent_transcripts = update.consent_transcripts;
    }
  }

  async saveSurvey(sessionId: string, answers: SurveyAnswer[]): Promise<void> {
    this.requireSession(sessionId);
    for (const answer of answers) {
      const existing = this.surveys.find(
        (row) => row.session_id === sessionId && row.variant === answer.variant && row.question === answer.question,
      );
      if (existing !== undefined) existing.answer = answer.answer;
      else this.surveys.push({ ...answer, session_id: sessionId });
    }
  }

  async saveSignup(sessionId: string, email: string): Promise<void> {
    this.requireSession(sessionId);
    this.signups.set(sessionId, { email, created_at: new Date() });
  }

  async saveTranscript(sessionId: string, transcript: TranscriptInput): Promise<boolean> {
    const session = this.sessions.get(sessionId);
    if (session === undefined || !session.consent_transcripts) return false;
    this.transcripts.push({ ...transcript, session_id: sessionId, created_at: new Date() });
    return true;
  }

  async reserveTalkCall(
    sessionId: string,
    call: { node: string; data: Record<string, unknown> },
    limits: TalkCallLimits,
  ): Promise<TalkCallReservation> {
    this.requireSession(sessionId);
    // Counted and inserted without an await in between, so two calls never pass the count together.
    const since = limits.now.getTime() - RATE_WINDOW_MS;
    const calls = this.events.filter((row) => row.session_id === sessionId && row.type === "talk_call");
    const recent = calls.filter((row) => row.t_server.getTime() > since);
    if (!limits.exempt && calls.length >= limits.perSession) return { ok: false, limit: "session", retryAfterSeconds: null };
    if (!limits.exempt && recent.length >= limits.perMinute) {
      const oldest = recent.reduce((first, row) => (row.t_server < first ? row.t_server : first), limits.now);
      return { ok: false, limit: "minute", retryAfterSeconds: retryAfterSeconds(oldest, limits.now) };
    }
    const id = this.nextEventId++;
    this.events.push({
      id,
      session_id: sessionId,
      t_client: null,
      t_server: limits.now,
      type: "talk_call",
      variant: null,
      node: call.node,
      data: structuredClone(call.data),
    });
    return { ok: true, id: String(id) };
  }

  async finishTalkCall(sessionId: string, id: string, data: Record<string, unknown>): Promise<void> {
    const row = this.events.find((event) => String(event.id) === id && event.session_id === sessionId && event.type === "talk_call");
    if (row !== undefined) row.data = structuredClone(data);
  }

  async readReportRows(options: { since?: Date | null } = {}): Promise<ReportRows> {
    const since = options.since ?? null;
    const sessions = [...this.sessions.values()].filter((row) => since === null || row.created_at >= since);
    const ids = new Set(sessions.map((row) => row.id));
    return {
      sessions: sessions.map((row): ReportSession => ({ ...row })),
      events: this.events
        .filter((row) => ids.has(row.session_id))
        .map((row) => ({
          session_id: row.session_id,
          t_client: row.t_client === null ? null : new Date(row.t_client),
          t_server: row.t_server,
          type: row.type,
          variant: row.variant,
          node: row.node,
          data: structuredClone(row.data),
        })),
      surveys: this.surveys
        .filter((row) => ids.has(row.session_id))
        .map((row) => ({ session_id: row.session_id, variant: row.variant, question: row.question, answer: row.answer })),
      signups: [...this.signups.entries()]
        .filter(([sessionId]) => ids.has(sessionId))
        .map(([session_id, row]) => ({ session_id, created_at: row.created_at })),
    };
  }

  /** Test helper: the email stored for a session (the report never reads it). */
  signupEmail(sessionId: string): string | null {
    return this.signups.get(sessionId)?.email ?? null;
  }

  /** Test helper: transcripts stored for a session. */
  transcriptsOf(sessionId: string): TranscriptInput[] {
    return this.transcripts.filter((row) => row.session_id === sessionId).map(({ node, turn, text, intent }) => ({ node, turn, text, intent }));
  }

  private requireSession(id: string): SessionRow {
    const row = this.sessions.get(id);
    if (row === undefined) throw new Error("unknown session");
    return row;
  }
}

// ---------------------------------------------------------------------------------------------
// PgStore
// ---------------------------------------------------------------------------------------------

/** Advisory lock key that serializes session creation, so two testers never get the same count. */
const SESSION_LOCK_KEY = 4_401_701;
/** First half of the advisory lock (two 32-bit keys) that serializes the /api/talk calls of one session. */
const TALK_LOCK_KEY = 4_401_702;

type Sql = NeonQueryFunction<false, false>;
type Row = Record<string, unknown>;

const toDate = (value: unknown): Date => (value instanceof Date ? value : new Date(String(value)));
const toDateOrNull = (value: unknown): Date | null => (value === null || value === undefined ? null : toDate(value));

function toSessionRow(row: Row): SessionRow {
  return {
    id: String(row.id),
    tester: String(row.tester),
    created_at: toDate(row.created_at),
    ab_order: row.ab_order as AbOrder,
    platform: row.platform as Platform,
    headphone_check: (row.headphone_check ?? null) as HeadphoneResult | null,
    consent_at: toDateOrNull(row.consent_at),
    consent_transcripts: row.consent_transcripts === true,
  };
}

function toData(value: unknown): Record<string, unknown> {
  if (typeof value === "string") return JSON.parse(value) as Record<string, unknown>;
  return (value ?? {}) as Record<string, unknown>;
}

export class PgStore implements Store {
  readonly kind = "postgres" as const;
  private readonly sql: Sql;

  constructor(databaseUrl: string) {
    this.sql = neon(databaseUrl);
  }

  async createSession(input: NewSession): Promise<{ id: string; ab_order: AbOrder }> {
    const sql = this.sql;
    const { tester, platform } = input;
    // The A/B rule of this file's header. `ilike 'eval%'` is isEvalTester in SQL.
    const insert =
      input.abOrder !== undefined
        ? sql`insert into sessions (tester, platform, ab_order)
              values (${tester}, ${platform}, ${input.abOrder})
              returning id, ab_order`
        : isEvalTester(tester)
          ? sql`insert into sessions (tester, platform, ab_order)
                select ${tester}, ${platform}, case when count(*) % 2 = 0 then 'plain-rich' else 'rich-plain' end
                from sessions where tester ilike 'eval%'
                returning id, ab_order`
          : sql`insert into sessions (tester, platform, ab_order)
                select ${tester}, ${platform}, coalesce(
                  (select first.ab_order from sessions first where first.tester = ${tester}
                   order by first.created_at, first.id limit 1),
                  case when count(distinct tester) % 2 = 0 then 'plain-rich' else 'rich-plain' end)
                from sessions where tester not ilike 'eval%'
                returning id, ab_order`;
    // The lock is held until the transaction commits; the insert counts the rows committed before it.
    const results = await sql.transaction([sql`select pg_advisory_xact_lock(${SESSION_LOCK_KEY}::bigint)`, insert]);
    const row = results[1]?.[0];
    if (row === undefined) throw new Error("session insert returned no row");
    return { id: String(row.id), ab_order: row.ab_order as AbOrder };
  }

  async getSession(id: string): Promise<SessionRow | null> {
    const rows = await this.sql`select * from sessions where id = ${id}::uuid`;
    const row = rows[0];
    return row === undefined ? null : toSessionRow(row);
  }

  async recordEvents(sessionId: string, events: EventInput[]): Promise<void> {
    const sql = this.sql;
    const batch = JSON.stringify(events);
    const queries = [
      sql`insert into events (session_id, t_client, type, variant, node, data)
          select ${sessionId}::uuid,
                 to_timestamp((e->>'t_client')::double precision / 1000),
                 e->>'type', e->>'variant', e->>'node', coalesce(e->'data', '{}'::jsonb)
          from jsonb_array_elements(${batch}::jsonb) with ordinality as x(e, n)
          order by n`,
    ];
    const update = sessionUpdateFrom(events);
    if (update.headphone_check !== undefined) {
      queries.push(sql`update sessions set headphone_check = ${update.headphone_check} where id = ${sessionId}::uuid`);
    }
    if (update.consent_transcripts !== undefined) {
      queries.push(
        sql`update sessions set consent_at = now(), consent_transcripts = ${update.consent_transcripts}
            where id = ${sessionId}::uuid`,
      );
    }
    await sql.transaction(queries);
  }

  async saveSurvey(sessionId: string, answers: SurveyAnswer[]): Promise<void> {
    await this.sql`insert into surveys (session_id, variant, question, answer)
      select ${sessionId}::uuid, a.variant, a.question, a.answer
      from jsonb_to_recordset(${JSON.stringify(answers)}::jsonb) as a(variant text, question text, answer text)
      on conflict (session_id, variant, question) do update set answer = excluded.answer`;
  }

  async saveSignup(sessionId: string, email: string): Promise<void> {
    await this.sql`insert into signups (email, session_id) values (${email}, ${sessionId}::uuid)
      on conflict (session_id) do update set email = excluded.email, created_at = now()`;
  }

  async saveTranscript(sessionId: string, transcript: TranscriptInput): Promise<boolean> {
    const rows = await this.sql`insert into transcripts (session_id, node, turn, text, intent)
      select id, ${transcript.node}, ${transcript.turn}, ${transcript.text}, ${transcript.intent}
      from sessions where id = ${sessionId}::uuid and consent_transcripts
      returning 1 as stored`;
    return rows.length === 1;
  }

  async reserveTalkCall(
    sessionId: string,
    call: { node: string; data: Record<string, unknown> },
    limits: TalkCallLimits,
  ): Promise<TalkCallReservation> {
    const sql = this.sql;
    const now = limits.now.toISOString();
    const since = new Date(limits.now.getTime() - RATE_WINDOW_MS).toISOString();
    const data = JSON.stringify(call.data);
    const insert = limits.exempt
      ? sql`insert into events (session_id, t_server, type, node, data)
            values (${sessionId}::uuid, ${now}::timestamptz, 'talk_call', ${call.node}, ${data}::jsonb)
            returning id`
      : sql`insert into events (session_id, t_server, type, node, data)
            select ${sessionId}::uuid, ${now}::timestamptz, 'talk_call', ${call.node}, ${data}::jsonb
            where (select count(*) from events where session_id = ${sessionId}::uuid and type = 'talk_call') < ${limits.perSession}
              and (select count(*) from events where session_id = ${sessionId}::uuid and type = 'talk_call'
                   and t_server > ${since}::timestamptz) < ${limits.perMinute}
            returning id`;
    // The lock (one per session) is held until the transaction commits, so two calls of one session
    // count one after the other.
    const [, counts, inserted] = await sql.transaction([
      sql`select pg_advisory_xact_lock(${TALK_LOCK_KEY}::int, hashtext(${sessionId}))`,
      sql`select count(*)::int as total,
                 count(*) filter (where t_server > ${since}::timestamptz)::int as recent,
                 min(t_server) filter (where t_server > ${since}::timestamptz) as oldest
          from events where session_id = ${sessionId}::uuid and type = 'talk_call'`,
      insert,
    ]);
    const row = inserted?.[0];
    if (row !== undefined) return { ok: true, id: String(row.id) };
    const count = counts?.[0] ?? {};
    if (Number(count.total) >= limits.perSession) return { ok: false, limit: "session", retryAfterSeconds: null };
    const oldest = count.oldest === null || count.oldest === undefined ? limits.now : toDate(count.oldest);
    return { ok: false, limit: "minute", retryAfterSeconds: retryAfterSeconds(oldest, limits.now) };
  }

  async finishTalkCall(sessionId: string, id: string, data: Record<string, unknown>): Promise<void> {
    await this.sql`update events set data = ${JSON.stringify(data)}::jsonb
      where id = ${id}::bigint and session_id = ${sessionId}::uuid and type = 'talk_call'`;
  }

  async readReportRows(options: { since?: Date | null } = {}): Promise<ReportRows> {
    const sql = this.sql;
    const since = options.since?.toISOString() ?? null;
    const [sessions, events, surveys, signups] = await sql.transaction(
      [
        sql`select * from sessions where (${since}::timestamptz is null or created_at >= ${since}::timestamptz)
            order by created_at, id`,
        sql`select e.session_id, e.t_client, e.t_server, e.type, e.variant, e.node, e.data
            from events e join sessions s on s.id = e.session_id
            where (${since}::timestamptz is null or s.created_at >= ${since}::timestamptz)
            order by e.id`,
        sql`select v.session_id, v.variant, v.question, v.answer
            from surveys v join sessions s on s.id = v.session_id
            where (${since}::timestamptz is null or s.created_at >= ${since}::timestamptz)`,
        sql`select g.session_id, g.created_at
            from signups g join sessions s on s.id = g.session_id
            where (${since}::timestamptz is null or s.created_at >= ${since}::timestamptz)`,
      ],
      { readOnly: true },
    );
    return {
      sessions: (sessions ?? []).map(toSessionRow),
      events: (events ?? []).map((row) => ({
        session_id: String(row.session_id),
        t_client: toDateOrNull(row.t_client),
        t_server: toDate(row.t_server),
        type: String(row.type),
        variant: (row.variant ?? null) as ReportRows["events"][number]["variant"],
        node: (row.node ?? null) as string | null,
        data: toData(row.data),
      })),
      surveys: (surveys ?? []).map((row) => ({
        session_id: String(row.session_id),
        variant: (row.variant ?? null) as ReportRows["surveys"][number]["variant"],
        question: String(row.question),
        answer: String(row.answer),
      })),
      signups: (signups ?? []).map((row) => ({ session_id: String(row.session_id), created_at: toDate(row.created_at) })),
    };
  }
}

// ---------------------------------------------------------------------------------------------
// Store selection
// ---------------------------------------------------------------------------------------------

const holder = globalThis as typeof globalThis & { __earscapeStore?: Store; __earscapeStoreUrl?: string };

/**
 * The store for this process: PgStore when DATABASE_URL is set, else one shared MemoryStore.
 * Kept on globalThis so the development server's hot reload does not lose the memory store.
 */
export function getStore(): Store {
  const url = process.env.DATABASE_URL?.trim() ?? "";
  if (holder.__earscapeStore !== undefined && holder.__earscapeStoreUrl === url) return holder.__earscapeStore;

  if (url !== "") {
    holder.__earscapeStore = new PgStore(url);
  } else {
    const message = "DATABASE_URL is not set: using an in-memory store, nothing is persisted.";
    if (process.env.NODE_ENV === "production") console.error(message);
    else console.warn(message);
    holder.__earscapeStore = new MemoryStore();
  }
  holder.__earscapeStoreUrl = url;
  return holder.__earscapeStore;
}

/** Tests: use this store until the next call (pass undefined to go back to the environment). */
export function setStoreForTests(store: Store | undefined): void {
  holder.__earscapeStore = store;
  holder.__earscapeStoreUrl = store === undefined ? undefined : (process.env.DATABASE_URL?.trim() ?? "");
}
