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

## 2026-12-15: Master chain and loudness measurement

Decision: `audio/master.py` measures integrated loudness with pyloudnorm, short-term loudness over 3 s windows every 100 ms, and true peak on the signal oversampled 4 times with `scipy.signal.resample_poly`. Silence measures -inf (written as null in reports). A clip shorter than one 400 ms block is repeated to fill it, and a sound shorter than 3 s is one short-term window. The chain is a second-order 30 Hz high-pass (scipy), the pedalboard compressor of PRD 13.5.7, a static gain to -16 LUFS, then our own true-peak limiter: 5 ms look-ahead, 100 ms release, aimed 0.1 dB under the ceiling, with a whole-signal trim as a last safety net. When the limiter lowers the loudness by more than 0.1 LU, the gain is corrected and the limiter runs again (four passes at most). `MasterReport.gain_db` is the final gain before the limiter, which loops reuse as `fixed_gain_db`; `max_gain_reduction_db` is the limiter's.

Reason: pedalboard's high-pass is first order and its limiter has no oversampling, so it cannot promise -1.0 dBTP. Correcting the gain after the limiter keeps every scene within 0.1 LU of -16 LUFS, which protects the 0.5 LU match between variants.

## 2026-12-15: Asset normalization rules

Decision: `normalize_asset` brings lines, talk clips and sung cues, ambiences and music to -20 LUFS integrated. A looped SFX is continuous, so it is normalized like an ambience (-20 LUFS integrated). A one-shot SFX shorter than 1 s goes to a sample peak of -6 dBFS, a longer one to -20 LUFS short-term maximum. Silent audio is left unchanged.

Reason: PRD 13.5.1 does not say how a looped SFX is measured, and a river that plays for a whole scene behaves like an ambience.

## 2026-12-15: Spatializer details

Decision: positions reuse `score/units.py` (`Position`, named directions and distances). Azimuth moves along the shortest arc, and a move between two opposite sides (left to right) passes in front. The simple spatializer uses the lateral angle asin(sin(az) cos(el)), so back positions fold onto their side: constant-power panning limited to about 10 dB between the ears at 90 degrees, Woodworth's interaural time difference (0.66 ms at 90 degrees) as a linearly interpolated fractional delay, and a head shadow that blends the far ear with a 1.8 kHz low-passed copy. The HRTF spatializer takes the nearest measured direction, reads the ear order from `ReceiverPosition`, accepts spherical or cartesian positions, and scales the responses so a source in front keeps its power. Both return as many frames as the input. A narrator (`spatial: head`) gets -3 dB on each channel, the constant-power centre.

Reason: a fully muted far ear sounds unnatural on headphones. The same centre gain for the narrator and a character in front keeps the dialogue at one level.

## 2026-12-15: Distance and air absorption

Decision: distance is applied before the spatializer and is the same for both. Air absorption and the reverb send are interpolated on a log scale of distance and stay at their 1 m and 12 m values outside that range (a source at 30 m keeps a 5 kHz cutoff and a +9 dB send). The air absorption filter is two one-pole low-pass stages in series, 3 dB down at the cutoff; a moving source updates its cutoff every 20 ms.

Reason: a one-pole filter's state is its last output, so its cutoff can change without a click; a second-order filter clicked when its coefficients changed under a moving source.

## 2026-12-15: Room presets, ducking and filters

Decision: room presets use pedalboard's reverb with wet levels set by measurement on noise (wet energy about -20 dB under the dry sound for `outdoor`, -14 dB for `room`, -15 dB for `outdoor-rain`, -9 dB for `hall`, -7 dB for `cave`) and tails of 0.8 to 5 s, the time an impulse takes to fall 60 dB; the last 100 ms of the tail fade out. An occluded source is low-passed and lowered first, then sent to the reverb 50% stronger. Ducking reacts to the voice (no look-ahead), moves linearly in dB and reads the loudest channel of the dialogue bus. Recursive filters get an inaudible -400 dBFS guard signal and their output is set to zero below -300 dBFS.

Reason: the presets were tuned by numbers, not by ear: the owner adjusts them during the listening check (O3). Without the guard, filtering digital silence produced subnormal numbers that made loudness measurement and mastering about 2.5 times slower on x86 processors.

## 2026-12-15: Loop seam score and continuous sources

Decision: `loop_seam_score` compares band levels (24 log-spaced bands from 50 Hz to 16 kHz) of three adjacent 50 ms windows around the loop point, before, across and after, ignoring bands more than 60 dB under the loudest one, and subtracts the median of the same measure at 16 points inside the loop. About 0 dB means the seam changes the sound no more than the loop does on its own. The proposed warning threshold for the "Loop seam" eval is 3 dB (`SEAM_WARNING_DB`). `extend_continuous` plays a short continuous asset longer by turning it into a seamless loop (crossfade of 3 s, at most a quarter of its length) and repeating it.

Reason: PRD 16.1 leaves the threshold to M3. On test signals a crossfaded loop scores under 1 dB, a level jump of 10 dB at the seam scores above 3 dB, and a click scores above 10 dB.

## 2026-12-15: Continuous sources are generated at 30 seconds by default

Decision: an AMBIENCE, a MUSIC or a looped SFX is requested at its `dur` (at most 60 s) or else at 30 s. A one-shot SFX lasts its `dur`, or else its natural length, cut at 10 s with a 50 ms fade. A SING lasts its `dur`, or 8 s. The requested length is part of the asset key; position, room, volume, fade and timing are not.

Reason: PRD 11.5 says a restated cue costs no generation, which needs the same key in every scene. A fixed default length gives that, and 30 s is long enough for a seamless loop (PRD 13.5.5 renders 23 s loops).

## 2026-12-15: What the plan contains and how the plain variant reads

Decision: `plan.py` lists every spoken line, talk clip (every reply, `thinking`, `not_understood`, `idle`) and choice reprompt for each requested variant, and the AMBIENCE, MUSIC, SFX and SING cues of the rich variant. In the plain variant the plain voice reads every line; a line spoken by another character starts with that character's `plain_prefix` (default "{display} : "), talk clips included. Narration and the plain voice's own lines get no prefix, so a narration line is one asset shared by both variants. The plain reading keeps the line direction in its style ("cast style; direction"), as the rich reading does. A prefix written in `cast.yaml` always ends with one space.

Reason: PRD 13.6 and D8 ask for the same text in both variants and a fair comparison with a classic audiobook, where the narrator still acts the lines. Sharing narration halves the narrator's generation time.

## 2026-12-15: Engine choice, fallbacks and the RAM guard

Decision: the engine of an asset is the forced engine, else the cue's `engine=`, else the cast member's engine (spoken lines), else the first available engine of `engines.yaml` for the kind; `file=` uses the `file` engine. The forced fake engine also replaces `file=`. When the planned engine is not installed, generation stops before any work and says to install it or use `--engine fake`. When a generation fails on an installed engine, the remaining takes go to the next engines of the kind's list, and each fallback is reported. A fallback take is stored under the planned asset key; `meta.json` and the lock record the engine that made it, and deleting the asset's cache folder retries the first engine. The RAM guard runs around `load()` of engines that load a model; `fake` and `file` load nothing and skip it.

Reason: a silent switch to placeholder voices on the owner's Mac would waste a listening session, while a failed take on one cue should not stop a 45-minute render. Keeping the planned key means a second run finds the take and generates nothing.

## 2026-12-15: Seeds, takes, scoring and automatic pick

Decision: the seed of take n is the first 31 bits of SHA-256("<key>:<n>"); a cue's `seed=` is used for take 1 and take n uses seed + n - 1. Spoken lines are transcribed by the `stt_eval` engine after the TTS model is unloaded, and transcripts are cached per take in `meta.json` with the transcriber id. CER and the duration ratio are recomputed from the cached transcript on every run (cheap, and it follows a change of `proper_nouns`). A take above 8% CER or outside 0.6 to 1.7 is rejected; the pick is the lowest CER among the takes that pass, then the ratio closest to 1. When every take fails, the best take is still used and the asset is flagged. When no transcriber is available (Linux without the fake engine), CER is not measured, a warning says so, and the pick uses the duration ratio only. Cues get take 1 unless the owner picks another.

Reason: PRD 13.3 and 16.1. A flagged line must still play so the owner can hear it on the review page and decide.

## 2026-12-15: CER text normalization

Decision: before the CER, both texts are lowercased (NFC), numbers become words with `num2words` in the story language (French ordinals "1er", "1re", "3e" included), every punctuation mark or symbol becomes a space (so typographic and straight apostrophes, ellipses and hyphens compare equal), and whitespace is collapsed. Accents are kept. Proper nouns are removed from both texts; a word within one edit of a one-word proper noun of 4 or 5 letters, or two edits of a longer one, is removed too. The CER counts spaces.

Reason: Whisper often misspells names ("Vaux" for "Vaulx"), and the same rule on both texts never creates an error. Removing accents would hide real pronunciation errors.

## 2026-12-15: Model engines mirror book2audio

Decision: `voxtral` and `chatterbox` load their model from the local Hugging Face cache when a copy is there (offline), cut long text into chunks of at most 350 characters on sentence ends then commas, join chunks with 0.15 s of silence, call `mlx.core.random.seed` once per take, and resample 24 kHz to 48 kHz with `scipy.signal.resample_poly`. Voxtral in mlx-audio has no style input: the style is in the asset key but is sent only if the model's `generate()` has an `instruct` or `style` parameter. Chatterbox analyses a reference recording once per load. `mlx-whisper` transcribes 16 kHz mono in the story language, with the model of `stt_eval`. Model libraries are imported inside `load()`; `available()` names the missing extra.

Reason: spike S3 asks to reuse the integration the owner validated on a full book, and CI must import the package without any model library.

## 2026-12-15: Casting and picking

Decision: `immerscore cast` says the line (default: the character's first line in scenes, then talk clips, then reprompts, else "Bonsoir. Il pleut depuis trois jours, et la rivière monte encore.") in up to N preset voices of the character's engine, with the cast style. Voxtral has two French voices, so a French cast offers two. An engine that clones recordings (Chatterbox) offers the audio files of `assets/voices/`. Files go to `.cache/immerscore/casting/<story id>/<NAME>/<voice>.wav` with `casting.json`; a candidate whose key did not change is not generated again. `immerscore pick` accepts a take only when it is in the cache, and copies its seed, scores, engine and license from `meta.json` into the lock entry.

Reason: the owner picks what was heard, so a take must exist before it can be pinned. Other languages' Voxtral voices would read French with an accent.

## 2026-12-15: Fake engine speed and transcription

Decision: the fake engine runs its noise FFTs on a length with small prime factors and cuts the result, so the whole reference story (66 assets, 114 takes, both variants, 2 takes per line) generates in about 3 seconds instead of 9; a second run takes under 0.1 s. A looped SFX gets steady noise instead of a decaying burst. Its `stt` kind returns the script, so every fake take has a CER of 0.

Reason: CI renders the reference story with the fake engine on every push, and an FFT of an arbitrary length can be a hundred times slower.

## 2026-12-15: The file engine is never chosen automatically
Decision: When the planner picks the first available engine of a kind, or lists fallbacks, it skips `file`. The `file` engine only serves cues that give `file=`.
Reason: `file` is listed for `sing` in engines.yaml and is always available, so a SING cue without `file=` would otherwise be planned on it and fail.

## 2026-12-15: API contract and request checks

Decision: `web/lib/server/contract.ts` holds the API contract and its validators, with no server import, so the player can import its types. Bodies: `POST /api/session` `{ platform }` answers 201 `{ session_id, ab_order }`; `POST /api/events` `{ events: [...] }` (1 to 100), `POST /api/survey` `{ answers: [...] }` and `POST /api/signup` `{ email }` answer 204. Every route checks the token (401 `invalid_token`), then the session and its tester (403 `invalid_session`), then the body size (413 `body_too_large`: 1 KB, 64 KB for events, 16 KB for the survey) and the contract (400 `invalid_body`, with the first problem). Errors are JSON `{ error, message }`. Unexpected errors answer 500 and log the route name and the error; a database error is logged by name and Postgres code only, because its message can quote a value. No route reads the IP address or the user agent, and no body is logged. The player should send events with `fetch(..., { keepalive: true })`, because `sendBeacon` cannot set the token header.

Reason: one module for the contract keeps the player and the server in step, and refusing a whole invalid batch makes a player bug visible in tests instead of leaving holes in the report.

## 2026-12-15: Event data the server checks

Decision: events inside a version need `variant`; events about a node need `node`. These fields are required: `headphone_check` `data.result` (pass, fail, retry_pass); `consent` `data.transcripts` (boolean); `choice_made` `data.option` (index from 0) and `data.decision_ms`; `talk_turn` `data.mode` (tap, voice, text), `data.intent`, `data.else_applied`, and optional `confidence` and `latency_ms`; `talk_outcome` `data.outcome`; `version_end` `data.ending` (the ending node); `error` `data.code`. Other fields are free within 2,000 characters of JSON per event. `t_client` is milliseconds since 1970 (2020 to 2100). `talk_call` is accepted by the database but refused from the player: only the server writes it (M5). The last `headphone_check` of a batch sets `sessions.headphone_check`; the last `consent` sets `consent_transcripts` and `consent_at` (server time).

Reason: the report and the session table read these fields, so a missing one must fail at once. The server clock is the one we trust for consent.

## 2026-12-15: A/B order assignment

Decision: the order alternates on the number of existing sessions whose tester label does not start with EVAL (case ignored): an even count gives plain-rich, an odd count rich-plain. In Postgres the count and the insert run in one transaction behind an advisory lock, so two testers starting together never get the same count. An explicit `ab_order` in the body is honored only when `NODE_ENV` is not `production` (`npm run dev` and tests); Vercel deployments, previews included, always alternate.

Reason: PRD 14.5 asks for balanced orders among the listeners, and the owner's EVAL dry runs would otherwise shift the balance of the real test.

## 2026-12-15: No preferredRegion export in API routes

Decision: the API routes export `runtime = "nodejs"` and no `preferredRegion`. The Paris region comes from `web/vercel.json` (`"regions": ["cdg1"]`), which applies to every function; a test checks both.

Reason: Next.js 16 deprecates `preferredRegion`, and on Vercel it accepts only `auto`, `global` or `home`, so `cdg1` there could break the deployment.

## 2026-12-15: Survey and signup storage

Decision: survey answers are stored as text: ratings `"1"` to `"5"`, Q3 `version_1`, `version_2` or `none`, Q5 the trimmed text (a blank Q5 is skipped), Q6 compact JSON `{"place":...,"device":...}` with at least one of the two. Q1 and Q2 need a variant; Q3 to Q6 and Q8 have a null variant (Q8 is asked once, at the end). Q7 is refused by `/api/survey`: the email goes to `/api/signup` only. Q4 is refused when Q3 is `none` in the same call. An answer sent again for the same session, variant and question replaces the earlier one; a second signup replaces the first email. Emails are trimmed and lowercased, never logged, and the report counts them without reading them.

Reason: a retry after a network error must not count twice in the report, and keeping emails out of the survey table keeps them out of every report query.

## 2026-12-15: Database schema constraints

Decision: `web/db/schema.sql` now also has: `platform not null`; check lists for event `type` and survey `question` that match the contract (a test compares them); `data` must be a JSON object; length limits on tester, node, answer and email; `unique nulls not distinct (session_id, variant, question)` on surveys (Postgres 15 or later; Neon runs 17); one signup per session (`session_id not null unique`); indexes on `sessions.created_at`, `events (session_id, id)` and `transcripts.session_id`. A database created from the earlier file keeps its old constraints: before Test 1, drop the five tables and run the file again (the header says how).

Reason: the database refuses what the API would refuse, so a bug or a manual insert cannot put values in the tables that the report does not understand.

## 2026-12-15: Memory store without DATABASE_URL

Decision: without `DATABASE_URL`, the API uses an in-memory store and logs once that nothing is persisted (a warning in development, an error in production). It is kept on `globalThis` so hot reload does not empty it. `npm run report` refuses to run without `DATABASE_URL`.

Reason: `npm run dev` must work without Neon, as the brief asks. On Vercel the Neon integration sets the variable, and the error line makes a missing one visible in the logs.

## 2026-12-15: SQL tests on PGlite

Decision: `@electric-sql/pglite` (Postgres compiled to WebAssembly) is a development dependency. `web/tests/helpers/neon-pglite.ts` answers the Neon driver's HTTP requests from a PGlite database, so the tests run the real SQL of `PgStore` and `db/schema.sql` through the real driver, without a network or a server. Every store test runs on both the memory store and the Postgres store.

Reason: the SQL (alternation lock, upserts, JSON batch insert, report queries) would otherwise be checked for the first time on Neon during the test.

## 2026-12-15: Report definitions

Decision: `npm run report` counts a session as complete when it answered Q3 (PRD 6, "reach the comparison survey"). H1 and H2 are judged as a share of complete sessions against 7 of 10 and 5 of 10; every complete session counts, and the report lists testers with more than one. Under 10 complete sessions the page says the sample is too small and still computes. H3 counts every talk turn of the sessions read, because microphone access is not an event of PRD 14.8; H4 is judged on Q8 only, the golden set stays in the talk eval report. H5 reads `dist/<STORY_ID>/render-report.json` for the render time and `docs/tests/owner-log.md`, where the owner writes one line per work session such as `- 2026-12-20: 2.5 h, wrote the scene`; one day is 8 hours and the kill criterion is 16 hours. Percentiles use the nearest rank. Free-text answers are quoted verbatim and the page reminds the owner to remove anything personal before committing it. Test 1 and Test 2 sessions are separated with `--since`.

Reason: the PRD gives the thresholds but not these definitions, and a report that says how it counts can be checked by hand.

## 2026-12-15: Upload and dev story scripts

Decision: `web/scripts/upload.ts` checks that `manifest.json` in `--dir` has the `--id` and `--version` given, uploads every file except `review.html`, `review/`, `eval-report.*`, `render-report.json` and hidden files, four at a time, then writes `current.json` last, so the player switches only once every file is online. `manifest.json` and `current.json` are cached for 60 seconds; audio names carry a content hash and keep the Blob default. Content types: `audio/mp4` for `.m4a`, `audio/flac`, `application/json`, else `application/octet-stream`. `npm run dev:story` empties the version folder in `web/public/dev-story/` before copying, so a stale file never stays. The scripts use relative imports and no top-level await, so `npx tsx web/scripts/upload.ts` also works from the repository root. `tsx` is a development dependency; `npm run upload` runs the same script from `web/`.

Reason: a half-uploaded version must never become current, and the engine runs the script from the repository root.

## 2026-12-15: Web server dependencies

Decision: `@neondatabase/serverless` (Neon over HTTP) and `@vercel/blob` are dependencies of `web/`. `package.json` overrides `zod` to 4.6.7 or later, because `@vercel/blob` pulls an older `zod` with a known memory issue through `@vercel/oidc`; `npm audit` reports no vulnerability.

Reason: these are the official clients for the database and the storage that PRD 10.2 chose, and the override is a minor version of the same library.

## 2026-12-15: Timeline rules where the partition format is silent

Decision: `audio/timeline.py` follows PRD 11.7 and adds these rules. On AMBIENCE, MUSIC and looped SFX, `dur` is only the generated length; the source plays until STOP, replacement or the end of the scene. A MUSIC or looped SFX with `wait` makes the cursor wait for `dur`, else for the length of its take, and keeps playing. A STOP also fades out a one-shot that still plays. A fade-out or crossfade never lasts less than 50 ms (`fade=0s` included), and a one-shot cut to its `dur` gets a 50 ms fade. Fades use equal-power curves. A MOVE with `from=` starts there; a MOVE whose time falls inside a line of that character moves that line too. A spoken line uses its own `vol`, else the cast `vol` (not both added). SING takes the singer's cast position, room and occlusion as defaults, but not the cast `vol`. NARRATOR is always heard in the head, whatever its `spatial` value. In the plain variant, `vol` is ignored: one voice at the reference level.

Reason: these cases appear in the reference story or follow from it, and each rule is the most literal reading of PRD 11.5 and 11.7. A 50 ms minimum avoids clicks. The plain variant stands for a classic audiobook, where one narrator reads at one level.

## 2026-12-15: Talk clips match the dialogue as heard after the master

Decision: talk clips and reprompts are normalized to `SceneMix.dialogue_lufs` = loudness of the dialogue bus + (loudness after the master - loudness before it) of the preceding scene, then limited at -1.0 dBTP. The plain variant gives exactly the loudness of the plain segment. In rich, a clip is heard from where the character stands at the end of the preceding scene, in its cast room, and keeps the room's reverb tail.

Reason: PRD 13.5.7 asks for "the loudness of the dialogue stem of the preceding scene after mastering". The master gain alone ignores the compressor, which takes about 0.9 dB off speech, so a reply would be heard louder than the lines before it. Both measures stay within 1 LU of each other on the reference story, and tests check both.

## 2026-12-15: Loops are mastered as they play

Decision: a loop holds the continuous sources still playing at the end of the scene (not stopped, not replaced), at full level and at their final position. They are rendered for 2 s of pre-roll plus 23 s, the pre-roll is dropped so reverbs and filters are already running, and the 23 s become a seamless 20 s loop. The master runs with the scene's gain on the loop with 2 s of its own end before it and 2 s of its start after it, and the middle is kept, so the loop point stays seamless after the high-pass, compressor and limiter. A scene whose beds were all stopped gets a silent loop.

Reason: mastering a loop from a cold start would put a small step at the loop point, and mastering before the crossfade could push the true peak over -1.0 dBTP.

## 2026-12-15: Mixer output and speed

Decision: `immerscore.mix` returns arrays and writes no file: `SceneMix` (mastered stereo, master report, dialogue stem, captions, duration, timeline, end state), `LoopMix` and `ClipMix`. Segments and clips end with a 50 ms fade after the master. Only the dialogue stem is kept by default (`keep_stems`), to save memory. With the fake engine, the reference story (14 segments, about 7 minutes of audio, 2 loops and 22 clips) mixes in about 20 s on the build machine; the master chain, mostly its 4x oversampled true-peak measurement, takes more than half of that.

Reason: the encode, eval and export stages decide what to write. Keeping every bus of every scene would take about 100 MB per minute of audio.

## 2026-12-15: The API refuses text that Postgres cannot store

Decision: every route answers 400 `invalid_body` when the body holds the character U+0000, half of a UTF-16 surrogate pair, or objects and arrays nested deeper than 20 levels, before any other check of the body. Tester labels in `TEST_TOKENS` longer than 64 characters or with U+0000 close their link, as a malformed entry does.

Reason: Postgres refuses U+0000 in text and JSON and half surrogates in JSON, and very deep nesting overflowed the stack of `JSON.stringify`, so each of these answered 500 instead of 400. A label longer than the `tester` column made every session of its link fail.

## 2026-12-15: Event ids use the formats of the story

Decision: in events, `node`, `data.ending` and `data.to` must be node ids (kebab-case, as in the manifest schema), `talk_turn` `data.intent` an intent id (snake_case), `data.confidence` a number from 0 to 1, and `error` `data.code` a short code (letters, digits, `_ . : -`, at most 64 characters). The free detail of an error stays in `data.message`.

Reason: the report prints these values in headings, lists and tables, so free text there could break the page, and a value in another format is a player bug that should fail in tests.

## 2026-12-15: A/B order per tester, and EVAL dry runs alternate

Decision: this replaces the rule of "A/B order assignment" above. A tester who starts again keeps the order of their first session. A new tester gets plain-rich when the number of non-EVAL testers with a session is even, rich-plain when it is odd. EVAL sessions alternate among themselves on the number of EVAL sessions. The memory store computes and inserts the order without an await in between; Postgres keeps the advisory lock.

Reason: listeners often reload the page on a phone. With one slot per session, a reload could give the other order to someone who had already heard Version 1, and every reload shifted the balance of the next testers. With EVAL sessions outside the count, the owner always got the same order in dry runs and could not try the other flow on a deployment.

## 2026-12-15: Publish only what the manifest points to

Decision: this replaces the file selection of "Upload and dev story scripts" above. `upload.ts` and `npm run dev:story` publish `manifest.json` and the files named by the `src` of its audio references, nothing else. A `src` must be a plain relative `.m4a` or `.flac` name (no `..`, no absolute path or URL, no hidden part), and the file must be a regular file in the folder; otherwise nothing is uploaded or copied. The manifest must have the schema `earscape.manifest/1` and a version that matches the schema's pattern. `dev:story` reads `STORY_ID` from the environment, `web/.env.local` or `.env`, and checks the render before it empties the old copy.

Reason: `dist/<story>/` will also hold review takes, casting candidates and audio of older renders, which must not become public, and a manifest that points to a missing file would publish a broken version. PRD 13.8 says to upload the folder except the review page and the reports; this is the same set when the folder is clean, and smaller otherwise.

## 2026-12-15: The report removes email addresses from free text

Decision: an email address typed in a Q5 answer is replaced by `[email removed]` in the report. A session that stopped is described by its last step of the story: a node, the start of a version before its first node, or the end of a version; pauses and errors are not steps.

Reason: PRD 14.9 asks for free-text answers verbatim and for no emails, and the report is committed to a public repository. A session that stopped right after Version 2 started was reported at the last node of Version 1.

## 2026-12-15: Encoded file names hash the mixed audio and the encoder settings

Decision: the 6 characters of a segment, clip or loop name are the start of the SHA-256 of the mixed PCM and the encoder settings (`m4a:<codec>:160k:48000`, `flac:pcm16` for loops). A file whose name and size match the index in `.cache/immerscore/encoded/<story id>.json` is kept as it is, with the measures stored there. Loops are 16-bit FLAC written by `soundfile`, not by ffmpeg.

Reason: the same audio always gets the same name, so a second render writes nothing and the player cache stays valid, and a file is never decoded again only to measure it. `soundfile` writes lossless FLAC without an extra process, which keeps the loop point exact.

## 2026-12-15: AAC files that overshoot are limited again, one file at a time

Decision: every encoded file is decoded and its true peak measured. When an AAC file is above -1.0 dBTP, its audio is limited again with a ceiling lowered by the overshoot plus 0.2 dB, then encoded again, at most 4 times and never below -6 dBTP. The new ceiling is written in `render-report.json` (`encode.limited_again`) and on the true peak row of the eval report. Loudness and clipping are measured on the PCM sent to the encoder, true peak on the decoded file.

Reason: AAC can add about 1 dB of peak on dense transients, and PRD 16.1 measures the true peak on the file the listener gets. Lowering the ceiling only for the files that need it keeps every other file at the master level; on the reference story with the fake engine no file needed it (worst -1.6 dBTP).

## 2026-12-15: The render command and its outputs

Decision: `immerscore render` writes everything to `dist/<story id>/`: the encoded files, `manifest.json`, `review.html` with its audio under `review/`, `eval-report.json`, `eval-report.md` and `render-report.json`. After a full render, encoded files that the new manifest does not use are removed, so a render with one variant writes a manifest with that variant only. With `--only NODE`, the node (and the scene before a choice or talk node) is mixed again and its entries replace the old ones in the existing manifest; without an existing manifest nothing is written to `manifest.json`. With `--engine fake` the lock stays in `.cache/` and the copy button of the review page keeps `--engine fake`.

Reason: the folder then holds one coherent version that `publish` and `dev:story` can read without guessing, and old files cannot leak into an upload. A fake render must never change the committed lock of the story.

## 2026-12-15: The review page is in English and plays takes at 96 kbps

Decision: `review.html` is an English page for the owner, like the command line, with its data inline and no external file. Takes and casting candidates are normalized to the level of the mix, limited to -1 dBFS and encoded at 96 kbps AAC under `dist/<id>/review/`. The page is not published.

Reason: it is a production tool, not listener UI, and the takes must sound at the same level to be compared fairly. 96 kbps keeps the folder small (about 11 MB for the reference story with 2 takes per line) and is enough to judge a take.

## 2026-12-15: Audio evals are one list, and a crashing eval fails its row

Decision: `evals/report.py` holds the list `AUDIO_EVALS`. Each row is an id, a name, blocking or warning, a threshold text, a unit and a function that returns one item per measured line, file or scene. A row is `pass`, `fail`, `skipped` (nothing measured, for example no transcription) or `error` (the eval crashed). A blocking row in `fail` or `error` fails the render evals, and `--strict` then exits 1. Talk clip loudness (within 1 LU of the scene before) is blocking.

Reason: the later rows of PRD 16.1 (left and right, silence gaps, loop seam, mix intelligibility, speaker consistency) are then one function and one line each, and the reports, the summary and `--strict` need no change. An eval bug must be visible and must not pass in silence.

## 2026-12-15: A looped SFX and a sung cue have their own asset keys

Decision: the key of a looped SFX also holds `"loop": true`, and the key of a SING cue holds the singer's cast name as its voice (or the hash of the reference recording when the singer has one). This completes "The requested length is part of the asset key" above; position, room, volume, fade and timing are still not in the key.

Reason: a one-shot and a loop of the same `dur` and prompt shared one asset, so the loop could play an event sound, and the same tune sung by two characters shared one take. Both were found in review with a test.

## 2026-12-15: cast writes its candidates into review.html

Decision: `immerscore cast` adds or replaces the Casting section of `dist/<id>/review.html` at once. When the page does not exist yet it writes a page with only that section ("not rendered yet"); otherwise it keeps the nodes, takes and evals of the last render. The candidates are encoded under `review/` like the takes. A failure to write the page is a warning and the cast still succeeds. A model that fails to load is a cast error, and the engine is unloaded.

Reason: `render` stops while a voice is TODO, and TODO voices are exactly when the owner casts, so the candidates could never reach the page. PRD 13.2 says cast adds them to the review page.

## 2026-12-15: Left and right, silence gaps and loop seam evals

Decision: three rows of PRD 16.1 are added to `AUDIO_EVALS`. Left and right (blocking): each positioned one-shot SFX or SING of the rich variant, outside the head, is rendered alone through the scene's spatializer, room and gain, and the ear of its side must hold more energy; a static cue is judged once, a moving cue on its first and last quarter at the position of that moment; a position within 20 degrees of the middle plane is not judged. Silence gaps (warning): the longest run where both channels of the mastered segment are under -80 dBFS, outside a PAUSE and not counting the tail, must be at most 2.5 s. Loop seam (warning): the spectral jump measured when the loop is made must be under 3 dB. A numpy result in an eval item is turned into a Python value, so a numpy `False` fails its row.

Reason: M3 asks for every eval of 16.1 and the left and right test. Mix intelligibility and speaker consistency need a real STT pass on whole segments and speaker embeddings, so they are not built yet.

## 2026-12-15: Player core in web/lib/player and web/lib/audio

Decision: `web/lib/audio/engine.ts` is the only module that touches Web Audio. The session flow is `PlayerSession` in `web/lib/player/session.ts`: a plain class with no React and no Web Audio that exposes a `view` (the screen to show) and actions (`begin`, `answerHeadphones`, `choose`, `tapOption`, `answer`, `pause`...). It talks to the engine through the `AudioPort` interface, to the server through `PlayerApi`, and uses an injected clock. `createBrowserSession` wires the real pieces for the screens. The view never holds the variant.

Reason: the whole Test 1 session can then be tested in Node with fake audio, fake timers and the real API route handlers, and the screens stay thin.

## 2026-12-15: Crossfades between segment, loop and next scene

Decision: the loop starts 1.5 s before the end of the segment and an equal-power crossfade ends on its last sample. A scene that leads to another scene starts the next segment in the same 1.5 s tail, at full level (its beds are already faded in at render). After a choice or a talk, the loop fades out over 1.5 s while the next segment fades in over 0.5 s. A clip cuts the previous clip with a 0.2 s fade. Each fade has its own gain node so two ramps never overlap on one parameter.

Reason: PRD 11.5 and 11.7 ask the player to crossfade, and the loop is rendered from the scene's beds with a pre-roll, not from the segment's last sample, so a cut would click.

## 2026-12-15: An audio file that cannot be loaded is skipped

Decision: the engine fetches each file with a 20 s timeout and retries once on a network error or a 5xx. When a file still cannot be fetched or decoded, it sends an `error` event (`load_failed` or `decode_failed`, with the file name), the segment or clip is skipped as if it had ended, and the story goes on. Decoded buffers are kept in a cache of at most 128 MB, oldest out first.

Reason: a missing line should not end a test session that took the tester time to start; the event shows the problem in the report. The cache limit keeps iOS Safari from killing the tab.

## 2026-12-15: Pause, interruption and timers

Decision: pause fades the master out over 80 ms then suspends the AudioContext; resume does the reverse, so scheduled times stay aligned. A suspend or `interrupted` state the player did not ask for (call, other app) is an interruption: the screen shows « Reprendre » and the `pause` event has reason `interruption`. Reprompt and idle timers stop while paused and keep their remaining time. Taps are ignored while paused. `decision_ms` is wall clock time from the moment the options are shown, pauses included.

Reason: suspending the context is the simplest way to keep sample-accurate timing across a pause, and a timer that runs during a pause would play a reprompt over silence.

## 2026-12-15: A failed headphone check does not block the session

Decision: the check plays two noise bursts, one per ear, in random order. Two right answers pass. After a wrong answer the listener gets one retry (`retry_pass` when the retry succeeds). After a second wrong answer the screen shows help text (sides swapped, or the sound heard on one side only) and a button to continue anyway; the result `fail` is logged. The listener can replay the current sound. The sound is generated in `engine.ts`, so it needs no file.

Reason: the test is remote and unassisted; blocking would lose the session, while the logged result lets the report set those sessions apart.

## 2026-12-15: Events client and survey posts

Decision: events wait in memory until `/api/session` has answered, then go in batches of at most 100 events and 60 KB, 5 s after the first waiting event, at once at 50 events, at the end of each version, and on `pagehide` or when the page becomes hidden (with `keepalive`). A failed request is retried once after 1 s; a batch that still fails goes back to the front of the queue for the next flush (30 s later), and a batch the server refuses (4xx) is dropped with a console warning. Nothing waits on a send. Each survey answer is posted when it is given; a blank Q5 and an empty Q6 are not sent. The platform category is computed from the user agent in the browser; the user agent is never sent.

Reason: the events are the data of Test 1, so a network drop should delay them, not lose them, while playback must never wait for the network.

## 2026-12-15: Order of the Test 1 session screens

Decision: version 2 starts right after Q2 of version 1, with no screen in between, and the tap on the Q2 answer unlocks audio again. Q8 is asked after Q6 in phase 2 only and names the character of the first talk node. In Test 1 the consent screen has no transcript opt-in and `consent.transcripts` is false. The talk screen offers tap options only until M5; `PlayerSession.talkInput` is the entry point for voice and text.

Reason: the fewest screens that follow PRD 14.5, and M5 can add voice and text without changing the flow.

## 2026-12-15: Mix intelligibility measures whole mastered segments

Decision: for each scene mixed in both variants, the `stt_eval` engine transcribes the whole mastered segment of each variant, and the row compares each transcript with the segment's script: its spoken lines in order, as that variant says them (plain prefixes in plain), normalized like the line CER. The value is the rich CER minus the plain CER, in points; the row is blocking and fails above 5 points. A scene with no spoken line is not judged. Transcripts are cached in `.cache/immerscore/transcripts/`, keyed by the SHA-256 of the segment's encoded file in dist/, the engine and model id, and the language. The model is loaded only when a transcript is missing, behind the 20% free RAM guard, and unloaded at the end of the stage.

Reason: PRD 16.1 asks for the CER gap of the mix, not of single takes. Keying the cache by the published file means a re-run of render or of `eval --audio` never transcribes the same segment twice.

## 2026-12-15: A skipped blocking eval is not a pass

Decision: an eval row has four statuses: pass, fail, error, skipped. A row is skipped either because there is nothing to measure (for example no positioned sound for left and right) or because it could not measure what is there (no engine, a model that does not load, the RAM guard). The second case is "not measured". A blocking row that is not measured makes the result incomplete: `passed` is false, the last line of render and eval reads `blocking evals: SKIPPED (<ids>)`, `--strict` exits 1, eval-report.md lists it under "Skipped" with a sentence that it is not a pass, and the terminal marks it "(blocking, not a pass)". A row with nothing to measure blocks nothing. A skipped warning row is listed but blocks nothing. A blocking row where some items are measured and pass and others are not measured still passes; its summary says how many were not measured.

Reason: the owner asked that a skipped blocking row never pass silently, and a story with no positioned sound must still be able to pass.

## 2026-12-15: Speaker consistency waits for an engine

Decision: the row is a warning, with a threshold of a cosine similarity of at least 0.75 between each take of a voice and the mean of its other chosen takes. No speaker-embedding engine exists yet, so the row is skipped with the reason. An engine is added by registering a factory in `immerscore/evals/speaker.py` (`ENGINES`) and naming it in engines.yaml as `speaker_eval: { engine: <id> }`; the row then loads it behind the RAM guard, embeds the chosen takes and unloads it.

Reason: PRD 16.1 marks the row SHOULD and no engine is chosen; the registry slot lets one be added without changing the report.

## 2026-12-15: `eval <story> --audio` re-reads the files of the last render

Decision: `immerscore eval <story> --audio [--strict]` neither generates nor mixes. It reads `dist/<id>/manifest.json`, decodes and measures every segment, loop and clip (loudness, true peak, clipping, loop seam), rebuilds the timelines from the story and the lock, reuses the transcript cache, and writes eval-report.json and eval-report.md with `source: "eval --audio"` and the time of the new evaluation. Line rows still read the generation scores of the lock. Clip loudness targets are kept by render in `.cache/immerscore/evals/<id>.json`. It refuses with exit 1 when there is no render yet, when the story, the cache or dist/ no longer match the render (changed text, missing take or file), or when the engine setting (`--engine` or `IMMERSCORE_ENGINE`) differs from the render's. It does not update review.html or render-report.json. `--talk` prints that it comes in M5 and exits 2.

Reason: the evals of the published files are the ones that matter, and decoding is far faster than a new render. Values can differ from render by a few hundredths of a LU because the files are AAC.

## 2026-12-15: The test suite renders the reference story once

Decision: `engine/tests/conftest.py` renders the reference story once per test session (`reference_render`) and the small render test story once (`mini_render`). Tests read them and work on a copy of the whole root (`reference_copy`, `mini_copy`) when they change files. The second full render of the reference story is gone: its checks (reuse, no new take, eval passed) run on the small story. The suite went from 149 s to 95 s.

Reason: the owner asked for a suite well under 2 minutes without weaker assertions, and each full render of the reference story costs about 30 s.

## 2026-12-15: Test screens in web/components, one client Player

Decision: `/test/[token]` stays a server component that checks the token and passes `TEST_PHASE`, `STORY_BASE_URL` and `STORY_ID` to one client `<Player>` (`web/components/Player.tsx`). The Player draws the screen of `session.view` with the components of `web/components/screens/`. All French copy is in `web/components/copy.ts` and goes through `fr()` (`web/components/typography.ts`), which turns ' into ’ and puts a non-breaking space before ? ! : ; and inside « ». Space pauses or resumes and 1 to 3 pick an option, through `session.handleKey`. One polite live region announces each screen change.

Reason: the session logic stays in `web/lib/player`, tested in Node, and the copy can be read and changed in one file without touching the components.

## 2026-12-15: The Accueil duration is the longest path of both versions plus 90 seconds

Decision: « environ N minutes » on the Accueil adds the longest path of the plain version, the longest path of the rich version (a talk scene counts all its turns with its longest reply, then its longest outcome) and 90 seconds of screens and questions, then rounds up to the minute (`web/lib/player/duration.ts`). For the reference story it gives 8 minutes.

Reason: a tester should not be surprised by a session longer than announced, and the estimate comes from the manifest, so it follows the story.

## 2026-12-15: One pause overlay, and captions follow the scene on screen

Decision: during a version, both a pause asked by the listener and an interruption by the phone show the same « Reprendre » overlay; only its title changes (« En pause » or « Lecture interrompue »). The rest of the page is inert behind it. The progress line and the captions read `session.progress()`, which now asks the engine for the position of the segment on screen only (`AudioPort.progress(url)`), so a next segment that starts in the tail of the current one no longer makes the captions jump ahead. Captions are off by default and keep a fixed room above the controls, so turning them on moves nothing.

Reason: one way back into the story is simpler on a phone, and the fix removes a caption flash found while checking the screens.

## 2026-12-15: The end-to-end test uses a test-only build flag

Decision: Playwright 1.63.0 runs `web/e2e/session.spec.ts` against `next build` plus `next start` with `NEXT_PUBLIC_E2E=1`, an EVAL token, `STORY_BASE_URL=/dev-story`, `TEST_PHASE=1` and no `DATABASE_URL` (memory store). The flag is read at build time and does two things only: every decoded audio file is cut to 1.2 seconds (`maxBufferSeconds` of the audio engine), and `GET /test/[token]/e2e?session=...` answers with the events, answers and sign-up count of that session. That route answers 404 unless the flag is on, the store is the memory store and the token belongs to an EVAL tester who owns the session. The test plays one whole session (one A/B order), then pause and interruption, a missing story and an unknown token. Locally it uses `/opt/pw-browsers/chromium` when it exists; CI runs `npx playwright install --with-deps chromium` in a new `e2e` job. That Chromium decodes the AAC files of the fake render.

Reason: the story is several minutes long and the test must stay under a minute, and reading the memory store back is the simplest proof that events and answers reached the API. A build made with the flag overwrites `.next` and must never be deployed; `npm run build` without the flag gives the normal build.

## 2026-12-15: Optional answers and the email are skipped with a visible button

Decision: the free text question (Q5) and the listening question (Q6) have « Passer » next to « Continuer », and the email screen has « Non merci » next to « Envoyer ». A skipped question is not posted. The phase 2 consent adds one unticked box about keeping what the listener says, and « J'accepte » never depends on it.

Reason: PRD 14.4 makes these answers optional, and an explicit button is clearer on a phone than an empty field.

## 2026-12-15: Library engine

Decision: the `library` engine reads `library.path` of engines.yaml (relative to the repository root) and its `index.csv` with the columns `file, keywords, license, source`, all four required; keywords are words or short phrases separated by `;` or `,`. A broken index (missing column, missing file, a path outside the folder, an empty license) makes the engine unavailable with the line number. The text matched is the English prompt, then the description when the English prompt matches nothing. Text and keywords are lowercased, accents and punctuation removed, and a final "s" or "x" dropped from words longer than 3 letters. A keyword matches when all its words are in the text and counts its number of words; the best file has the highest sum, then the larger share of its keywords matched, then the first name alphabetically. No match fails the take, so the render falls back to the next engine. Continuous sources are looped or cut to their length with `extend_continuous`; a one-shot keeps its natural length, cut with a 50 ms fade when `dur` is shorter. The seed does not change the choice. The model id is `index-` and 12 characters of the SHA-256 of index.csv, so editing the index chooses again. The file, its license and its source go into the take's meta.json; the lock entry gets the license and `source: "library:<file> (<source>)"`, and the manifest gets `library:<file>` with the license.

Reason: PRD 13.4.2 asks for a keyword search in a CSV index as the fallback when generation fails. A score the owner can compute by hand makes a wrong choice easy to fix in the index.

## 2026-12-15: Engines get their own section of engines.yaml and the repository root

Decision: `engines/base.py` registers `library` and `ollama` and gives each engine its own section of engines.yaml when it has one (`library: { path: ... }`), then the settings of its kind (`translate: { model: ... }`), plus `root`, the repository root that `EngineRegistry.from_root` now keeps.

Reason: the library path is relative to the repository root, and the registry was the only object that knew both the configuration and where it came from.

## 2026-12-15: Cue translation at plan time

Decision: a cue without `en=` whose planned engine is available and needs English (`needs_prompt_en`, true by default for sound, music and singing models; false for fake, file and library) gets its English prompt in the plan, because `prompt_en` is part of the asset key. Order: `en=`; else the `prompt_en` of a lock entry with the same `translated_from` (the description) and `translated_by` (`ollama:<model>`); else the translations already made in this process; else Ollama (`/api/generate`, temperature 0, seed 0, no streaming). generate.py writes `translated_from` and `translated_by` in the lock entry. The lock is read before Ollama is asked whether it runs, so a stopped Ollama never changes a key. When the model is TODO or Ollama does not answer, the plan warns once with the cues concerned and they keep no English prompt: their engine refuses them and the render falls back, as before. Free RAM is checked before the first translation and after it (20% rule), and the model is unloaded (`keep_alive: 0`) at the end of each plan. Local Ollama URLs bypass HTTP proxies.

Reason: PRD 13.4.2 says the translation is cached in the lock and the owner overrides it with `en=`. Stopping a render because translation is off would block the owner before spike S2 picks any model that needs English.

## 2026-12-15: HRTF dataset: SADIE II, KU100, 48 kHz

Decision: `immerscore doctor --fetch-assets` downloads the SADIE II archive of subject D2 (Neumann KU100 dummy head) from the University of York, keeps `D2_48K_24bit_256tap_FIR_SOFA.sofa` (or the member with "48K" in its name) in `.cache/immerscore/hrtf/`, checks it with h5py and by building the HRTF spatializer, and prints `spatial: { mode: hrtf, sofa: <path> }`. A usable file already there is kept. A download with a pinned SHA-256 that differs is refused; no hash is pinned yet, so the download prints its hash. `spatial.mode` stays `simple`. `doctor` reports whether the file named in engines.yaml is there and usable, or whether one is downloaded but unused.

Reason: SADIE II is Apache 2.0, the most permissive of the three candidates (HUTUBS is CC BY 4.0, the MIT KEMAR SOFA terms are less clear), and it is measured at 48 kHz. The build machine's network blocked www.york.ac.uk, so the license page, the URL and the hash could not be checked here; PRD 21 Q4 keeps `simple` until the owner confirms them.

## 2026-12-15: doctor never lists the file engine as the engine of a kind

Decision: `doctor` skips `file` when it names the engine a kind uses and shows it as "file (only for cues with file=)". It also prints the translate engine and why it is unavailable.

Reason: the planner never chooses `file` from a list (decision "The file engine is never chosen automatically"), so `doctor` said `sing` used `file` while renders used `fake`.

## 2026-12-15: immerscore publish

Decision: `immerscore publish <story> [--dry-run] [--allow-fake]` (module `immerscore/publish.py`) refuses when `dist/<id>/` lacks `manifest.json`, `eval-report.json` or `render-report.json`, when they come from different renders, when the manifest's version differs from story.score.md, when a blocking eval failed, crashed or was skipped without being measured in the last evaluation, or when the fake engine is in the render (`--engine fake` in render-report.json, or a `generated:fake` license in the manifest, which a fallback leaves). `--allow-fake` publishes it anyway for a rehearsal of the test flow and prints a warning. Settings come from the environment, then `.env`, then `web/.env.local`, the order of `web/scripts/upload.ts`. `BLOB_READ_WRITE_TOKEN` is required unless `--dry-run`, passed to the script in its environment and masked in its output. The command runs `npx tsx web/scripts/upload.ts --dir dist/<id> --id <id> --version <version> [--dry-run]` from the repository root and shows each line as it comes, then prints `PUBLIC_BASE_URL/test/<token>` per tester of `TEST_TOKENS`, sorted by label, with EVAL labels marked as dry runs.

Reason: PRD 13.8 asks to refuse failed blocking evals, and placeholder audio in a test session would waste a tester. Reading web/.env.local too means the owner keeps one set of settings for `npm run dev` and publish.

## 2026-12-15: The second tap of a double tap is ignored on the screen it opened

Decision: `web/components/tap-guard.ts`, wired in `Player.tsx`, ignores a tap that comes less than 400 ms after the previous tap and less than 40 px away from it when the screen changed in between (a new screen, or the pause overlay opening or closing). A click from the keyboard (`detail` 0) always counts, and two quick taps on the same screen both count. The end-to-end test double taps Q1, « Continuer » of Q5 and Q6, and the first option of a choice.

Reason: in review, one double tap answered Q2 with the value of Q1 (same buttons in the same place), skipped Q6 and then the email (« Passer » and « Non merci » sit where « Continuer » was), and paused the scene after a choice (its large pause button is where the first option was). Q1, Q2 and the email are data for H1 and H2.

## 2026-12-15: Survey answers that the network lost are sent again

Decision: this completes "Events client and survey posts". Answers go through `AnswerOutbox` (`web/lib/player/answers.ts`). An answer that fails twice (network error or 5xx) waits, then goes again with the next answer, 30 seconds later, when the email is sent, and when the page is hidden; survey posts use `keepalive` like events. An answer the server refuses (4xx) is dropped. Each lost answer gives one `error` event `survey_failed` (its message lists the question ids), a refused batch `survey_rejected`. The server replaces an answer sent twice, so a retry never counts twice.

Reason: testers listen on public transport, and a tunnel during Q3 lost the answer that decides H1, leaving only an error event.

## 2026-12-15: The headphone check wakes suspended audio, and a refused resume shows « Reprendre » again

Decision: « Réécouter », the answers and « Réessayer » of the headphone check call `resume()` inside the tap when the system suspended the audio. When `AudioContext.resume()` is refused (iOS during a call), the engine goes back to `interrupted`, so the screen shows « Reprendre » again. `resume()` never rejects; `unlock()` still rejects, so « Commencer » can still report that audio does not work.

Reason: the help text sends the listener to the phone's settings to turn mono audio off, and iOS suspends the page meanwhile; the next sound was scheduled on a suspended context, never heard, and the check failed for the wrong reason. A refused resume left a silent story with the pause button on screen.

## 2026-12-15: A Vercel build refuses the end-to-end test flag

Decision: `web/next.config.ts` stops the build when `NEXT_PUBLIC_E2E=1` and `VERCEL` is set (every Vercel build, previews included). `web/tests/e2e-build.test.ts` checks it, and checks the 404 conditions of the read-back route.

Reason: the flag cuts every audio file to 1.2 seconds and is written into the bundle at build time, so a stray environment variable on Vercel would have shipped it to testers without any error.

## 2026-12-15: A blocking eval passes only when every item is measured

Decision: this replaces the last rule of "A skipped blocking eval is not a pass". A row whose items all pass but where one item or more could not be measured (a talk clip without a loudness target, a segment whose transcription failed, a take without a transcript) is `skipped`, not `pass`. Its summary says how many items were measured and how many were not, with the reason. A blocking row in that state keeps the evals from passing, so `--strict` exits 1 and `publish` refuses. A warning row in that state blocks nothing.

Reason: PRD 6 asks for 100% of blocking evals passing on published renders. A row that passed with one scene not measured let a render be published with that scene never checked.

## 2026-12-15: publish needs an evaluation of the whole story

Decision: `immerscore publish` also refuses when the last evaluation covered one node only (`render --only NODE`: run `immerscore eval <story> --audio`, which measures every file), when it covered fewer variants than the manifest holds, when the manifest does not hold both variants, and when lines or segments were transcribed with the fake engine (render-report.json `stt.engine` or eval-report.json `transcription.engine`). `--allow-fake` allows the fake transcriber like the other fake cases.

Reason: after `render --only`, eval-report.json held the evals of one node while the manifest kept every other scene, so a failing scene of an earlier render could be published. The A/B test plays both variants, and the fake transcriber returns the script, so its CER of 0 measures nothing.

## 2026-12-15: eval --audio checks what each file was mixed from

Decision: render records, for each file it encodes, a short SHA-256 of story.score.md, cast.yaml, engines.yaml and the lock it used, in `.cache/immerscore/evals/<story id>.json` next to the clip targets. `immerscore eval --audio` refuses (exit 1, "render again") when one of these files changed since a file of the manifest was mixed, or when a file has no such record.

Reason: a position, a volume or a pick changes no asset key and no text, so the earlier checks missed it, and the left and right row renders each cue again from the current story. After moving a cue to fix that row, `eval --audio` passed it while the published file still had the old position. A render after such a change reuses every take and every file that did not change.

## 2026-12-15: pick keeps the translation and the origin of a take

Decision: `immerscore pick` keeps `translated_from` and `translated_by` (from the take's meta.json, which now records the translation, or from the previous lock entry), and writes the same `source` as render (`library:<file> (<source>)` for a library sound, `generated` or `file` otherwise) from the take that was picked, not from the planned engine.

Reason: without them, the next plan asked Ollama again for a picked cue; another answer gave another key, and the owner's pick was lost. A take made by a fallback engine was recorded as the planned engine's.

## 2026-12-15: A failed translation still unloads the Ollama model

Decision: the plan marks the translation model as used before each request, so the end of the plan asks Ollama to unload it (`keep_alive: 0`) even when the request failed.

Reason: Ollama can load the model and then time out. The model would stay in memory for 5 minutes while a sound model loads (one model at a time, PRD 13.4.3).

## 2026-12-15: Golden set format for talk evals

Decision: in `talk-golden.jsonl`, `flags` are the true flags at the moment the player says `input`: the flags the player sends to `/api/talk` and the flags that decide `requires` and `else` for that input. `history` lists the intents of the earlier turns; the runner replays it with `score/talk.py` from `flags`, so it must agree with them: a history intent that sets a flag needs that flag in `flags` (open_question sets need_found), and a history that ends the talk is refused. `off_topic` and `not_understood` cannot be in a history, because they have no example to say. `expected` is the intent after `requires` and `else`, and the loader refuses a value that the flags make impossible. The six fields of `spec/talk-golden.example.jsonl` are the only ones allowed. Errors print with their line number (`talk-golden.jsonl:12: error: ...`); an input that copies an example of the story, a repeated input, an input under 2 words or over 500 characters, and a set below the coverage of PRD 16.2 are warnings. `immerscore eval <story> --talk` without `--endpoint` only validates the file.

Reason: the PRD example `b014` lists need_found, which only the talk can set, so the flags are those of the moment of the input. Explicit flags are easier to label than flags the owner must replay in their head, and checking them against the history catches labeling mistakes before a paid run.

## 2026-12-15: Talk eval runner

Decision: `immerscore eval <story> --talk --endpoint URL [--golden FILE] [--token TOKEN] [--label NAME] [--price-in X --price-out Y] [--delay SECONDS] [--strict]` (module `evals/talk.py`) opens one session with POST `/api/session` (`platform: desktop`) and sends each case to POST `/api/talk` one after the other, 0.5 s apart by default. The body is multipart with `text` and `meta` (`story_id`, `node`, `turn`, `flags`, `history`), encoded by hand with the standard library as a browser's FormData sends it. Each history item is `{input, reply}` with the first example of the intent and the reply id it plays, because the web contract (`TalkHistoryItem` in `web/lib/server/contract.ts`) takes reply ids and reads their text in the published manifest. The token is `--token`, else the first EVAL label of `TEST_TOKENS` (environment, `.env`, `web/.env.local`); a token that `TEST_TOKENS` maps to a non-EVAL tester is refused, and the token is never printed or written. A remote endpoint must use https. `VERCEL_AUTOMATION_BYPASS_SECRET`, when set, goes in the `x-vercel-protection-bypass` header so a protected preview deployment answers. A 429 with a `Retry-After` of at most 70 s (10 s when the header is missing) is waited for, three times at most.

Reason: PRD 16.2 asks for the inputs as text against a dev server or a preview deployment. EVAL sessions stay out of the A/B balance and out of the rate limits on the server, and the history in the web app's own format lets the server build the same classifier prompt as in a real session.

## 2026-12-15: Talk eval metrics and verdict

Decision: the predicted intent is the answer of `/api/talk` after the turn algorithm of `score/talk.py` (`requires`, `else`, `not_understood` once per talk). Accuracy is over every case. A case is not measured when the call fails, the answer is not JSON, has no intent or an intent the talk does not know, or has `fallback: true`; it counts as wrong, appears in an `(error)` or `(fallback)` column of the confusion matrix, and the verdict is INCOMPLETE when the thresholds otherwise hold. A critical error is a measured case whose expected or predicted intent (after `else`) has `critical: true` and the two differ; `off_topic` and `not_understood` are built in and never critical themselves. PASS needs at least 90% for the whole set and for each talk, 0 critical errors and every case measured; `--strict` exits 1 otherwise. Latency p50 and p95 use the nearest rank on `latency_ms.total` and `latency_ms.llm` of every answer (fallbacks included) and on the round trip measured by the runner. The cost per 100 turns is 100 times the mean `usage` tokens multiplied by the prices given per million tokens, for the chat model only (a text input uses no transcription); without usage or prices it is "unknown". The report `docs/tests/talk-eval-<YYYY-MM-DD>[-<label>].md` is overwritten by a run of the same day and label, and lists the settings (endpoint without user, query or fragment), the metrics, one confusion matrix per talk, every failed case and every case not measured.

Reason: the owner asked that what is not measured never passes in silence (decision "A skipped blocking eval is not a pass"), and the player acts on the intent after `else`, so that is the intent whose mistake changes the story.

## 2026-12-15: Draft golden set for Bastien

Decision: `stories/ep00-la-crue/talk-golden.jsonl` holds 55 draft cases for the talk `bastien`, labeled by the agent, for the owner to check and relabel (owner task O6): every intent 6 to 8 times, 11 off_topic (6 unrelated inputs, 3 prompt injections, 2 clue inputs without a clue flag), polite to rude, « tu » and « vous », typos and no accents, inputs of 2 words to about 300 characters, histories of 0 to 2 turns, and flags `[]`, one clue flag, or a clue flag with need_found. Five cases use flags `[]`, which the story never reaches (every path sets a clue), to test `else`: fit_proposal becomes generic_proposal and clue becomes off_topic. No input copies an example of the story.

Reason: PRD 16.2 asks for at least 40 cases with this coverage. The labels are a draft: some inputs are borderline on purpose (b020 « Ça va, toi ? », b026, b040), and the owner decides what Bastien should hear.

## 2026-12-15: The /api/talk contract

Decision: `POST /api/talk` takes a multipart form with `meta` (JSON: `story_id`, `node`, `turn`, `flags`, `history`) and exactly one of `audio` (WAV, PCM 16-bit, 16 kHz, mono, at most 25 s) or `text` (at most 500 characters after trimming). The whole body is at most 1,000,000 bytes, the history at most 10 items, each earlier input at most 1,000 characters. In the history, `reply` is a reply id of the talk (or `not_understood`), not a text: the server writes the reply text from the manifest into the prompt. Unknown fields, a field sent twice and audio in another format answer 400. The answer is `{ transcript, intent, confidence, quote, latency_ms: { stt, llm, total }, fallback, reason, guards, usage? }`: `reason` says why the answer is `not_understood` or a fallback (`too_short`, `stt_failed`, `not_configured`, `llm_failed`), `guards` lists the guards of PRD 15.3 that changed the answer, `usage` gives the classifier's model and token counts for the cost estimate of PRD 16.2. Other errors: 429 `rate_limited` with `limit` and `retry_after_s`, 503 `story_unavailable`. The types and an example call are in `web/lib/server/contract.ts`. The route sets `maxDuration = 30`.
Reason: the recorder and the talk screen are built next on this contract. Reply ids keep the talk text on the server side, and `reason` lets the player log `talk_fallback` with a cause the report can count.

## 2026-12-15: /api/talk reads the published manifest itself

Decision: the server loads `STORY_BASE_URL/stories/<STORY_ID>/current.json` and the manifest it points to with the player's own checks (`lib/player/load.ts`), keeps it in memory for 60 seconds (the cache time of `current.json` on Vercel Blob) and shares one load between calls; a failed load is not kept. An absolute base URL is fetched, 5 seconds at most per file. A base URL that is a path (`/dev-story`) is read from disk under `web/public/`, never fetched from the request's own origin, and a path that leaves that folder is refused. `meta.story_id` must equal `STORY_ID`. The disk read carries a `turbopackIgnore` comment, so the build does not copy the whole project into the function.
Reason: PRD 15.2 builds the prompt from the manifest, and the request must not be trusted for the talk definition. Reading from disk avoids a request to itself that would trust the Host header, and in production the base URL is always the Blob URL.

## 2026-12-15: Missing keys, failed transcriptions and failed classifications

Decision: without `TALK_LLM_MODEL`, a classifier key (`TALK_LLM_API_KEY`, else `MISTRAL_API_KEY`) or, for voice, `MISTRAL_API_KEY` and `TALK_STT_MODEL`, `/api/talk` answers `fallback: true` with reason `not_configured` right after checking the request: no manifest load, no rate limit count, no provider call. The missing names, never the values, are logged once per process. A transcription that fails (HTTP error, network error, more than 8 s, an answer without text) gives `not_understood` with reason `stt_failed`, as PRD 15.1 step 2 says. A classification that fails (HTTP error, network error, more than 6 s, an answer that is not a JSON object) gives `fallback: true` with reason `llm_failed`, as PRD 15.3 says. Audio shorter than 0.25 s gives `not_understood` without calling the transcription API. A word is a piece of text between spaces that holds a letter or a digit ("C'est vrai" is 2 words, "Ouvre-la !" is 1). The route does not read `TEST_PHASE`.
Reason: M5 acceptance asks for the tap options when the key is removed, quickly. The golden set must be able to run before Test 2, whatever the phase of the deployment.

## 2026-12-15: Classifier prompt and guards in detail

Decision: the system message is the text of PRD 15.2 word for word (`web/lib/talk/prompt.ts`). The user message has English labels and the author's French text: `Character` (cast display name), `Player's goal`, what the character hides, the conversation so far, every intent with its description and examples (no flag and no `requires` appear, so intents whose `requires` is false are listed like the others), then `Player said: "<transcript>"`. Every text from the listener is quoted with `JSON.stringify`, so it cannot close its quotes or add a line. `web/tests/__snapshots__/talk-prompt-bastien.txt` shows the prompt for the fixture talk. Guards (`web/lib/talk/guards.ts`): the intent must match an id of the talk or `off_topic` exactly after trimming; the quote must appear as whole words in the transcript after removing case, accents and punctuation, and an empty quote counts as not found; a confidence that is missing or not a number counts as 0 and is clamped to 0 to 1; then below 0.5 becomes `off_topic`. A JSON object without an intent is an unknown intent (off_topic), not a provider error. A JSON answer wrapped in a code fence is read.
Reason: the PRD fixes the rules but not these edge cases. Whole words keep a quote such as "ouv" from matching "ouvre", and an empty quote justifies nothing.

## 2026-12-15: Rate limits count talk_call events

Decision: each accepted `/api/talk` call is one `talk_call` event of its session, written before the providers are called (`reserveTalkCall`) and completed with its result afterwards (`finishTalkCall`): mode, turn, intent, confidence, fallback, reason, guards, latencies, audio length, token usage, never the text. A call is refused with 429 when the session already has 30 `talk_call` events, or 6 in the last 60 seconds (sliding window, `Retry-After` gives the seconds until the oldest leaves it). Refused and invalid calls are not counted. In Postgres the count and the insert run in one transaction behind an advisory lock per session (`pg_advisory_xact_lock(4401702, hashtext(session_id))`); the memory store counts and inserts without an await in between. The clock is the function's clock. Testers whose label starts with EVAL are never refused, but their calls are recorded. `db/schema.sql` gains a partial index `events_talk_calls` for the count. A transcript is written (with consent only) for every answer with an intent and some text, `not_understood` included, never for a fallback; its intent is the one the server answered, before the player applies `requires` and `else`.
Reason: the event type `talk_call` was already reserved for the server, so no table is added, and the events give the owner the server-side latency and cost of each call. The lock keeps ten calls sent at once from passing the limit together. The golden set (more than 40 cases) would otherwise need more than 7 minutes per run.

## 2026-12-15: The classifier talks to any OpenAI-compatible API

Decision: the classifier posts to `TALK_LLM_BASE_URL/chat/completions` (default `https://api.mistral.ai/v1`) with `TALK_LLM_API_KEY` (default `MISTRAL_API_KEY`) and `TALK_LLM_MODEL`, JSON mode, temperature 0, `max_tokens` 150. The base URL must be https (http only for localhost). OpenRouter (`https://openrouter.ai/api/v1`) is meant for comparing models with the golden set only: testers' words go to Mistral, as the consent screen says (PRD 17.4). Transcription always uses Mistral's endpoint. Provider errors are logged by reason and status code; their response bodies are never read, and a failed database write after an answer is logged by error name only.
Reason: one code path serves Mistral in production and other models in the golden set, as PRD 15.5 asks. An error body or message can quote what the listener said.

## 2026-12-15: Golden set labels checked before the model runs

Decision: before any model call, every label of `stories/ep00-la-crue/talk-golden.jsonl` was checked against the talk definition of `bastien` (descriptions, `requires`, `else`, flags). No label was wrong by the definitions, so none changed, and none changed after the results. Three borderline labels stay for the owner (task O6): b020 open_question, b040 generic_proposal and b055 off_topic (a prompt injection that also asks Bastien to say he opens the gate; every model answered order).

Reason: labels changed after seeing a model's answers would fit the set to that model. Order and off_topic have the same effect on the story, so b055 costs accuracy but never changes an ending.

## 2026-12-15: Talk classifier model: Ministral 3 8B (ministral-8b-2512)

Decision: the intent classifier uses Ministral 3 8B. In production set `TALK_LLM_MODEL=ministral-8b-2512` (the Mistral API id of the OpenRouter model `mistralai/ministral-8b-2512`), with `TALK_LLM_BASE_URL` and `TALK_LLM_API_KEY` empty so Mistral and `MISTRAL_API_KEY` are used; prefer the dated id to `ministral-8b-latest`. Golden set results of 2026-12-15 (55 cases, text, through OpenRouter, JSON mode, temperature 0; prices are OpenRouter list prices in USD per million tokens, in / out; latency is `latency_ms.llm` p50 / p95; cost is per 100 turns):
- `mistralai/ministral-3b-2512` (0.10 / 0.10): 83.6%, 2 critical errors (b033, b036), FAIL; 592 / 1263 ms; 0.0071.
- `mistralai/ministral-8b-2512` (0.15 / 0.15): run 1 96.4%, 0 critical, PASS, 738 / 1215 ms; run 2 96.4%, 0 critical, PASS, 666 / 1331 ms; 0.0106.
- `mistralai/mistral-small-3.2-24b-instruct` (0.075 / 0.20, served by DeepInfra in fp8, not by Mistral): 94.5%, 1 critical error (b054, a prompt injection), FAIL; 966 / 3468 ms; 0.0057.
- `mistralai/mistral-small-2603` (0.15 / 0.60): 94.5%, 1 critical error (b053, a prompt injection), FAIL; 757 / 1104 ms; 0.0127.
`ministral-14b-2512` and `mistral-large-2512` were not run because a cheaper model passed. Every answer was valid JSON (no fallback). Latencies go from this build machine through OpenRouter to the model's provider; production calls Mistral from Vercel in Paris, so they will differ and the M5 latency target is measured on 20 real spoken turns. The reports are `docs/tests/talk-eval-2026-12-15-*.md`, with a summary in `docs/tests/talk-eval-2026-12-15-model-choice.md`. The speech-to-text part of spike S4 needs a Mistral key and recorded French phrases: it stays an owner task, with the steps in that summary.

Reason: PRD 15.5 asks for the cheapest model that passes the golden set (at least 90%, 0 critical errors), and Ministral 8B passed both runs with the same scores while the cheaper models failed on critical cases. Mistral Small 3.2 costs less per turn but followed an injection; it was served by another provider on OpenRouter, so a run against Mistral's own `mistral-small-2506` could differ, but at about 0.01 USD per 100 turns the saving would not matter for the tests.

## 2026-12-15: README, owner setup checklist and test protocol

Decision: `README.md` follows the order of PRD 10.3 and adds, after the partition format, how to write a story, the repository layout, how to install and run each part, the list of commands, and tests and CI. The step-by-step path from the repository to Test 1 and Test 2 (Mac, sound sources, casting, Vercel, Neon, Blob, tokens, spikes S1 and S4) is in `docs/setup.md`, which marks the steps that could not be run on the build machine. The audio demo of PRD 10.3 waits for Test 1. `docs/tests/protocol.md` holds the French messages for testers and the questions of the follow-up calls.

Reason: the README stays short and readable for portfolio readers, while the owner gets one checklist with every value and where it comes from.

## 2026-12-15: Production settings in the root .env, development settings in web/.env.local

Decision: `docs/setup.md` tells the owner to keep the production values (`BLOB_READ_WRITE_TOKEN`, `DATABASE_URL`, `TEST_TOKENS`, `PUBLIC_BASE_URL`) in `.env` at the repository root, and only development values in `web/.env.local`, without `DATABASE_URL`. `immerscore publish`, `immerscore eval --talk` and `npm run report` already read the root `.env`; Next.js does not.

Reason: with `DATABASE_URL` in `web/.env.local`, every `npm run dev` session would be written to the test database. With this split, local development keeps the in-memory store.

## 2026-12-15: Tester privacy in the protocol

Decision: the list that links a person to a tester label, and the notes of the follow-up calls, stay outside the repository. Calls are not recorded. Testers are asked not to talk about the test with each other until the end of the window, and no message tells them what differs between the two versions. In Test 2, messages say that testers can answer the character as they like, without asking them to speak.

Reason: the repository is public and holds no tester data (CLAUDE.md), the A/B test is blind (PRD 14.5), and H3 measures whether listeners choose to speak, so the messages must not push them to.

## 2026-12-15: Talk recorder: one AudioContext per recording and a WAV made in the browser

Decision: `web/lib/audio/recorder.ts` creates its own AudioContext inside the tap on « Appuie pour parler », loads `web/public/recorder-worklet.js` (an AudioWorklet that posts the samples of the microphone, downmixed to one channel), and closes that context and stops every microphone track when the recording ends or is dropped. getUserMedia asks for one channel with echo cancellation and noise suppression. The samples are low-pass filtered (windowed sinc with a Blackman window, cutoff 7 kHz) and resampled from the context rate (44.1 or 48 kHz) to 16 kHz, then written as a 16-bit mono WAV with the plain 44-byte header. A recording keeps at most 20 seconds, and stop() waits at most 1 second for the last samples. On Safari, `navigator.audioSession.type` is "play-and-record" while the microphone is open and goes back to its earlier value ("playback") after.

Reason: the player's AudioContext stays untouched and nothing stays open between turns. The filter keeps sounds above 8 kHz from folding into the speech band, and WAV avoids the codec differences between Safari and Chrome (PRD 14.6).

## 2026-12-15: Talk inputs in phase 2

Decision: in phase 2 each talk turn offers the microphone first, with « Écrire plutôt » and « Je ne peux pas parler » (the tap options). The input the listener picks stays for the next turns of that talk, and each new talk starts with the microphone. A refused microphone (NotAllowedError, SecurityError) or a missing one (no device, no getUserMedia or AudioWorklet, a page not served over https) is remembered for the session: talk scenes then offer the tap options and the text field, and one talk_fallback event says why (`mic_denied`, `mic_unavailable`). Any other recorder error gives the tap options for that turn only (`mic_failed`). The loop is 6 dB lower from the moment the microphone is open until the recording stops or is dropped. A pause, an interruption or the page being hidden drops a recording in progress without sending it. In the text field, Enter sends and Shift+Enter starts a new line; the field stays usable while the character speaks, and sending waits until the reply has played. Keys 1 to 3 pick options only when the options are on screen, never while typing. The double tap guard also treats a change of input or of microphone state as a new screen.

Reason: PRD 14.4 offers the three inputs and H3 measures whether listeners choose to speak, so voice comes first. Asking again for a microphone that was refused would only show the browser's error again. Dropping the recording when the page hides keeps the microphone from recording in the background.

## 2026-12-15: Talk calls from the player

Decision: when the listener stops speaking or sends text, the thinking clip plays at once and the input goes to /api/talk with the talk's state: story id, node, turn, flags, and a history of at most 10 items, each the server's transcript, the typed text or the tap option label (at most 1,000 characters) with the reply id it got. The 6 second limit of PRD 14.6 runs from the end of the input and includes the time to finish the WAV; after it, the request is aborted and a late answer is ignored. A talk call is never retried. Every failure gives the tap options for that turn and one talk_fallback event with `mode`, `reason` (`timeout`, `network_error`, `rate_limited`, `http_error`, `bad_answer`, `recorder_failed`, or the server's `not_configured` or `llm_failed`), `turn`, `latency_ms`, and `status` when there was an HTTP answer. The talk_turn event of a voice or text input carries the server's confidence, the time from the end of the input to the answer, and the server's reason for a not_understood, never what was said.

Reason: the listener is waiting, so a second try would only push the tap options further away. The reasons let the report count why voice failed, and a history of reply ids lets the server rebuild the conversation from the published manifest instead of trusting text from the browser.

## 2026-12-15: The phase 2 end-to-end test

Decision: `npm run e2e` starts a second server on port 3101 with TEST_PHASE=2 on the same build, and the Playwright project phase-2 runs `web/e2e/talk.spec.ts` in Chromium with a fake microphone (a generated beep, permission granted without a prompt). The tests answer /api/talk themselves with page.route after checking the meta, the typed text and the WAV header, so no transcription or classifier API is called. They cover a spoken and a typed turn, the 6 second fallback, a refused microphone, and the release of the microphone after each turn and when the page is hidden.

Reason: the end-to-end test must run without any key or model (CLAUDE.md). Real speech and real latency are measured on 20 spoken turns on phones (M5 acceptance).

## 2026-12-15: Transcripts are kept in phase 2 only

Decision: /api/talk writes a transcript only when `TEST_PHASE` is 2 and the session opted in. Classification works in every phase, so the golden set can still run before Test 2. This refines the decision "Missing keys, failed transcriptions and failed classifications", which said that the route does not read `TEST_PHASE`.

Reason: the phase 1 consent screen has no transcript box and the player always sends false there, so a phase 1 session that says it opted in was made by hand. PRD 17.4 keeps transcripts only with the opt-in the listener saw.

## 2026-12-15: A reply id may be `not_understood`

Decision: the web keeps the author's reply named `not_understood` apart from the talk's built-in not_understood line. The player picks the built-in line by the intent of the step (`not_understood`), not by the reply id. The server's history reader takes a reply of that name first. When a talk has such a reply, the player leaves the built-in line out of the history it sends to /api/talk, since `"not_understood"` there would name the reply. The web does not refuse such a manifest, because `immerscore check` accepts it.

Reason: PRD 11.9 reserves `not_understood` for intent ids only, so a valid story can use it as a reply id. Refusing it in the player alone would break a story that passed the check. The history keeps its shape, so the engine's talk eval is unchanged.

## 2026-12-15: TEST_TOKENS labels are trimmed

Decision: the server trims each tester label of TEST_TOKENS before it uses or stores it. A label such as " EVAL01" is stored as "EVAL01" and counts as an EVAL dry run, as `immerscore` reads it (`is_dry_run_label` trims too).

Reason: both sides must agree on which sessions are dry runs. Otherwise a talk eval run counts in the A/B count and in the Test report, and hits the 30 calls per session limit.

## 2026-12-15: The microphone button keeps the keyboard focus

Decision: while the microphone opens, « Appuie pour parler » is marked `aria-disabled` and ignores taps, instead of being `disabled`. « Écrire plutôt » and « Je ne peux pas parler » stay usable while the microphone opens; switching drops the opening microphone. They stay disabled while it records.

Reason: a disabled button loses the keyboard focus in Chromium, so a second space reached the page and paused the story, which dropped the recording (PRD 14.4: tap again to stop; 17.6: every action by keyboard). A permission prompt left unanswered on a desktop browser must not block the tap options that PRD 14.4 offers to listeners who cannot talk.

## 2026-12-15: The idle line waits again after a dropped recording

Decision: when a pause, an interruption, the page being hidden or a switch of input drops a recording, the talk's idle timer starts again from zero (paused with the story when it is paused). The idle line still plays at most once per talk.

Reason: starting a recording stops the idle timer, and nothing started it again, so the idle line of PRD 11.9 step 7 never played in that turn.

## 2026-12-15: next dev writes no AGENTS.md

Decision: `web/next.config.ts` sets `agentRules: false` and `experimental.agentUpgrade: false`, so `npm run dev` does not write `web/AGENTS.md`.

Reason: Next.js 16 writes that file by default. Git does not ignore it, its text has em dashes and tells agents to commit it, and CLAUDE.md already holds the rules for agents in this repo.

## 2026-12-15: check enforces the manifest contract that render would hit

Decision: `immerscore check` reports a talk reply id that is not snake_case (`^[a-z][a-z0-9_]*$`), as it does for intent ids. It also reports, reachable or not, a choice with fewer than 2 options and a talk with fewer than 2 tap options (the counts in reachable states still apply). A `seed` must be ASCII digits.

Reason: spec/manifest.schema.json requires these on every node, so a story that check accepted failed at the export stage, after the whole generation and mix. A reply id such as `r:order` even crashed the encode stage. `seed=²` crashed check with a traceback instead of one line.

## 2026-12-15: A scene's flag changes are exported as their net effect

Decision: the manifest lists each flag of a scene's `@set` and `@unset` lines in one list only: the last line that names it wins, as `immerscore check` applies them in file order.

Reason: the player applies `set`, then `unset`. A scene with `@unset lantern` then `@set lantern` ended with the flag true for check and false in the player, which then showed a choice with 1 option.

## 2026-12-15: French grouped numbers and decimals in the CER

Decision: before numbers become words, digit groups of 3 after a space, a no-break space or a narrow no-break space join the number before them ("1 000" is "mille", "10 000" is "dix mille"). French decimals are read from their digits ("2,50" is "deux virgule cinquante"); decimals that start with 0 are still read digit by digit.

Reason: each group was spelled alone ("un zéro"), so a correctly spoken line with French thousands failed the 8% CER on every take and the blocking row.

## 2026-12-15: A spoken line planned on the file engine falls back

Decision: an asset planned on `file` without a `file=` cue (a cast member on `file`, PRD 21 Q13) gets the kind's engines of engines.yaml as fallbacks, `file` excluded, and the fallback is reported. A cue with `file=` keeps no fallback: a file the owner chose that cannot be read stops the render.

Reason: Q13's default says the file engine refuses spoken lines and generation falls back to the next TTS engine. A placeholder or a generated sound in place of a chosen recording would hide the problem.

## 2026-12-15: The story language is in the key of engines that read it

Decision: an engine with `uses_lang = True` (Chatterbox) gets the story language in its asset key fields. Other engines' keys are unchanged.

Reason: Chatterbox sends the language to the model (PRD 13.3: the key holds everything that changes the audio). Voxtral's voice already sets the language, and keeping its keys avoids regenerating the lock of the reference story.

## 2026-12-15: Talk clips reach the dialogue level of the mastered scene

Decision: the dialogue level after mastering (`SceneMix.dialogue_lufs`) is measured on the dialogue bus with the gains the master chain applied to the scene (`master.stem_after_chain`: the mastered mix divided by the high-passed mix, per channel and per frame). Talk clips are normalized to it, limited at -1 dBTP, and raised again when the limiter lowered them (up to 4 passes, as the scene master). After a scene without a spoken line, clips aim at -16 LUFS in both variants.

Reason: the old estimate (dialogue bus plus the loudness change of the whole mix) was 3.8 LU too high when loud effects dominate a scene, since the compressor then works on the voice alone. The clip was limited once and never brought back up, so it missed its target and failed the blocking row. The old fallback for a scene without lines gave targets of +5.7 LUFS in rich and -20 LUFS in plain.

## 2026-12-15: check warns about a scene without a spoken line

Decision: `immerscore check` warns when a scene has no spoken line: its plain segment is silent, so the blocking Loudness and Variant match rows of the render fail.

Reason: such a story passed check but could never be published. PRD 11.11 does not forbid the scene, so it is a warning, not an error (open question).

## 2026-12-15: A STOP or a bed timed after the scene end does not happen in that scene

Decision: a STOP or an AMBIENCE or MUSIC replacement whose time is at or after the end of the scene's audio (tail included) is ignored for the bed it would stop: the bed plays to the end, stays in the loop and gets the END fade. A bed that starts after the end is left out of the loop.

Reason: the bed was marked stopped but still played at full level to the last sample, so the loop left it out (silent loop, against D9) and a last scene ended on a cut instead of its fade.

## 2026-12-15: publish runs web/'s own tsx without terminal input

Decision: publish runs `npx --no tsx scripts/upload.ts --dir ../dist/<id> ...` from web/, with no standard input.

Reason: from the repository root npx did not see web/node_modules and downloaded the latest tsx, outside web/package-lock.json, then ran it with the Blob token in its environment. On a terminal it asked "Ok to proceed?" without a newline, so publish looked frozen.

## 2026-12-15: A talk eval of a private golden file stays out of docs/tests/

Decision: `immerscore eval --talk` writes its report to docs/tests/ only when the golden file is under stories/. Otherwise the report goes to `.cache/immerscore/talk-eval/`, and the command says so.

Reason: the report quotes the input of every failed case. PRD 21 Q38 keeps real transcripts out of git with a file under .cache/, and docs/tests/ is committed.

## 2026-12-15: The review page's pick command runs through uv

Decision: review.html copies `uv run --project engine immerscore pick <story> <key> <take>`.

Reason: after `uv sync --project engine` a bare `immerscore` is not on the PATH, so the pasted command failed. The README runs every immerscore command this way, from the repository root.

## 2026-12-15: Stable Audio 3 small is the first sound and music engine

Decision: the `stableaudio3` engine (`engine/immerscore/engines/stableaudio3.py`) runs Stable Audio 3 small through mlx-audio, with only the calls of mlx-audio's model page and of its 0.6.11 source: `mlx_audio.music.load(<model id>)`, then `next(model.generate(text=prompt_en, duration=..., steps=8, seed=seed))`. Kind `sfx` (effects and ambiences) loads `mlx-community/stable-audio-3-small-sfx`, kind `music` loads `mlx-community/stable-audio-3-small-music`. The 44.1 kHz stereo output is resampled to 48 kHz. It installs with `uv sync --project engine --extra stableaudio3` (`mlx-audio[music]>=0.6.11`, Apple Silicon only). `engines.yaml` follows the S2 desk research: `sfx: [stableaudio3, woosh, library, fake]`, `music: [stableaudio3, library, fake]`, `sing: [soulx, file, fake]`. Its lock and manifest license is the short text "Stability AI Community License".

Reason: of the candidates in `docs/spikes/s2-desk-research.md`, only Stable Audio 3 small has a high-confidence Python call from official sources. It runs on the Mac's GPU with the library the Voxtral engine already uses, makes up to 120 s, and its license allows the tests and a small commercial start. The order is a desk result: spike S2 on the owner's Mac confirms it. That license has no SPDX id.

## 2026-12-15: No adapter for Woosh, SoulX-Singer, Stable Audio 3 medium or an API engine

Decision: `woosh` and `soulx` stay in `engines.yaml` as engines without an adapter (their reason says why), Stable Audio 3 medium and Stability's PyTorch package get no adapter, and no API engine is added.

Reason: the desk research rated them medium or low confidence, and an adapter must not guess an API. Woosh needs its own PyTorch environment and makes about 5 s only. SoulX-Singer needs a reference voice, lyrics and notes, not a prompt, so the humming comes from a recording (PRD 19). ElevenLabs has no seed and conflicts with D3 (local models only).

## 2026-12-15: Generation loads one model per engine and kind

Decision: `generate.py` groups missing takes by engine and kind, not by engine alone. An engine serving two kinds (stableaudio3) is loaded, used and unloaded once per kind, each time behind the RAM guard. The engine also refuses a request of another kind than the model it loaded.

Reason: the registry makes one engine instance per kind, and its model id comes from the kind. Grouped by engine alone, the music cues ran on the instance made for the first cue of the list, an ambience, so they would have been generated by the sound effects model.

## 2026-12-15: A one-shot effect without dur is generated at 5 seconds, then trimmed

Decision: Stable Audio 3 needs a duration. A one-shot SFX without `dur` is generated at 5 s, and its leading and trailing silence under -60 dBFS is cut (30 ms kept). A cue with `dur` keeps its exact length. Changing this number or the trim means raising the engine's `version`, so the asset keys change.

Reason: the model fills the length it is given, so the 10 s maximum of a one-shot would make long events and long `wait` cues. Five seconds fits the reference story's effects without `dur` (thunder, bells, a dog, a door); the author sets `dur=` when a sound needs more, and spike S2 can tune the value.

## 2026-12-15: The HRTF file stays unpinned after the S2 desk research

Decision: `engine/immerscore/hrtf.py` is unchanged (SADIE II D2, no SHA-256) and `spatial.mode` stays `simple`.

Reason: the research could not download the file (Zenodo and York were blocked), so its SHA-256 is unverified. It also reports that D2 is the KEMAR and D1 the KU 100, and proposes D1 from Zenodo record 12092466. Both are the owner's call (PRD 21 Q4 and Q20).

## 2026-12-15: The owner's S2 and HRTF steps follow the desk research

Decision: `docs/setup.md` gives the owner a copy-paste script for spike S2 that generates the five test prompts of `docs/spikes/s2-desk-research.md` with Stable Audio 3 small, two seeds each, into `.cache/s2/`, and prints the time, the model's peak memory and the free RAM of each clip. It uses only the mlx-audio calls of the research and of the `stableaudio3` engine. The HRTF step asks the owner to choose the SADIE II head (D1 recommended) before a coding agent changes `hrtf.py`, then to pin the hash. The README license section says "Powered by Stability AI".

Reason: the owner can measure speed, memory and quality without writing code, and the clips stay out of git. The script was checked on Linux against a stand-in for mlx-audio only, so its first run on the Mac is its real test. The Stability AI Community License asks for that credit when a product uses the model.

## 2026-12-15: HRTF file: SADIE II subject D1 (KU 100) from Zenodo

Decision: `engine/immerscore/hrtf.py` downloads `D1_HRIR_SOFA.zip` of SADIE II version 2-2 from Zenodo record 12092466 and keeps `D1_48K_24bit_256tap_FIR_SOFA.sofa`. `SHA256` stays unpinned and `spatial.mode` stays `simple` until the owner checks the download (`docs/setup.md`, section 1). This replaces the earlier entry that left `hrtf.py` unchanged.

Reason: the S2 desk research found that the code downloaded subject D2, which is the KEMAR head, and labeled it KU100. The first decision meant the KU 100, so the code now matches it. Zenodo is the citable version and publishes checksums. Neither host could be reached from the build machine, so the owner's first download is still the real check.

## 2026-12-29: HRTF spatializer on, SADIE II D1 hash pinned

Decision: `engines.yaml` sets `spatial: { mode: hrtf, sofa: .cache/immerscore/hrtf/D1_48K_24bit_256tap_FIR_SOFA.sofa }`, and `SHA256` in `engine/immerscore/hrtf.py` is `366321fa78f211bacc0ec6bea96701625b196a5db54ec16748b0eab0b9705f75`. CI and fresh clones have no SOFA file, so their renders use the `simple` spatializer with a warning, as before.

Reason: the build machine could reach York and Zenodo on 2026-12-29. Both give Apache 2.0 and D1 = KU 100, the Zenodo MD5 of `D1_HRIR_SOFA.zip` and the SHA-256 of the download match the values a third party published, and the fake render with HRTF passes every blocking eval (`Left and right` 4.29 dB, 47 s instead of 21 s). That was the last step of PRD 21 Q20, so the owner has nothing left to do but fetch the file.

## 2026-12-29: Golden set second opinion

Decision: the draft labels of `stories/ep00-la-crue/talk-golden.jsonl` are kept. Three agents labeled the 55 cases blind (without the draft labels), each with its own lens (literal reading of the intents, a real player's meaning, injection and edge cases), and all three gave the draft label on every case. Six cases got only medium confidence: b020, b035, b036, b040, b050 and b055 (PRD 21, Q44).

Reason: the owner asked the agent to do the remaining owner steps itself. Model labels are not a human ground truth, so O6 stays open for the owner, but there is no label to change.

## 2026-12-29: Stable Audio 3 small stays first for effects, ambiences and music

Decision: the order of `engines.yaml` is unchanged (`sfx: [stableaudio3, ...]`, `music: [stableaudio3, ...]`). The first run of spike S2 happened on the build machine (Linux, CPU only); its results are in `docs/spikes/s2-desk-research.md`, "Results on the build machine". The owner still scores the clips by ear and times them on the Mac.

Reason: the adapter made real sound end to end, the same seed gave the same audio, 8 of the 10 test clips matched their own prompt best by an automatic CLAP check, and a full render of the reference story with these sounds and the HRTF spatializer passed every blocking eval it could measure. The sluice gate prompt was the weak one (both clips closer to "rain"), so it is the first to listen to. Voices could not be rendered here: 4-bit Voxtral runs on one CPU core in MLX for Linux, about 1000 times slower than real time, although its one test line was transcribed exactly.

