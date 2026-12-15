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
