"""`immerscore publish` (PRD 13.8): checks of the last render, settings, the upload command and the test links.

The upload script is never run here: a runner function stands for the subprocess.
"""

from __future__ import annotations

import json
import sys

import pytest

from immerscore import publish
from immerscore.cli import main
from immerscore.publish import (
    PublishError,
    check_render,
    links_for_testers,
    parse_env,
    publish_story,
    read_settings,
    run_streaming,
    upload_command,
)

from .generation_helpers import write_story

TOKEN = "vercel_blob_rw_SECRET1234567890"
RENDERED = "2026-12-20T10:00:00Z"


def write_render(root, story_id="mini", version="0.1.0", *, engine=None, sources=("generated:voxtral",), evals=None):
    """dist/<id>/ with the three files publish reads (only the fields it uses)."""
    out = root / "dist" / story_id
    out.mkdir(parents=True, exist_ok=True)
    licenses = [
        {"asset": f"{index:016x}", "kind": "line", "source": source, "license": "x"}
        for index, source in enumerate(sources)
    ]
    manifest = {
        "story": {"id": story_id, "version": version, "rendered_at": RENDERED},
        "variants": ["plain", "rich"],
        "licenses": licenses,
    }
    report = {"rendered_at": RENDERED, "command": {"engine": engine, "only": None}, "stt": {"engine": "mlx-whisper"}}
    eval_report = {
        "rendered_at": RENDERED,
        "scope": {"variants": ["plain", "rich"], "only": None},
        "transcription": {"engine": "mlx-whisper"},
        "passed": True,
        "blocking_failures": [],
        "blocking_skipped": [],
        "rows": [],
    }
    eval_report.update(evals or {})
    for name, data in (("manifest.json", manifest), ("render-report.json", report), ("eval-report.json", eval_report)):
        (out / name).write_text(json.dumps(data), encoding="utf-8")
    return out


@pytest.fixture
def repo(tmp_path):
    """A repository root with the mini story, a rendered dist/ and the upload script. Returns the story folder."""
    folder = write_story(tmp_path)
    (tmp_path / "web" / "scripts").mkdir(parents=True)
    (tmp_path / "web" / "scripts" / "upload.ts").write_text("// stand-in\n", encoding="utf-8")
    write_render(tmp_path)
    return folder


class Runner:
    def __init__(self, lines=(), code=0):
        self.lines = list(lines)
        self.code = code
        self.calls = []

    def __call__(self, command, cwd, env, say):
        self.calls.append((command, cwd, dict(env)))
        for line in self.lines:
            say(line)
        return self.code


def test_parse_env():
    text = """
# comment
export TEST_TOKENS='{"k7f3": "T01"}'
PUBLIC_BASE_URL = https://earscape.vercel.app   # the player
BLOB_READ_WRITE_TOKEN="a b # not a comment"
EMPTY=
not a line
"""
    assert parse_env(text) == {
        "TEST_TOKENS": '{"k7f3": "T01"}',
        "PUBLIC_BASE_URL": "https://earscape.vercel.app",
        "BLOB_READ_WRITE_TOKEN": "a b # not a comment",
        "EMPTY": "",
    }


def test_settings_environment_first_then_env_then_web_env_local(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / ".env").write_text("A=from-env-file\nB=from-env-file\nE=\n", encoding="utf-8")
    (tmp_path / "web" / ".env.local").write_text("B=from-web\nC=from-web\nE=from-web\n", encoding="utf-8")
    settings = read_settings(tmp_path, {"A": "from-process", "D": ""})
    assert (settings["A"], settings["B"], settings["C"], settings["E"]) == (
        "from-process",
        "from-env-file",
        "from-web",
        "from-web",
    )
    assert "D" not in settings


def test_links_for_testers_sorted_quoted_and_checked():
    settings = {
        "PUBLIC_BASE_URL": "https://earscape.vercel.app/",
        "TEST_TOKENS": json.dumps({"zz9": "T02", "k7f3": "T01", "a/b": "EVAL01"}),
    }
    links, problems = links_for_testers(settings)
    assert problems == []
    assert links == [
        ("EVAL01", "https://earscape.vercel.app/test/a%2Fb"),
        ("T01", "https://earscape.vercel.app/test/k7f3"),
        ("T02", "https://earscape.vercel.app/test/zz9"),
    ]
    assert publish.is_dry_run_label("eval02") and not publish.is_dry_run_label("T01")
    assert "TEST_TOKENS is not set" in links_for_testers({"PUBLIC_BASE_URL": "x"})[1][0]
    assert "PUBLIC_BASE_URL is not set" in links_for_testers({"TEST_TOKENS": "{}"})[1][0]
    assert links_for_testers({"PUBLIC_BASE_URL": "x", "TEST_TOKENS": "{"})[1] == ["TEST_TOKENS is not valid JSON"]
    assert "JSON object" in links_for_testers({"PUBLIC_BASE_URL": "x", "TEST_TOKENS": "[1]"})[1][0]


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda out: (out / "manifest.json").unlink(), "manifest.json not found"),
        (lambda out: (out / "eval-report.json").unlink(), "eval-report.json not found"),
        (lambda out: (out / "render-report.json").unlink(), "render-report.json not found"),
        (lambda out: (out / "eval-report.json").write_text("{", encoding="utf-8"), "not valid JSON"),
    ],
)
def test_refuses_a_missing_render(tmp_path, change, message):
    out = write_render(tmp_path)
    change(out)
    with pytest.raises(PublishError, match=message):
        check_render(out, "mini", "0.1.0", allow_fake=False)


@pytest.mark.parametrize(
    "evals, message",
    [
        ({"passed": False, "blocking_failures": ["loudness"]}, "blocking evals failed in the last render: loudness"),
        ({"rows": [{"id": "clipping", "blocking": True, "status": "error"}]}, "failed in the last render: clipping"),
        ({"passed": False, "blocking_skipped": ["left_right"]}, "skipped in the last render, which is not a pass"),
        (
            {"rows": [{"id": "line_intelligibility", "blocking": True, "status": "skipped", "not_measured": True}]},
            "skipped in the last render.*line_intelligibility",
        ),
        ({"passed": False}, "did not pass"),
    ],
)
def test_refuses_failed_or_skipped_blocking_evals(tmp_path, evals, message):
    out = write_render(tmp_path, evals=evals)
    with pytest.raises(PublishError, match=message):
        check_render(out, "mini", "0.1.0", allow_fake=False)


def test_passing_rows_and_warnings_do_not_block(tmp_path):
    rows = [
        {"id": "speaker_consistency", "blocking": False, "status": "skipped", "not_measured": True},
        {"id": "left_right", "blocking": True, "status": "skipped", "not_measured": False},  # nothing to measure
        {"id": "silence_gaps", "blocking": False, "status": "fail"},
    ]
    assert check_render(write_render(tmp_path, evals={"rows": rows}), "mini", "0.1.0", allow_fake=False) == []


def test_refuses_another_version_or_render(tmp_path):
    out = write_render(tmp_path, version="0.1.0")
    with pytest.raises(PublishError, match="manifest.json is version 0.1.0 but story.score.md says 0.2.0"):
        check_render(out, "mini", "0.2.0", allow_fake=False)
    report = json.loads((out / "eval-report.json").read_text())
    report["rendered_at"] = "2026-12-19T10:00:00Z"
    (out / "eval-report.json").write_text(json.dumps(report))
    with pytest.raises(PublishError, match="different renders"):
        check_render(out, "mini", "0.1.0", allow_fake=False)


def edit_json(path, change):
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "name, change, message",
    [
        (
            "eval-report.json",
            lambda data: data.update(scope={"variants": ["plain", "rich"], "only": "intro"}),
            r"the last evaluation covered only node intro.*immerscore eval .*--audio",
        ),
        (
            "eval-report.json",
            lambda data: data.update(scope={"variants": ["rich"], "only": None}),
            r"the last evaluation covered rich, not every variant of manifest.json \(plain, rich\)",
        ),
        ("manifest.json", lambda data: data.update(variants=["plain"]), "has only plain: render both variants"),
    ],
)
def test_refuses_an_evaluation_of_part_of_the_story(tmp_path, name, change, message):
    """After `render --only NODE`, eval-report.json holds the evals of that node only, but the manifest is the
    whole story: the other scenes were never evaluated with these files. A one-variant render breaks the A/B test."""
    out = write_render(tmp_path)
    edit_json(out / name, change)
    with pytest.raises(PublishError, match=message):
        check_render(out, "mini", "0.1.0", allow_fake=True)


def test_refuses_evals_measured_with_the_fake_transcriber_unless_allowed(tmp_path):
    """The fake stt engine returns the script, so every CER is 0 whatever the audio: nothing was measured."""
    out = write_render(tmp_path)
    edit_json(out / "render-report.json", lambda data: data.update(stt={"engine": "fake"}))
    with pytest.raises(PublishError, match="transcribed with the fake engine"):
        check_render(out, "mini", "0.1.0", allow_fake=False)
    assert check_render(out, "mini", "0.1.0", allow_fake=True)
    out = write_render(tmp_path)
    edit_json(out / "eval-report.json", lambda data: data.update(transcription={"engine": "fake"}))
    with pytest.raises(PublishError, match="transcribed with the fake engine"):
        check_render(out, "mini", "0.1.0", allow_fake=False)


def test_a_render_of_one_node_needs_eval_audio_before_publish(mini_copy, capsys):
    """The real flow: render --only, publish refuses; eval --audio evaluates every file; publish goes on."""
    folder = mini_copy / "stories" / "mini"
    (mini_copy / "web" / "scripts").mkdir(parents=True)
    (mini_copy / "web" / "scripts" / "upload.ts").write_text("// stand-in\n", encoding="utf-8")
    assert main(["--engine", "fake", "render", str(folder), "--takes", "1", "--only", "win"]) == 0
    options = {"dry_run": True, "allow_fake": True, "environ": {}, "say": lambda line: None}
    with pytest.raises(PublishError, match="covered only node win"):
        publish_story(folder, runner=Runner(), **options)
    assert main(["--engine", "fake", "eval", str(folder), "--audio"]) == 0
    runner = Runner()
    publish_story(folder, runner=runner, **options)
    assert runner.calls


def test_refuses_the_fake_engine_unless_allowed(tmp_path):
    forced = write_render(tmp_path, engine="fake", sources=("generated:fake",))
    with pytest.raises(PublishError, match=r"the render used the fake engine \(rendered with --engine fake\)"):
        check_render(forced, "mini", "0.1.0", allow_fake=False)
    notes = check_render(forced, "mini", "0.1.0", allow_fake=True)
    assert notes and "allowed by --allow-fake" in notes[0]
    fallback = write_render(tmp_path, sources=("generated:voxtral", "generated:fake", "library:rain.wav"))
    with pytest.raises(PublishError, match="1 of 3 assets heard are fake takes"):
        check_render(fallback, "mini", "0.1.0", allow_fake=False)


def test_upload_command():
    """Run from web/ with --no, so npx uses web/'s own tsx (package-lock.json) and never downloads one."""
    assert upload_command("ep00-la-crue", "0.1.0", False) == [
        "npx",
        "--no",
        "tsx",
        "scripts/upload.ts",
        "--dir",
        "../dist/ep00-la-crue",
        "--id",
        "ep00-la-crue",
        "--version",
        "0.1.0",
    ]
    assert upload_command("x", "1.0.0", True)[-1] == "--dry-run"


def test_publish_needs_the_blob_token_unless_dry_run(repo, tmp_path):
    runner = Runner()
    with pytest.raises(PublishError, match="BLOB_READ_WRITE_TOKEN is not set"):
        publish_story(repo, runner=runner, environ={}, say=lambda line: None)
    assert runner.calls == []
    said: list[str] = []
    result = publish_story(repo, dry_run=True, runner=runner, environ={}, say=said.append)
    command, cwd, env = runner.calls[0]
    assert command[-1] == "--dry-run" and cwd == tmp_path / "web" and "BLOB_READ_WRITE_TOKEN" not in env
    assert result.dry_run and any("TEST_TOKENS is not set" in line for line in said)


def test_publish_runs_the_upload_streams_its_output_and_prints_links(repo, tmp_path):
    (tmp_path / ".env").write_text(
        f"BLOB_READ_WRITE_TOKEN={TOKEN}\nPUBLIC_BASE_URL=https://earscape.vercel.app\n"
        'TEST_TOKENS={"k7f3":"T01","e1":"EVAL01"}\n',
        encoding="utf-8",
    )
    runner = Runner(lines=["uploading 3 files", f"debug token={TOKEN}", "STORY_BASE_URL=https://blob.example"])
    said: list[str] = []
    result = publish_story(repo, runner=runner, environ={"PATH": "/usr/bin"}, say=said.append)
    command, cwd, env = runner.calls[0]
    assert command == upload_command("mini", "0.1.0", False) and cwd == tmp_path / "web"
    assert env["BLOB_READ_WRITE_TOKEN"] == TOKEN and env["PATH"] == "/usr/bin"
    text = "\n".join(said)
    assert TOKEN not in text and "debug token=[hidden]" in text and "uploading 3 files" in text
    assert "  EVAL01: https://earscape.vercel.app/test/e1  (dry run)" in said
    assert "  T01: https://earscape.vercel.app/test/k7f3" in said
    assert result.links[0][0] == "EVAL01" and said[-1] == "publish: mini 0.1.0 published"


def test_a_failed_upload_is_an_error(repo, tmp_path):
    with pytest.raises(PublishError, match="the upload failed .exit code 1."):
        publish_story(repo, dry_run=True, runner=Runner(code=1), environ={}, say=lambda line: None)


def test_cli_publish(repo, tmp_path, monkeypatch, capsys):
    runner = Runner(lines=["dry run: 3 files, nothing uploaded"])
    monkeypatch.setattr(publish, "run_streaming", runner)
    for name in ("BLOB_READ_WRITE_TOKEN", "TEST_TOKENS", "PUBLIC_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    original = publish.publish_story

    def with_runner(folder, **options):
        return original(folder, runner=runner, **options)

    monkeypatch.setattr(publish, "publish_story", with_runner)
    assert main(["publish", str(repo), "--dry-run"]) == 0
    assert "dry run: 3 files, nothing uploaded" in capsys.readouterr().out
    write_render(tmp_path, engine="fake", sources=("generated:fake",))
    assert main(["publish", str(repo), "--dry-run"]) == 1
    assert "--allow-fake" in capsys.readouterr().err
    assert main(["publish", str(repo), "--dry-run", "--allow-fake"]) == 0
    assert main(["publish", str(tmp_path / "missing")]) == 2


def test_the_files_of_a_real_fake_render_are_read(mini_copy):
    folder = mini_copy / "stories" / "mini"
    (mini_copy / "web" / "scripts").mkdir(parents=True)
    (mini_copy / "web" / "scripts" / "upload.ts").write_text("// stand-in\n", encoding="utf-8")
    with pytest.raises(PublishError, match="rendered with --engine fake"):
        publish_story(folder, dry_run=True, runner=Runner(), environ={}, say=lambda line: None)
    runner = Runner()
    publish_story(folder, dry_run=True, allow_fake=True, runner=runner, environ={}, say=lambda line: None)
    assert runner.calls[0][0][:6] == ["npx", "--no", "tsx", "scripts/upload.ts", "--dir", "../dist/mini"]


def test_run_streaming_passes_every_line(tmp_path):
    lines: list[str] = []
    code = run_streaming(
        [sys.executable, "-c", "import sys; print('one'); print('two', file=sys.stderr); sys.exit(3)"],
        tmp_path,
        {},
        lines.append,
    )
    assert code == 3 and sorted(lines) == ["one", "two"]
    with pytest.raises(PublishError, match="cannot run"):
        run_streaming([str(tmp_path / "no-such-program")], tmp_path, {}, lines.append)


def test_run_streaming_gives_the_command_no_terminal_input(tmp_path, monkeypatch):
    """npx would ask "Ok to proceed?" on a terminal without a newline, and publish would look frozen."""
    import subprocess

    seen: dict = {}
    real = subprocess.Popen

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", spy)
    lines: list[str] = []
    command = [sys.executable, "-c", "import sys; print(repr(sys.stdin.read()))"]
    code = run_streaming(command, tmp_path, {}, lines.append)
    assert seen.get("stdin") == subprocess.DEVNULL
    assert code == 0 and lines == ["''"]
