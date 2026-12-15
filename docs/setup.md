# Setup: from this repository to Test 1 and Test 2

The owner's checklist, in order. Each step says what to run, what to expect, and where values come from. PRD sections are given in parentheses.

Steps were written on a Linux build machine without a Mac, a Vercel account, a database or API keys. Each section says what could be checked there:

- **Checked here**: the command was run on the build machine on 2026-12-15 and gave the result shown.
- **Not run here**: it needs the Mac, a Vercel or Mistral account, phones or testers. Follow it as written and note what differs in `docs/decisions.md`.

Never commit a `.env` file, a token, an API key, a recording or tester data. The repository is public.

## Where settings live

Two local files, both ignored by git:

| File | Used by | Holds |
| --- | --- | --- |
| `.env` at the repository root | `immerscore publish`, `immerscore eval --talk`, `npm run report` | The production values: `BLOB_READ_WRITE_TOKEN`, `DATABASE_URL`, `TEST_TOKENS`, `PUBLIC_BASE_URL`, `STORY_ID` |
| `web/.env.local` | `npm run dev` and `npm run dev:story` | Development values: a development token in `TEST_TOKENS`, `STORY_BASE_URL=/dev-story`, `TEST_PHASE`. No `DATABASE_URL`, so the local app uses its in-memory store and never writes to the test database |

The scripts read the process environment first, then these files. `immerscore publish` reads `.env` before `web/.env.local`, so the production `TEST_TOKENS` in `.env` wins.

## 1. Mac setup

**Not run here** (needs the Mac). The base install and `doctor` were **checked here** on Linux.

- [ ] Install the tools with Homebrew: `brew install uv ffmpeg node`. Node must be version 22 or later (`node --version`). For applying the database schema later, also `brew install libpq` (it provides `psql`, at `$(brew --prefix libpq)/bin/psql`).
- [ ] Clone the repository and work from its root folder.
- [ ] Install the engine with the model extras (Apple Silicon only):

  ```sh
  uv sync --project engine --extra voxtral --extra chatterbox --extra whisper
  ```

  `uv run` keeps the extras. A later `uv sync --project engine` without the `--extra` flags removes them: run the line above again.
- [ ] Run `uv run --project engine immerscore doctor`. Expect `OK` for Python 3.12, uv, ffmpeg, `AAC encoder: aac_at` (Apple's encoder; Homebrew's ffmpeg has it), RAM and the three extras. The model lines say `not downloaded yet (fetched on first use)`: Voxtral (about 2.5 GB), Chatterbox and Whisper large-v3-turbo download from Hugging Face the first time they are used. Checked here on Linux: 6 items missing (the extras and models), 0 required, exit code 0.
- [ ] Run `uv run --project engine immerscore doctor --fetch-assets`. It downloads the SADIE II HRTF file (subject D2, Neumann KU100, 48 kHz) into `.cache/immerscore/hrtf/` and prints its SHA-256 and a line for `engines.yaml`. Before using it (PRD 21, Q4 and Q20):
  1. Read the license at <https://www.york.ac.uk/sadie-project/database.html> and check that it is Apache 2.0, as `docs/third-party.md` says.
  2. Write the printed SHA-256 as `SHA256` in `engine/immerscore/hrtf.py`, so a later download is checked.
  3. Set `spatial: { mode: hrtf, sofa: <the printed path> }` in `engines.yaml`. Until then the `simple` spatializer is used; it needs no file.
- [ ] Optional, for cue translation: install Ollama (`brew install ollama`, then start the Ollama app or `ollama serve`), pull a model (`ollama pull <model>`, for example `qwen2.5:7b`), check its license, and set in `engines.yaml`:

  ```yaml
  translate: { engine: ollama, model: "<model>" }
  ```

  Add the model and its license to `docs/third-party.md`. Translation is only used for cues without `en=` whose engine needs an English prompt, which means after spike S2 adds a sound model. Every cue of the reference story already has `en=`, so the reference story does not need it (PRD 21, Q19).

## 2. Sound sources for the rich version

**Not run here** (needs sound files or the Mac).

Today no sound model is installed: `woosh`, `stableaudio3` and `soulx` wait for spike S2 (PRD 18.1). Without a sound source, ambiences, effects, music and singing fall back to the `fake` engine, and `immerscore publish` refuses a render that holds fake audio. Before the first real render, choose at least one of:

- [ ] **A local sound library** (works today). Make a folder that git ignores, for example `.cache/library/`, with CC0 sound files and an `index.csv` with the columns `file, keywords, license, source` (keywords separated by `;`). Set `library: { path: .cache/library }` in `engines.yaml`. `doctor` then shows `library (ok)` for `sfx` and `music`. Add the library and its source to `docs/third-party.md`.
- [ ] **Spike S2** (2 hours per candidate): ask a coding agent to add one engine file per model that runs on the Mac, then set the order in `engines.yaml`.
- [ ] **Recorded files**: a cue with `file=<name>` plays `assets/<name>`, with one line in `assets/LICENSES.md`. The library does not serve `SING` cues, so the reference story's humming behind a window needs a recording (a phone is enough, PRD 19) or a singing model from spike S2. Recordings are ignored by git; see PRD 21, Q14 before pushing a story that names one.

## 3. Casting and the first real render

**Not run here** (needs the Mac and the models). `check` was **checked here**: 0 errors, 3 warnings (the three voices are still `TODO`).

- [ ] Rewrite the story text (owner task O1), then run `uv run --project engine immerscore check stories/ep00-la-crue` until it shows 0 errors.
- [ ] Cast each voice (O2). For each name in `cast.yaml`:

  ```sh
  uv run --project engine immerscore cast stories/ep00-la-crue NARRATOR
  ```

  Open `dist/ep00-la-crue/review.html` and listen to the Casting section. Voxtral has two French voices, `fr_female` and `fr_male`, so it offers two candidates. Write the chosen one as `voice:` in `cast.yaml`. To clone a voice instead, set `engine: chatterbox` and `reference: voices/<file>.wav`, put the recording in `stories/ep00-la-crue/assets/voices/`, and run `cast` again: it offers the recordings of that folder. Only synthetic voices or recordings of people who agreed in writing (PRD 17.7).
- [ ] Render both versions with 2 takes per line, keeping the Mac awake:

  ```sh
  caffeinate -i uv run --project engine immerscore render stories/ep00-la-crue
  ```

  Close other apps first: the engine stops if free RAM falls below 20%. A cold render should take 45 minutes or less (`render-report.json`); a stopped render continues where it stopped when run again.
- [ ] Read the summary printed at the end, then `dist/ep00-la-crue/eval-report.md` and `review.html`. Every blocking eval must pass. For a weak take, copy the `immerscore pick` command shown under it on the review page, or change the text, and render again. Only what changed is generated again.
- [ ] Commit `stories/ep00-la-crue/score.lock.json`: the engine writes it and it is part of the story.

## 4. Listening check (O3)

**Not run here** (needs headphones and the real render).

- [ ] On headphones, play every scene of both versions on `review.html`. Check: each voice fits its character; positioned sounds come from the side the partition says; the narrator stays clear over the rain and music; plain and rich sound equally loud; choice loops have no click at the loop point.
- [ ] Note what needs changing. The mix settings were set by measurement, not by ear (PRD 21, Q23): the width of the `simple` spatializer (`PAN_WIDTH`), the room levels (`PRESETS`) and the loop seam warning (`SEAM_WARNING_DB`). Ask a coding agent to tune them, then render again.
- [ ] Optional, the player on the Mac: put `STORY_BASE_URL=/dev-story` and a development token in `web/.env.local`, then in `web/`: `npm install`, `npm run dev:story`, `npm run dev`, and open `http://localhost:3000/test/<token>`.
- [ ] Record "O3 done" and what changed in `docs/decisions.md`.

## 5. Vercel project

**Not run here** (needs a Vercel account).

- [ ] In Vercel, add a new project from the GitHub repository. Set **Root Directory** to `web`. The framework (Next.js), install and build commands are detected; keep them. Node.js version: 22.x or later.
- [ ] Region: `web/vercel.json` pins the functions to `cdg1` (Paris). After the first deployment, check in the project's settings that functions run in Paris (PRD 10.2, 17.4).
- [ ] Deployment protection: the production URL must open without a Vercel login, because testers use it. Preview deployments can stay protected. To run the golden set against a protected preview, set `VERCEL_AUTOMATION_BYPASS_SECRET` in your shell (Vercel gives it under Deployment Protection).
- [ ] Environment variables, from `web/.env.example`. Set them for Production. Each change needs a new deployment (Redeploy) to take effect.

| Variable | Test 1 | Test 2 | Where the value comes from |
| --- | --- | --- | --- |
| `TEST_TOKENS` | JSON map of the Test 1 tokens and EVAL tokens | A new map for the Test 2 testers | You generate it (section 8). Copy the same value into your `.env` |
| `TEST_PHASE` | `1` | `2` | Fixed |
| `STORY_BASE_URL` | Vercel Blob public base URL | Same | Printed as `STORY_BASE_URL=...` by the first real `immerscore publish` (section 7) |
| `STORY_ID` | `ep00-la-crue` | Same | The story folder name |
| `DATABASE_URL` | Set by the Neon integration | Same | Section 6. Do not type it by hand |
| `MISTRAL_API_KEY` | Leave unset | Your key | Mistral console (console.mistral.ai), API keys. Mark it sensitive |
| `TALK_STT_MODEL` | Leave unset | The transcription model kept in spike S4, for example `voxtral-mini-latest` | Section 11 |
| `TALK_LLM_MODEL` | Leave unset | `ministral-8b-2512` | Chosen with the golden set (`docs/decisions.md`, "Talk classifier model") |
| `TALK_LLM_BASE_URL` | Leave unset | Leave unset (Mistral is used) | Only for comparing models through OpenRouter on a local app |
| `TALK_LLM_API_KEY` | Leave unset | Leave unset (`MISTRAL_API_KEY` is used) | Same |
| `BLOB_READ_WRITE_TOKEN` | Set by the Blob store connection | Same | Section 7. The app does not read it; `publish` reads it from your `.env` |
| `PUBLIC_BASE_URL` | Not needed on Vercel | Not needed | Only in your `.env`: the production URL, `https://<project>.vercel.app`, for the links that `publish` prints |

- [ ] Check after deploying: `https://<project>.vercel.app/` and `/test/wrong-token` answer « Lien introuvable » (404). A valid token shows « Histoire indisponible » until the story is published.

## 6. Neon database

**Not run here** (needs Vercel and Neon).

- [ ] In the Vercel dashboard, Storage, create a Neon Postgres database from the Marketplace. Region: Frankfurt (AWS `eu-central-1`), so data stays in the EU (PRD 17.4). Postgres 15 or later (Neon's default is newer). Connect it to the project: Vercel then sets `DATABASE_URL`.
- [ ] Copy the connection string (from the Neon console, or the database page in Vercel) into your `.env` as `DATABASE_URL=...`. Not into `web/.env.local`.
- [ ] Apply the schema from the repository root:

  ```sh
  "$(brew --prefix libpq)/bin/psql" "$DATABASE_URL" -f web/db/schema.sql
  ```

  Or paste `web/db/schema.sql` into the SQL Editor of the Neon console and run it. It can be run again safely. If tables exist from an older version of the file, drop them first (the file's header says how): there is no data to keep before Test 1.
- [ ] Redeploy, so the app uses the database. Without `DATABASE_URL` the app still works but keeps nothing (an error line in the Vercel logs says so).
- [ ] The `psql` commands of the next sections expect `psql` on your PATH and `DATABASE_URL` in your shell. In a terminal at the repository root: `export PATH="$(brew --prefix libpq)/bin:$PATH"` and `set -a; source .env; set +a`.

## 7. Vercel Blob, publish and test links

**Not run here**, except `publish --dry-run --allow-fake`, **checked here** on the fake render: 40 files listed (the manifest, 36 AAC files, 2 FLAC loops, then `current.json`), nothing uploaded, and two notes that `TEST_TOKENS` and `PUBLIC_BASE_URL` were not set.

- [ ] In the Vercel dashboard, Storage, create a Blob store and connect it to the project. If Vercel asks for a region, pick one in the EU. Copy its read-write token into your `.env` as `BLOB_READ_WRITE_TOKEN=...`.
- [ ] Fill your `.env` (repository root):

  ```sh
  BLOB_READ_WRITE_TOKEN=...
  DATABASE_URL=...
  TEST_TOKENS='{"<token>":"T01", ... ,"<token>":"EVAL01"}'
  PUBLIC_BASE_URL=https://<project>.vercel.app
  STORY_ID=ep00-la-crue
  ```

- [ ] Install the web dependencies once (the upload script uses them): `cd web && npm install`.
- [ ] Check without uploading: `uv run --project engine immerscore publish stories/ep00-la-crue --dry-run`. It refuses when a blocking eval failed or was not measured, when the render holds fake audio, or when the manifest's version differs from `version` in `story.score.md`.
- [ ] Publish: `uv run --project engine immerscore publish stories/ep00-la-crue`. It uploads the manifest and the audio files it names, then `current.json`, and prints `STORY_BASE_URL=...` and one test link per tester, sorted by label; EVAL links are marked as dry runs.
- [ ] The first time: set `STORY_BASE_URL` in Vercel to the printed value and redeploy.
- [ ] Optional rehearsal before the real render: publish the fake render with `--allow-fake` and play it with an EVAL link. The real publish of the same version replaces it.
- [ ] To publish a changed story, bump `version` in `story.score.md`, render, publish. Do not publish while testers are listening.

## 8. Tokens for the testers

**Not run here.**

- [ ] Generate one random token per tester, plus two for your own dry runs:

  ```sh
  for label in T01 T02 T03 T04 T05 T06 T07 T08 T09 T10 EVAL01 EVAL02; do echo "$label $(openssl rand -hex 8)"; done
  ```

- [ ] Build `TEST_TOKENS` as a JSON map from token to label: `{"3f9a1c0b7e2d4a65":"T01", ...}`. Labels only, never a name. Labels that start with `EVAL` are dry runs: they stay out of the report and out of the A/B balance.
- [ ] Keep the list of which person has which label outside the repository, in a private note.
- [ ] Set the same `TEST_TOKENS` in Vercel and in your `.env`, redeploy, then run `immerscore publish` again (or `--dry-run`) to print the links.
- [ ] To close one link, remove its token and redeploy: the link then answers 404.

## 9. Dry runs and spike S1 on phones

**Not run here** (needs an iPhone, an Android phone and earphones). Time box: 2 hours (PRD 18.1).

- [ ] On an iPhone (Safari) and an Android phone (Chrome), with earphones, play one whole session each from the production URL with an EVAL link. Check: the first sound within 3 seconds of « Commencer » on 4G; the headphone check; no gap or click in the choice loop; no silence during choices; crossfades; « Reprendre » after a call or after switching apps; what happens when the screen locks (the welcome screen already says « garde l'écran allumé »).
- [ ] Also check two open points (PRD 21, Q29 and Q30): that Safari does not reload the tab on an older iPhone, and that the loop has no click on the Android phone.
- [ ] Check that the data arrived: `psql "$DATABASE_URL" -c "select tester, ab_order, platform, headphone_check from sessions"` shows your EVAL sessions, and `select type, count(*) from events group by type` shows their events.
- [ ] M4 asks for a report generated from 2 dry-run sessions, but the report leaves EVAL sessions out (PRD 21, Q43). To see a full report page: add two tokens labeled `DRY01` and `DRY02`, play one session with each (they get the two A/B orders), run `npm run report -- --test 1` in `web/`, read `docs/tests/test-1-results.md` (do not commit it), then delete them before Test 1: `psql "$DATABASE_URL" -c "delete from sessions where tester like 'DRY%'"` (their events and answers go with them), and remove the two tokens.
- [ ] Record what works and what to tell listeners in `docs/decisions.md` (spike S1), and update the tester instructions in `docs/tests/protocol.md` if needed.

## 10. Test 1, then the report

**Not run here.**

- [ ] Run Test 1 with the protocol in [docs/tests/protocol.md](tests/protocol.md) (O5).
- [ ] Log your own working time for H5 in `docs/tests/owner-log.md`, one line per work session: `- 2026-12-20: 2.5 h, rewrote the bridge scene`. The report counts 8 hours as one day.
- [ ] After the last tester, from `web/`:

  ```sh
  npm run report -- --test 1 --since <first day of the test, for example 2026-12-18>
  ```

  It writes `docs/tests/test-1-results.md`. Read the free-text answers and remove anything personal before committing the page. How to read it: [docs/tests/protocol.md](tests/protocol.md).
- [ ] 90 days after the test, delete the data (PRD 17.4): `psql "$DATABASE_URL" -c "delete from sessions where created_at < now() - interval '90 days'"`. A tester's deletion request: delete their sessions by label.

## 11. Spike S4, then Test 2 settings

**Not run here** (needs a Mistral key and recordings). Time box: 1 hour (PRD 18.1). The classifier part of S4 is done: Ministral 3 8B passed the golden set ([docs/tests/talk-eval-2026-12-15-model-choice.md](tests/talk-eval-2026-12-15-model-choice.md)).

- [ ] Create a Mistral API key (console.mistral.ai). Keep it in your shell or in `.env`, never in a committed file.
- [ ] Record 10 short French phrases in noise (rain, street, public transport) on a phone, for example inputs of the golden set. Convert each to WAV 16 kHz mono, as the player sends it:

  ```sh
  ffmpeg -i phrase01.m4a -ac 1 -ar 16000 -c:a pcm_s16le phrase01.wav
  ```

- [ ] Transcribe each one and time it:

  ```sh
  time curl -s https://api.mistral.ai/v1/audio/transcriptions -H "Authorization: Bearer $MISTRAL_API_KEY" -F model=voxtral-mini-latest -F language=fr -F file=@phrase01.wav
  ```

  Compare the text with what was said. Keep the recordings outside the repository and delete them afterwards.
- [ ] Record the transcription model, its accuracy and its latency in `docs/decisions.md`.
- [ ] In Vercel, set `TEST_PHASE=2`, `MISTRAL_API_KEY`, `TALK_STT_MODEL` (the model kept above) and `TALK_LLM_MODEL=ministral-8b-2512`; leave `TALK_LLM_BASE_URL` and `TALK_LLM_API_KEY` unset. Generate new tokens for the Test 2 testers (labels `T11` to `T20`, plus EVAL tokens) and update `TEST_TOKENS` in Vercel and `.env`. Redeploy.
- [ ] Run the golden set against the deployment (it uses the first EVAL token of `TEST_TOKENS` in `.env`):

  ```sh
  uv run --project engine immerscore eval stories/ep00-la-crue --talk --endpoint https://<project>.vercel.app --strict
  ```

  It must reach 90% or more with 0 critical errors. The report goes to `docs/tests/talk-eval-<date>.md`.
- [ ] M5 acceptance: play 20 spoken turns with an EVAL link, then read their latency (target p50 at most 2.5 s, p95 at most 4 s). The player logs it in each `talk_turn` event, from the end of the recording to the server's answer; the reply starts right after:

  ```sql
  select count(*),
         percentile_disc(0.5) within group (order by (data->>'latency_ms')::numeric) as p50_ms,
         percentile_disc(0.95) within group (order by (data->>'latency_ms')::numeric) as p95_ms
  from events where type = 'talk_turn' and data->>'mode' = 'voice' and data->>'latency_ms' is not null;
  ```

- [ ] With `MISTRAL_API_KEY` removed (and a redeploy), a talk scene must fall back to the tap options. Put the key back afterwards.
- [ ] Run Test 2 (O7) with the Test 2 part of the protocol, then `npm run report -- --test 2 --since <first day of Test 2>`.
