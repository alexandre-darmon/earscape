-- Earscape test database (PRD 14.8). Neon Postgres, EU region.
-- Run with: psql "$DATABASE_URL" -f web/db/schema.sql
-- Safe to run again: every statement uses "if not exists".
-- Nothing else is stored: no audio, no IP address, no full user agent, no names.
-- Tester labels come from TEST_TOKENS (PRD 14.7). Data is deleted 90 days after the test (PRD 17.4).

create table if not exists sessions (
  id                  uuid        primary key default gen_random_uuid(),
  tester              text        not null,
  created_at          timestamptz not null default now(),
  ab_order            text        not null check (ab_order in ('plain-rich', 'rich-plain')),
  platform            text        check (platform in ('ios', 'android', 'desktop')),
  headphone_check     text        check (headphone_check in ('pass', 'fail', 'retry_pass')),
  consent_at          timestamptz,
  consent_transcripts boolean     not null default false
);

create table if not exists events (
  id         bigint      generated always as identity primary key,
  session_id uuid        not null references sessions (id) on delete cascade,
  t_client   timestamptz,
  t_server   timestamptz not null default now(),
  type       text        not null,
  variant    text        check (variant in ('plain', 'rich')),
  node       text,
  data       jsonb       not null default '{}'::jsonb
);

create index if not exists events_session_id on events (session_id);

-- variant is null for the final questions (Q3 to Q8).
create table if not exists surveys (
  session_id uuid not null references sessions (id) on delete cascade,
  variant    text check (variant in ('plain', 'rich')),
  question   text not null,
  answer     text not null
);

create index if not exists surveys_session_id on surveys (session_id);

create table if not exists signups (
  email      text        not null,
  created_at timestamptz not null default now(),
  session_id uuid        references sessions (id) on delete cascade
);

-- Written only when sessions.consent_transcripts is true (PRD 17.4).
create table if not exists transcripts (
  session_id uuid        not null references sessions (id) on delete cascade,
  node       text        not null,
  turn       integer     not null,
  text       text        not null,
  intent     text        not null,
  created_at timestamptz not null default now()
);
