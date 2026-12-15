# CLAUDE.md

Instructions for coding agents working on this repo.

## Start here

- Read `PRD.md` in full before any task. Build in the order of its section 18.
- The decisions in PRD section 20 are locked. Ask Alex before changing one.
- Record every new decision in `docs/decisions.md`: date, decision, reason.
- If the PRD is silent or ambiguous, add the question to PRD section 21 with a conservative default, and continue.
- Nothing from PRD section 22 before the results of Test 1.

## Working with Alex

- Alex is a product manager who codes with AI, not a senior engineer. Prefer the simplest solution that works.
- Explain each technical trade-off in two plain sentences in the pull request description.
- Small pull requests: one milestone task at a time, with its tests.

## Repo rules

- Public repo: never commit rendered audio, model weights, API keys, tester data or personal recordings.
- Public text (README, docs, UI copy) has no em dashes and no hype words. UI copy is in French.
- `stories/ep00-la-crue/` is the reference story and the main test fixture. Alex owns its text.

## Machine

- Generation models run on Alex's MacBook Pro M6 (32 GB). Load one model at a time and keep at least 20% of RAM free.
- CI and development use the `fake` engine: the whole pipeline must run without any model.

## Commands (once M0 exists)

- Engine tests: `uv run --project engine pytest` and `uv run --project engine ruff check engine`
- Check the story: `uv run --project engine immerscore check stories/ep00-la-crue`
- Web: `cd web && npm install && npm test && npm run dev`
