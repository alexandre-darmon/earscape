# Earscape

Interactive audio stories for headphones: you listen, you decide with a tap, or you talk to the characters.

## What it does

- An author writes a branching story as a **partition**: text, branches and sound cues in one Markdown file.
- The `immerscore` engine renders it offline on a Mac with open models: one voice per character, ambiences, sound effects, music and binaural placement, in two versions (**plain**: one narrator, no cues; **rich**: full sound design) at the same loudness. Automatic evals check every file.
- A web player plays it on a phone. At a choice, the listener taps. In a talk scene, the listener taps, speaks or types; a model maps the words to one of the intents the author wrote, and the character answers with a pre-rendered line. The player runs a blind A/B test of the two versions.

## How it works

```
 OWNER'S MAC (offline)                          VERCEL (online)
 stories/<id>/story.score.md + cast.yaml        Next.js player (web/)
            |                                     /test/<token>   screens, story state
 immerscore check    parse, validate              /api/session, events, survey, signup
 immerscore render   voices, cues, mix,           /api/talk  -->  Mistral: speech-to-text + intent
                     master, encode, evals            |
            |                                         v
 immerscore publish  ----------------------->  Vercel Blob (audio + manifest)    Neon Postgres (EU)
```

The Mac produces, the web only plays. No generation model runs on a server. The only AI calls at runtime are speech-to-text and intent mapping in talk scenes. Details: [PRD.md](PRD.md), section 9.

## Quick start for authors

You need [uv](https://docs.astral.sh/uv/) and `ffmpeg`. From the repository root:

```sh
uv sync --project engine                                              # base install, no model
uv run --project engine immerscore check stories/ep00-la-crue         # errors and warnings with line numbers
uv run --project engine immerscore --engine fake render stories/ep00-la-crue   # whole pipeline, placeholder audio
```

The fake render writes `dist/ep00-la-crue/`: encoded files, `manifest.json`, `review.html`, `eval-report.md` and `render-report.json`. A real render (`immerscore render stories/ep00-la-crue`, without `--engine fake`) needs the model extras on a Mac with Apple Silicon: see [docs/setup.md](docs/setup.md).

## The partition format in ten lines

```markdown
## scene intro
[AMBIENCE pluie battante, la nuit | id=rain, vol=-20dB, en="heavy rain at night"]
Il pleut depuis trois jours sur Vaulx.
BASTIEN (dur, épuisé): La vanne reste fermée.
[SFX tonnerre lointain | pos=right-far, at=+0.4s]
@set clue_lantern
-> lock if need_found
-> path
```

1. The file starts with YAML front matter: `id`, `title`, `lang`, `version`, `status`, `start` and `flags`.
2. `## <type> <id>` starts a node: `scene`, `choice` or `talk`, with a kebab-case id.
3. A plain line is narration, read by `NARRATOR`.
4. `NAME (direction): text` is a line of a cast member from `cast.yaml`; the direction is a style hint.
5. `[TYPE description | params]` is a sound cue: `AMBIENCE`, `MUSIC`, `SFX`, `SING`, `PAUSE`, `MOVE` or `STOP`.
6. `en=` gives the English prompt for sound models; `pos=`, `vol=` and `at=` place the cue in space, level and time.
7. `@set` and `@unset` change flags when the scene ends.
8. `-> target if <expr>` lines come last; the first true one wins and the last one has no condition. `END` ends the story.
9. A `choice` node holds one fenced YAML block: a prompt and 2 or 3 options.
10. A `talk` node holds one fenced YAML block: goal, intents, pre-written replies, tap options, end rules and debrief.

The full format is in [PRD.md](PRD.md), sections 11 (partition) and 12 (`cast.yaml`).

## Writing a story

1. Copy the layout of the reference story, [stories/ep00-la-crue/](stories/ep00-la-crue/): `story.score.md`, `cast.yaml` and `assets/LICENSES.md`. Its talk scene `bastien` is a complete example of intents, replies and end rules.
2. Run `immerscore check` after each edit. It prints every problem as `story.score.md:42: error: ...` in under a second, then the stats (paths, words, estimated duration).
3. Run `immerscore graph` to see the branches. The reference story's diagram is in [docs/graphs/ep00-la-crue.md](docs/graphs/ep00-la-crue.md).
4. Cast the voices with `immerscore cast`, render, listen on `review.html`, fix weak takes with `immerscore pick`, render again. Only what changed is generated again.

## Repository layout

| Path | What it holds |
| --- | --- |
| `PRD.md` | Product requirements: the source of truth for what to build |
| `CLAUDE.md` | Rules for coding agents working on this repository |
| `engines.yaml` | Engine order per kind, translation, spatializer and sound library settings |
| `spec/` | Contracts shared by the engine and the web: manifest schema, expression and talk test vectors, golden set format |
| `engine/` | Python package `immerscore` (uv project): partition parser and checker, engines, mixer, encoder, evals, publish |
| `web/` | Next.js player and API, deployed on Vercel: screens, story runtime, audio engine, database, report |
| `stories/` | Partitions. `ep00-la-crue` is the reference story and the main test fixture |
| `docs/` | `decisions.md` (decisions taken during the build), `third-party.md` (licenses), `setup.md` (owner checklist), `tests/` (protocol and results) |

Generated and never committed: `.cache/` (takes, transcripts, downloaded files), `dist/` (renders), `.env` files, `web/public/dev-story/`.

## Install and run

### Engine

```sh
uv sync --project engine                                    # base dependencies only (CI and Linux)
uv run --project engine immerscore doctor                   # what is installed, what is missing
```

On the owner's Mac (Apple Silicon), the model extras add Voxtral (voices), Chatterbox (voice cloning), Whisper (transcription for the evals) and Stable Audio 3 small (effects, ambiences and music): `uv sync --project engine --extra voxtral --extra chatterbox --extra whisper --extra stableaudio3`. Models load one at a time, and the engine stops with a message when less than 20% of RAM is free before or after loading one. The Stable Audio 3 weights may need a Hugging Face login, and spike S2 still has to measure them on the Mac: see [docs/setup.md](docs/setup.md), section 2.

### Without any model: the fake engine

`immerscore --engine fake <command>`, or `IMMERSCORE_ENGINE=fake`, replaces every engine by `fake`: speech-shaped noise of the right length for lines, noise for ambiences, a tone for music. The whole pipeline runs on any machine, and the lock goes to `.cache/`, so the committed `score.lock.json` never changes. `immerscore publish` refuses a fake render unless `--allow-fake` is given for a rehearsal.

### Web player

Node 22 or later. From `web/`:

```sh
npm install
cp .env.example .env.local        # then set STORY_BASE_URL=/dev-story and keep a test token in TEST_TOKENS
npm run dev:story                 # copies ../dist/<id>/ into public/dev-story/ (render the story first)
npm run dev                       # open http://localhost:3000/test/<token>
```

Without `DATABASE_URL`, the API uses an in-memory store, so development needs no database. Every variable is described in [web/.env.example](web/.env.example).

## Commands

| Command | What it does |
| --- | --- |
| `immerscore doctor [--fetch-assets]` | Checks Python, uv, ffmpeg, free RAM, model extras and files; `--fetch-assets` downloads the HRTF file into `.cache/` |
| `immerscore check <story> [--json]` | Validates a partition and its cast; prints findings with line numbers and the stats |
| `immerscore graph <story> [--format mermaid\|dot] [--out FILE]` | Writes the branch diagram |
| `immerscore cast <story> <NAME> [--candidates N] [--line TEXT]` | Says one line in several candidate voices and adds them to `review.html` |
| `immerscore render <story> [--variant plain\|rich\|both] [--only NODE] [--takes N] [--strict]` | Plans, generates, mixes, encodes, evaluates and exports to `dist/<id>/` |
| `immerscore pick <story> <asset-key> <take>` | Pins a take in `score.lock.json` |
| `immerscore eval <story> --audio` | Runs the audio evals again on the last render |
| `immerscore eval <story> --talk [--endpoint URL] [--golden FILE]` | Validates the golden set; with `--endpoint`, runs it against `/api/talk` and writes a report in `docs/tests/`, or in `.cache/immerscore/talk-eval/` for a golden file outside `stories/` |
| `immerscore publish <story> [--dry-run] [--allow-fake]` | Uploads the render to Vercel Blob and prints the test links |
| `npm run dev` | Starts the player locally |
| `npm run dev:story` | Serves the last local render to the development player |
| `npm test` | Runs the Vitest suite |
| `npm run typecheck` | Checks the TypeScript types, and that the story runtime uses no browser or Node API |
| `npm run build` | Builds the app as Vercel does |
| `npm run e2e` | Plays one whole session in Chromium with Playwright (needs a fake render) |
| `npm run report -- --test 1 [--since DATE]` | Writes `docs/tests/test-1-results.md` from the test database |
| `npm run upload` | The upload script that `immerscore publish` runs |

Run `immerscore` commands from the repository root as `uv run --project engine immerscore ...`, and `npm` commands from `web/`.

## Tests and CI

- Engine: `uv run --project engine pytest` and `uv run --project engine ruff check engine`. The suite renders the reference story with the fake engine.
- Web: `npm test`, `npm run typecheck` and `npm run build` in `web/`; `npm run e2e` for the end-to-end session.
- Both implementations of the expression language and of the talk turn algorithm run the same vectors from `spec/`.
- GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs three jobs on every push: the engine (lint, tests, `check`, a strict fake render, and a check that nothing was written in `stories/`), the web (tests, types, build), and the Playwright session on a fake render. No model is installed in CI.

## Status

Built with coding agents from [PRD.md](PRD.md); every choice made during the build is in [docs/decisions.md](docs/decisions.md). Milestones M0 to M5 (partition, voices, rich mix, evals, player, A/B test, publish, report, voice and text in talk scenes) are built and tested with the fake engine; the talk classifier was chosen with the golden set. The rich version uses the SADIE II HRTF file (`immerscore doctor --fetch-assets`), and Stable Audio 3 small, the first choice of the [S2 research](docs/spikes/s2-desk-research.md), rendered the story's sounds on the build machine. Still to do before Test 1: the final story text, casting real voices, listening to the sounds and timing them on the Mac (spike S2), the listening check and the phone checks of spike S1. Before Test 2: spike S4 (speech-to-text) and 20 real spoken turns. The owner's steps are in [docs/setup.md](docs/setup.md) and the test protocol in [docs/tests/protocol.md](docs/tests/protocol.md). A short audio demo will be added after Test 1.

## Related

- [book2audio](https://github.com/alexandre-darmon/book2audio): ebooks to audiobooks on a Mac. Earscape reuses its Voxtral integration.
- [evalblink](https://github.com/alexandre-darmon/evalblink)

## License

- Code: MIT, see [LICENSE](LICENSE).
- Models, datasets and sounds have their own licenses, listed in [docs/third-party.md](docs/third-party.md). Every rendered asset carries its license in `score.lock.json` and in `manifest.json`.
- The Voxtral voice model weights are CC BY-NC 4.0 (non-commercial). Tests are non-commercial; any paid use needs another voice engine or a commercial license.
- Sound effects, ambiences and music of the `stableaudio3` engine come from Stable Audio 3 small, under the Stability AI Community License. Powered by Stability AI.
- Story texts are not covered by the MIT license (see PRD section 21).
