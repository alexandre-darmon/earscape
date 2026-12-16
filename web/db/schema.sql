-- Earscape test database (PRD 14.8). Neon Postgres 15 or later, EU region.
--
-- How to apply it on Neon:
--   1. In the Vercel dashboard, add Neon from the Marketplace (region: Frankfurt, eu-central-1).
--      Vercel then sets DATABASE_URL for the project.
--   2. Copy DATABASE_URL into the repository's root .env, never into web/.env.local: there, every
--      `npm run dev` session would be written to the test database (docs/setup.md, section 6).
--      Never commit it.
--   3. From the repository root, load it into your shell (set -a; source .env; set +a), then:
--      psql "$DATABASE_URL" -f web/db/schema.sql
--      (or paste this file into the SQL Editor of the Neon console and run it).
-- Safe to run again: every statement uses "if not exists". A table created by an older version of
-- this file keeps its old constraints. Before Test 1 there is no data to keep, so drop the five tables
-- (drop table transcripts, signups, surveys, events, sessions;) and run this file again.
--
-- Nothing else is stored: no audio, no IP address, no full user agent, no names (PRD 17.4).
-- Tester labels come from TEST_TOKENS (PRD 14.7). Data is deleted 90 days after the test:
--   delete from sessions where created_at < now() - interval '90 days';
-- Every other table follows (on delete cascade). Deleting one session removes all of its data.

create table if not exists sessions (
  id                  uuid        primary key default gen_random_uuid(),
  tester              text        not null check (length(tester) between 1 and 64),
  created_at          timestamptz not null default now(),
  ab_order            text        not null check (ab_order in ('plain-rich', 'rich-plain')),
  platform            text        not null check (platform in ('ios', 'android', 'desktop')),
  headphone_check     text        check (headphone_check in ('pass', 'fail', 'retry_pass')),
  consent_at          timestamptz,
  consent_transcripts boolean     not null default false
);

create index if not exists sessions_created_at on sessions (created_at);

-- t_client is the player's clock, t_server the database clock. 'talk_call' is written by the server (M5).
create table if not exists events (
  id         bigint      generated always as identity primary key,
  session_id uuid        not null references sessions (id) on delete cascade,
  t_client   timestamptz,
  t_server   timestamptz not null default now(),
  type       text        not null check (type in (
               'session_start', 'headphone_check', 'consent', 'version_start', 'segment_start',
               'segment_end', 'choice_shown', 'choice_made', 'reprompt_played', 'talk_start',
               'talk_turn', 'talk_fallback', 'talk_outcome', 'version_end', 'pause', 'resume',
               'error', 'talk_call')),
  variant    text        check (variant in ('plain', 'rich')),
  node       text        check (length(node) between 1 and 100),
  data       jsonb       not null default '{}'::jsonb check (jsonb_typeof(data) = 'object')
);

create index if not exists events_session_id on events (session_id, id);

-- Each /api/talk call is one 'talk_call' event (numbers and ids only, never what was said). The rate
-- limits of PRD 14.7 (30 per session, 6 per minute) count them with this index.
create index if not exists events_talk_calls on events (session_id, t_server) where type = 'talk_call';

-- variant is null for the final questions (Q3 to Q6 and Q8). Q7, the email, is in signups.
-- One answer per question and variant: sending it again replaces it.
create table if not exists surveys (
  session_id uuid not null references sessions (id) on delete cascade,
  variant    text check (variant in ('plain', 'rich')),
  question   text not null check (question in ('q1', 'q2', 'q3', 'q4', 'q5', 'q6', 'q8')),
  answer     text not null check (length(answer) between 1 and 2000),
  unique nulls not distinct (session_id, variant, question)
);

-- One email per session. The report counts them and never reads the address.
create table if not exists signups (
  email      text        not null check (length(email) between 3 and 254),
  created_at timestamptz not null default now(),
  session_id uuid        not null unique references sessions (id) on delete cascade
);

-- Written by /api/talk only in phase 2 (TEST_PHASE=2) and when sessions.consent_transcripts is true
-- (PRD 17.4): the transcript or the typed text, and the intent the server answered (before the player
-- applies requires and else).
create table if not exists transcripts (
  session_id uuid        not null references sessions (id) on delete cascade,
  node       text        not null,
  turn       integer     not null check (turn >= 0),
  text       text        not null,
  intent     text        not null,
  created_at timestamptz not null default now()
);

create index if not exists transcripts_session_id on transcripts (session_id);
