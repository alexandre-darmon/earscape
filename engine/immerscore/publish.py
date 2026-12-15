"""`immerscore publish <story> [--dry-run] [--allow-fake]`: upload the last render and print the test links (PRD 13.8).

Steps, each of which stops the command with a message when it fails:

1. The story folder is read for its id and version (front matter).
2. `dist/<id>/` must hold `manifest.json`, `eval-report.json` and `render-report.json` of the same
   render (same `rendered_at`), and the manifest must have the story's version. Bump the version in
   story.score.md, then render again: the files of a version are uploaded under that version.
3. The last evaluation (`eval-report.json`, from render or `immerscore eval --audio`) must have passed:
   no blocking eval failed, crashed or was skipped (a skipped blocking eval is not a pass). It must
   cover the whole manifest (not a `render --only NODE`: run `eval --audio` then), and the manifest
   must hold both variants, which the A/B test plays.
4. The render must not use the fake engine: neither `--engine fake` (render-report.json), nor a fake
   take heard in the manifest (a fallback), nor the fake transcriber (it returns the script, so no CER
   is measured). `--allow-fake` publishes it anyway, for a rehearsal of the whole flow (docs/decisions.md).
5. Settings come from the process environment, then `.env` at the repository root, then
   `web/.env.local` (the same order as web/scripts/upload.ts). `BLOB_READ_WRITE_TOKEN` is needed
   unless `--dry-run`. Its value is never printed: a line of the upload's output that holds it is masked.
6. `npx --no tsx scripts/upload.ts --dir ../dist/<id> --id <id> --version <version> [--dry-run]` runs
   from web/, so npx uses web/'s own tsx (`npm install` in web/) and never downloads one; it gets no
   terminal input, so nothing can wait for an answer. Its output is shown as it comes. The script uploads
   the manifest and the audio files it names, then `current.json` (docs/decisions.md, "Publish only what
   the manifest points to").
7. The test links: `PUBLIC_BASE_URL/test/<token>` for each token of `TEST_TOKENS` (JSON map from token
   to tester label), sorted by label. Labels that start with EVAL are the owner's dry runs and are marked.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from . import paths

TOKEN_VARIABLE = "BLOB_READ_WRITE_TOKEN"
ENV_FILES = (".env", "web/.env.local")
UPLOAD_SCRIPT = "web/scripts/upload.ts"
WEB_DIR = "web"
MASK = "[hidden]"
_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")

Say = Callable[[str], None]
Runner = Callable[[list[str], Path, Mapping[str, str], Say], int]


class PublishError(RuntimeError):
    """Publishing is refused or failed. The message says why and what to do."""


@dataclass
class PublishResult:
    story_id: str
    version: str
    dry_run: bool
    command: list[str]
    links: list[tuple[str, str]] = field(default_factory=list)  # (label, url)


# Settings ----------------------------------------------------------------------------------------------------


def parse_env(text: str) -> dict[str, str]:
    """KEY=VALUE lines of a .env file: comments, blank lines, `export` and quotes as in web/scripts/env.ts."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] in "\"'" and value.endswith(value[0]):
            value = value[1:-1]
        else:
            value = re.sub(r"\s+#.*$", "", value)
        values[key] = value
    return values


def read_settings(root: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Settings for publish: the environment wins, then `.env`, then `web/.env.local`. Empty values are skipped."""
    environ = os.environ if environ is None else environ
    settings: dict[str, str] = {}
    for name in reversed(ENV_FILES):
        path = root / name
        if path.is_file():
            settings.update({key: value for key, value in parse_env(path.read_text(encoding="utf-8")).items() if value})
    settings.update({key: value for key, value in environ.items() if value})
    return settings


def links_for_testers(settings: Mapping[str, str]) -> tuple[list[tuple[str, str]], list[str]]:
    """(label, URL) for each token of TEST_TOKENS, sorted by label, and the problems found."""
    base = (settings.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    raw = (settings.get("TEST_TOKENS") or "").strip()
    problems = []
    if not raw:
        problems.append("TEST_TOKENS is not set (a JSON map from link token to tester label)")
    if not base:
        problems.append("PUBLIC_BASE_URL is not set (the URL of the deployed player)")
    if problems:
        return [], problems
    try:
        tokens = json.loads(raw)
    except ValueError:
        return [], ["TEST_TOKENS is not valid JSON"]
    if not isinstance(tokens, dict) or not all(isinstance(v, str) for v in tokens.values()):
        return [], ["TEST_TOKENS must be a JSON object from token to tester label"]
    links = [(label, f"{base}/test/{quote(token, safe='')}") for token, label in tokens.items()]
    return sorted(links, key=lambda item: (item[0].lower(), item[1])), []


def is_dry_run_label(label: str) -> bool:
    """Testers whose label starts with EVAL (case ignored) are the owner's dry runs, as in the web app."""
    return label.strip().upper().startswith("EVAL")


# Checks of the last render -----------------------------------------------------------------------------------


def _read_json(path: Path, what: str) -> dict[str, Any]:
    if not path.is_file():
        raise PublishError(f"{what} not found: {path}. Render the story first (immerscore render)")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PublishError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PublishError(f"{path} is not a JSON object")
    return data


def check_render(out: Path, story_id: str, version: str, allow_fake: bool) -> list[str]:
    """Refuse a render that is missing, stale, failed its blocking evals or used the fake engine.

    Returns notes to print (for example the fake engine allowed for a rehearsal). Raises PublishError.
    """
    manifest = _read_json(out / "manifest.json", "manifest.json")
    evals = _read_json(out / "eval-report.json", "eval-report.json")
    report = _read_json(out / "render-report.json", "render-report.json")
    story = manifest.get("story") if isinstance(manifest.get("story"), dict) else {}
    if story.get("id") != story_id:
        raise PublishError(f"dist/{story_id}/manifest.json is for story '{story.get('id')}', not '{story_id}'")
    if story.get("version") != version:
        raise PublishError(
            f"manifest.json is version {story.get('version')} but story.score.md says {version}: render again"
        )
    rendered = story.get("rendered_at")
    if evals.get("rendered_at") != rendered or report.get("rendered_at") != rendered:
        raise PublishError(
            "eval-report.json, render-report.json and manifest.json come from different renders: render again"
        )
    failed = [str(item) for item in evals.get("blocking_failures") or []]
    skipped = [str(item) for item in evals.get("blocking_skipped") or []]
    for row in evals.get("rows") or []:
        if not isinstance(row, dict) or not row.get("blocking"):
            continue
        if row.get("status") in ("fail", "error") and row.get("id") not in failed:
            failed.append(str(row.get("id")))
        if row.get("status") == "skipped" and row.get("not_measured") and row.get("id") not in skipped:
            skipped.append(str(row.get("id")))
    if failed:
        raise PublishError(f"blocking evals failed in the last render: {', '.join(failed)} (see eval-report.md)")
    if skipped:
        raise PublishError(
            f"blocking evals were skipped in the last render, which is not a pass: {', '.join(skipped)} "
            "(see eval-report.md; run immerscore eval --audio once they can be measured)"
        )
    if evals.get("passed") is not True:
        raise PublishError("the last evaluation did not pass (eval-report.json: passed is not true)")
    _check_scope(manifest, evals, story_id)
    fake = _fake_assets(manifest, report, evals)
    if fake and not allow_fake:
        raise PublishError(
            f"the render used the fake engine ({fake}): render with real engines, or pass --allow-fake to "
            "publish placeholder audio for a rehearsal"
        )
    return (
        [f"warning: publishing placeholder audio of the fake engine ({fake}), allowed by --allow-fake"] if fake else []
    )


def _check_scope(manifest: dict[str, Any], evals: dict[str, Any], story_id: str) -> None:
    """The last evaluation must cover the whole manifest, and the manifest both variants of the A/B test.

    After `render --only NODE`, eval-report.json holds the evals of that node only while the manifest
    keeps every other scene, which these evals never measured. `immerscore eval --audio` measures every file.
    """
    variants = [str(item) for item in manifest.get("variants") or []]
    if sorted(variants) != ["plain", "rich"]:
        raise PublishError(
            f"manifest.json has only {', '.join(variants) or 'no variant'}: render both variants, the A/B test "
            "plays both (immerscore render without --variant)"
        )
    scope = evals.get("scope") if isinstance(evals.get("scope"), dict) else {}
    again = f"run immerscore eval <story> --audio for {story_id}, which measures every file of the render"
    if scope.get("only"):
        raise PublishError(f"the last evaluation covered only node {scope['only']} (render --only): {again}")
    evaluated = [str(item) for item in scope.get("variants") or []]
    if not set(variants) <= set(evaluated):
        raise PublishError(
            f"the last evaluation covered {', '.join(evaluated) or 'no variant'}, not every variant of "
            f"manifest.json ({', '.join(variants)}): {again}"
        )


def _fake_assets(manifest: dict[str, Any], report: dict[str, Any], evals: dict[str, Any] | None = None) -> str:
    """How the fake engine shows in a render, or "" when it does not.

    A fake transcriber counts too: it returns the script, so the CER rows pass without measuring anything.
    """
    command = report.get("command") if isinstance(report.get("command"), dict) else {}
    licenses = [item for item in manifest.get("licenses") or [] if isinstance(item, dict)]
    fake = [item for item in licenses if item.get("source") == "generated:fake"]
    stt = [
        (data.get(field) or {}).get("engine")
        for data, field in ((report, "stt"), (evals or {}, "transcription"))
        if isinstance(data.get(field) or {}, dict)
    ]
    if command.get("engine") == "fake":
        return "rendered with --engine fake"
    if fake:
        return f"{len(fake)} of {len(licenses)} assets heard are fake takes"
    if "fake" in stt:
        return "lines and segments transcribed with the fake engine, so no CER was measured"
    return ""


# Upload -------------------------------------------------------------------------------------------------------


def upload_command(story_id: str, version: str, dry_run: bool) -> list[str]:
    """The upload command, run from web/ (WEB_DIR).

    From web/, npx finds web/'s own tsx, the version of package-lock.json. `--no` makes npx fail instead
    of downloading a tsx from the registry, which would run with the Blob token in its environment.
    """
    script = Path(UPLOAD_SCRIPT).relative_to(WEB_DIR).as_posix()
    command = ["npx", "--no", "tsx", script, "--dir", f"../dist/{story_id}", "--id", story_id, "--version", version]
    return [*command, "--dry-run"] if dry_run else command


def run_streaming(command: list[str], cwd: Path, env: Mapping[str, str], say: Say) -> int:
    """Run a command and pass each line of its output (stdout and stderr together) to `say` as it comes."""
    try:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.DEVNULL,  # nothing may wait for an answer on a terminal (npx asks without a newline)
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise PublishError(f"cannot run {command[0]}: {exc} (install Node.js 22, then npm install in web/)") from exc
    assert process.stdout is not None
    for line in process.stdout:
        say(line.rstrip("\n"))
    return process.wait()


def publish_story(
    folder: Path,
    *,
    dry_run: bool = False,
    allow_fake: bool = False,
    say: Say = print,
    runner: Runner = run_streaming,
    environ: Mapping[str, str] | None = None,
) -> PublishResult:
    """Check the last render, upload it with web/scripts/upload.ts and print the test links. Raises PublishError."""
    from .score.parser import load_story

    folder = Path(folder)
    root = paths.find_root(folder)
    if root is None:
        raise PublishError(f"engines.yaml not found in {folder} or its parents")
    story, findings = load_story(folder)
    errors = [item for item in findings if item.level == "error"]
    if errors:
        raise PublishError(f"the story has {len(errors)} errors: run immerscore check")
    story_id, version = story.front.id, str(story.front.version or "")
    if not story_id or not version:
        raise PublishError("the story needs an id and a version in its front matter")
    notes = check_render(root / "dist" / story_id, story_id, version, allow_fake)
    for note in notes:
        say(f"publish: {note}")
    settings = read_settings(root, environ)
    token = settings.get(TOKEN_VARIABLE, "")
    if not dry_run and not token:
        raise PublishError(f"{TOKEN_VARIABLE} is not set (environment, .env or web/.env.local); --dry-run needs none")
    if not (root / UPLOAD_SCRIPT).is_file():
        raise PublishError(f"{UPLOAD_SCRIPT} not found in {root}")
    command = upload_command(story_id, version, dry_run)
    say(f"publish: {story_id} {version}: {'dry run, nothing is uploaded' if dry_run else 'uploading to Vercel Blob'}")
    say(f"publish: running {' '.join(command)}")
    env = {**(os.environ if environ is None else environ)}
    if token:
        env[TOKEN_VARIABLE] = token

    def show(line: str) -> None:
        say(line.replace(token, MASK) if token else line)

    code = runner(command, root / WEB_DIR, env, show)
    if code != 0:
        raise PublishError(
            f"the upload failed (exit code {code}): see the lines above (if npx says tsx is missing, run npm "
            "install in web/). current.json is written last, so the player keeps the version it had unless "
            "that last step ran"
        )
    result = PublishResult(story_id, version, dry_run, command)
    links, problems = links_for_testers(settings)
    result.links = links
    for problem in problems:
        say(f"publish: no test links: {problem} (environment, .env or web/.env.local)")
    if links:
        say(f"publish: test links{' (once uploaded)' if dry_run else ''}:")
        for label, url in links:
            say(f"  {label}: {url}{'  (dry run)' if is_dry_run_label(label) else ''}")
    say(f"publish: {story_id} {version} {'checked (dry run)' if dry_run else 'published'}")
    return result
