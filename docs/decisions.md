# Decisions

Decisions taken during the build, newest last. Each entry has a date, the decision and the reason. Locked product decisions are in PRD section 20.

## 2026-12-15: Spike S3, Voxtral in book2audio

Decision: `engines/tts_voxtral.py` follows book2audio. Runtime: `mlx-audio` (`mlx_audio.tts.utils.load_model`) with `mistral-common[audio]`, Apple Silicon only. Model: `mlx-community/Voxtral-4B-TTS-2603-mlx-4bit` (2.5 GB on disk, about 3.5 GB of RAM, 2.7x real time on an M6). Voices: `fr_female` and `fr_male` in French; the voice also sets the language. The model returns 24 kHz audio, resampled to 48 kHz. Long text is cut on sentence ends, then commas, at 350 characters at most, as in book2audio. The seed is set with `mlx.core.random.seed` before each take.

Reason: the PRD asks to reuse the integration that the owner already validated on a full book.

## 2026-12-15: Voice cloning goes through Chatterbox

Decision: a cast member with `reference` uses the `chatterbox` engine (`mlx-community/chatterbox-fp16`, MIT license), as book2audio does. Voxtral in mlx-audio takes a preset voice, not a recording.

Reason: book2audio's cloning path is Chatterbox. It reads the first 10 seconds of the recording.

## 2026-12-15: Forcing the fake engine

Decision: `immerscore --engine fake <command>` or `IMMERSCORE_ENGINE=fake` replaces every engine by `fake`. In that mode the lock is written to `.cache/immerscore/locks/<story>.lock.json`, not to the story folder.

Reason: CI and development must run the whole pipeline without a model, and a fake render must never change the committed `score.lock.json`.

## 2026-12-15: Shared test vectors and manifest contract

Decision: `spec/expr-cases.json`, `spec/talk-rules-cases.json` and `spec/manifest.schema.json` are written first and are the contract between `engine/` and `web/`. The manifest adds a `cast` map (display names for captions), a `bed` on choice nodes (the loop of the preceding scene, as on talk nodes), and writes `else: "off_topic"` when an intent has `requires` and no `else`. An expression is parsed in full before its flags are checked, so a syntax error is reported before an unknown flag. On a talk intent, `set` is applied before `unset`.

Reason: both implementations must agree, and a contract written once avoids drift.

## 2026-12-15: Cache and dist at the repository root

Decision: the engine finds the repository root by walking up from the story folder to the first folder that holds `engines.yaml`. The cache is `<root>/.cache/immerscore/` and outputs go to `<root>/dist/<story id>/`.

Reason: commands give the same result from any working directory.

## 2026-12-15: Spike S2 waits for the owner's Mac

Decision: `woosh`, `stableaudio3` and `soulx` are registered in `engines.yaml` but report "not installed, spike S2 pending" until S2 runs on the Mac. Sound cues fall back to `library`, then `fake`.

Reason: S2 measures speed, memory and quality on Apple Silicon, which this build machine cannot do. The engine interface makes each one a single file to add.

## 2026-12-15: Web stack versions

Decision: the web app uses Next.js 16 (App Router, Turbopack), React 19, Tailwind CSS 4, Vitest 5 and TypeScript 7, installed with npm. The Geist font comes from the `geist` npm package, not from Google Fonts. `npm run typecheck` runs `next typegen` first, so it works on a fresh clone.

Reason: these are the current stable versions. The `geist` package ships the font files, so `npm run build` needs no network access to a font service.

## 2026-12-15: Token gate and 404 pages

Decision: `/test/<token>` renders only when the token is a key of `TEST_TOKENS`; any other token, the root page `/` and unknown paths return 404 with a French « Lien introuvable » page. A missing or malformed `TEST_TOKENS` makes every link return 404 and logs one error line, without the value. Tokens are kept in a `Map`, so names such as `constructor` never match. Every response carries `X-Robots-Tag: noindex, nofollow` and pages have a robots `noindex` meta tag. `web/vercel.json` pins functions to `cdg1`.

Reason: a wrong configuration must close the test, not open it. The 404 for a bad token is rendered by Next.js on the client from its error shell; the status code is 404 either way.

## 2026-12-15: Story runtime API details

Decision: `StoryRuntime` follows PRD 14.2 and adds four small things: `noInput()`, which the player calls when its wait timer runs out and which returns the choice reprompt or the talk idle line at most once per visit; `lastTalkStep`, the last talk input with its effective intent, `else_applied` and turn, for the `talk_turn` event; `debrief()`, the debrief text of the last talk outcome; and `resolveClip()`, which finds the text and audio behind a clip id. Clip ids are `reply:<reply_id>`, `not_understood`, `thinking`, `idle` and `reprompt`. Visible options keep their original index. The constructor checks every expression, target, reply and `else` of the manifest and throws on the first problems. Calls that do not match the current node throw.

Reason: the "once" rules of reprompt and idle stay in pure, tested code instead of the UI. A bad manifest fails when it loads, not in the middle of a test session.

## 2026-12-15: Runtime purity is checked by the compiler

Decision: `web/lib/runtime/tsconfig.json` compiles the runtime with only the ES2022 library, no DOM and no Node types. `npm run typecheck` runs it, so using `window`, `fetch` or `fs` in the runtime fails.

Reason: PRD 14.1 requires the runtime to have no browser API. A compiler check is simpler and stricter than a code review rule.

## 2026-12-15: Web test fixture checks types and schema together

Decision: the runtime fixture `web/tests/fixtures/ep00-mini.manifest.ts` is a TypeScript object declared with `satisfies Manifest`, and a test validates the same object against `spec/manifest.schema.json` with ajv (strict mode, `ajv-formats` for dates). It mirrors the structure of `stories/ep00-la-crue`.

Reason: the compiler checks the object against the TypeScript types and ajv checks it against the schema, so the two cannot drift apart without a failing check.

## 2026-12-15: Unknown intent ids in the talk runtime

Decision: `talk.ts` throws on an intent id that the talk does not define. Only intent ids, `off_topic` and `not_understood` are valid inputs.

Reason: the server maps any unknown classifier answer to `off_topic` (PRD 15.3) before the client sees it, so an unknown id in the client is a bug that should fail loudly in tests.

## 2026-12-15: Expression parser limits in the web runtime

Decision: `web/lib/runtime/expr.ts` treats as whitespace exactly the characters that Python's `str.isspace()` accepts, keeps chains of `&&` and `||` flat as the engine does, and rejects nesting of `(` and `!` deeper than 100 levels with a `syntax` error.

Reason: JavaScript's `\s` and Python's `isspace()` disagree on a few rare characters, and an absurdly nested expression crashed the parser with a stack overflow instead of a clear error. Real conditions use a handful of levels, so the limit never touches a story.

## 2026-12-15: The story runtime checks more of the manifest when it loads

Decision: `StoryRuntime` also rejects, before the story starts: a talk outcome (from an intent or an end rule) with no node in `outcomes`, a chain of `else` that loops, and a missing audio file for the chosen variant in a scene, reply, `thinking`, `not_understood`, `idle` or reprompt. Lookups of node, reply and clip ids use own properties only, so an id such as `constructor` never matches. `noInput()` returns nothing once the story has ended, so a late reprompt timer cannot crash the player.

Reason: each of these would otherwise fail in the middle of a test session. Loops and beds stay optional, as in the manifest contract.

## 2026-12-15: Runtime purity is also checked by a test

Decision: `web/tests/runtime-purity.test.ts` reads every file under `web/lib/runtime/`, subfolders included, and fails on an import from outside the runtime or on a browser or Node global such as `window`, `fetch`, `process` or `globalThis`. The runtime `tsconfig.json` now includes subfolders.

Reason: the compiler check ran only in `npm run typecheck`, skipped subfolders and could not see through a type cast. The test runs in `npm test`.

## 2026-12-15: Database schema

Decision: `web/db/schema.sql` creates the five tables of PRD 14.8 with `create table if not exists`, so it can be run again. Enumerated values (A/B order, platform, headphone check, variant) have check constraints. Every table that refers to a session deletes its rows when the session is deleted.

Reason: M0 asks for the Neon database with its schema. Deleting one session then removes all of a tester's data, which covers deletion on request and the 90-day retention (PRD 17.4).

## 2026-12-15: Engine project layout and lock

Decision: `engine/pyproject.toml` is a uv project (Python 3.12, hatchling, console script `immerscore`) with the base dependencies of PRD 10.2, a `dev` group (pytest, ruff) and three model extras, `voxtral`, `chatterbox` and `whisper`, each limited to macOS on Apple Silicon by an environment marker. `engine/uv.lock` resolves these extras from Linux without any `[tool.uv] environments` setting. A root `pytest.ini` points to `engine/tests`, so the commands of CLAUDE.md run from the repository root.

Reason: CI installs only the base dependencies, and the owner's Mac gets the same locked versions when it adds an extra.

## 2026-12-15: The partition checker is strict on fields and formats

Decision: `immerscore check` reports as errors: an unknown field in the front matter, in a choice or talk YAML block or in `cast.yaml`; a duration without its unit (`30` instead of `30s`), also in `reprompt_after` and `idle.after`; a named position without its distance (`left` instead of `left-mid`); a one-shot SFX with `dur` above 10 s; a `file=` or `reference` missing from `assets/`; a talk outcome without a `debrief` entry; a reprompt without `reprompt_after`. A reprompt without `who` is spoken by NARRATOR. `az` must be from -180 to 180, `el` from -90 to 90, `dist` at least 0.5 (`3` or `3m`).

Reason: a typo in a field name or a value would otherwise be ignored and change the story or the mix without a message. Each of these takes seconds to fix once reported with its line.

## 2026-12-15: STOP and MOVE look back in their own scene

Decision: `STOP` and `MOVE` must name a cue `id` defined earlier in the same scene, or a cast name for `MOVE`. `STOP AMBIENCE` and `STOP MUSIC` need an AMBIENCE or MUSIC cue earlier in the scene. `MOVE` only moves SFX and SING cues (ambiences and music are stereo beds without a position) and needs `to=`, `pos=` or `az=`.

Reason: continuous sources live inside one scene (PRD D15), so a cue of another scene is never playing. A cue id used later in the scene cannot be stopped before it starts.

## 2026-12-15: How reachability and graph rules are checked

Decision: reachable states are explored depth-first over (node, true flags), at most 10,000 states; a talk node tries every intent and `off_topic` at each turn. The state exploration decides "no path from start reaches END", the visible option counts and the "unreachable node" warning, so conditions count. An invalid expression counts as false during exploration (it is reported once on its own line). "A cycle that contains no choice and no talk node" is checked on the graph of all scene transitions, whatever their condition. Predecessors of choice and talk nodes are counted on the same graph. Each choice or talk node reports its option count problem once, with the first set of flags where it happens.

Reason: this is the literal reading of PRD 11.11. A loop of scenes with no listener input is almost always a mistake, even when a flag would break it.

## 2026-12-15: Duration estimates and path stats

Decision: a spoken line lasts its word count divided by 2.5 seconds, plus `line_gap`. Cues follow the cursor model of PRD 11.7. A cue without `dur` is estimated at 3 s for SFX, 8 s for SING, 10 s for MUSIC with `wait` and 2 s for MOVE. The 1.5 s tail is not counted. A choice adds nothing; a talk adds the replies played, from the shortest to the longest sequence of turns. "Distinct paths" are distinct sequences of nodes from start to END in the reachable states, counted up to 10,000.

Reason: the PRD gives the speech rate but no length for a cue without `dur`. These defaults make the 90-second warning and the path estimates close to what a render will produce.

## 2026-12-15: Output of immerscore check

Decision: findings print as `story.score.md:42: error: ...` or `cast.yaml:8: warning: ...` with the bare file name, sorted by file then line. The stats follow as `story.score.md: info: ...` lines, then a last line `check: N errors, M warnings`. `--json` prints `ok`, `counts`, `findings`, `stats`, the parsed `story` and its `graph` (nodes and labeled edges). Spoken lines longer than 300 characters are reported in scenes, talk replies, fillers and reprompts. A cast `engine` must be listed under `tts` in `engines.yaml` or be one of `voxtral`, `chatterbox`, `file` and `fake`.

Reason: one line per finding with a line number, as PRD 11.11 shows. `chatterbox` is the cloning engine of the earlier decision but is not in the `tts` list of `engines.yaml`.

## 2026-12-15: Fake engine and doctor details

Decision: the fake engine makes `tts`, `sfx`, `music` and `sing` audio at 48 kHz, float32, peak at -6 dBFS, license `CC0-1.0`, seeded only by the `seed` argument. Default durations: speech 14 characters per second (at least 0.3 s), SFX 2 s, ambience 30 s (requested as kind `sfx` with `params={"cue": "AMBIENCE"}`), music 30 s, singing 8 s. Engines listed in `engines.yaml` but not built yet report "not implemented yet (M2)" or "spike S2 pending" and are skipped. `immerscore doctor` exits 1 only when Python 3.12, the base dependencies or `engines.yaml` are missing; a missing `ffmpeg`, extra or model file is reported and exits 0.

Reason: CI and development must run the whole pipeline without a model, and `doctor` must stay useful on a machine that is not the owner's Mac.

## 2026-12-15: Expression nesting limit in the engine

Decision: `engine/immerscore/score/expr.py` rejects nesting of `(` and `!` deeper than 100 levels with a `syntax` error, like `web/lib/runtime/expr.ts`. Chains of `&&` and `||` stay flat.

Reason: both implementations must give the same answer, and a very deep expression must give an error message, not a Python recursion error.

## 2026-12-15: Author notes inside YAML blocks, and notes or blocks left open

Decision: `//` lines and HTML comments are ignored everywhere in a partition, also inside the YAML block of a choice or talk node, where they count as empty lines so YAML line numbers stay right. An HTML comment or a fenced block that is never closed is an error on the line where it opens. A heading without a space after its `#` signs (`##scene intro`) is an error: with two signs its body is skipped like any invalid node heading, with three or more it is skipped like a note. A byte order mark at the start of a file is ignored.

Reason: PRD 11.3 says notes are ignored without naming places, and an unclosed comment or block used to swallow the rest of the story without a message.

## 2026-12-15: Reserved characters in cue and line parameters

Decision: outside double quotes, `|`, `[` and `]` in the parameters of a cue or a spoken line are an error; inside double quotes they are allowed. A line that looks like dialogue but has parentheses inside its direction (`BASTIEN (dur (très)): Non.`) is an error instead of narration.

Reason: these characters end a cue or a direction, so an unquoted one means the line was not read as the author meant. Read as narration, the character's line would have been spoken by the narrator.

## 2026-12-15: Limits that keep immerscore check under one second

Decision: the count of distinct paths stops after 10,000 paths or 200,000 steps of the path search; the stats then print "at least N distinct paths" and the durations over the paths counted. When the YAML block of a choice or talk node cannot be read, the findings that would only follow from it (no path to END, unreachable nodes, flags set or read nowhere else) are not reported.

Reason: a story with many loops between choices made `check` run for close to a minute. One clear error on the broken block helps the author more than a list of its consequences.

## 2026-12-15: Doctor never stops on a broken setup

Decision: an `engines.yaml` that is not valid YAML is a WARN line in `doctor`, and `check` then uses the default engine list. Any other `doctor` check that fails unexpectedly also becomes a WARN line with the reason.

Reason: `doctor` exists to diagnose a broken machine, so it must not crash on one.

## 2026-12-15: Mermaid labels

Decision: `immerscore graph` writes `#`, `&`, `"`, `|`, `<`, `>` and backticks in labels as Mermaid entity codes, and line breaks as spaces. The output was checked with the Mermaid 11 parser.

Reason: a backtick or a line break in an option label broke the diagram on GitHub.
