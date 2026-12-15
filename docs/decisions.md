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
