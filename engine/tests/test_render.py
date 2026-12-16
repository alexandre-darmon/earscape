"""`immerscore render` on a small story with the fake engine (PRD 13.1, 13.2, 13.7).

The small story is rendered once per session (conftest.py `mini_render`); tests that render again work
on a copy of that root (`rendered_copy`), so each of them pays only for what it checks.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from immerscore.cli import main
from immerscore.evals import report as report_module
from immerscore.evals.report import AudioEval, EvalItem
from immerscore.export.manifest import read_manifest, referenced_files, validate_manifest
from immerscore.lock import Lock, lock_path
from immerscore.render import STAGES

from .conftest import mini_files as files_of
from .conftest import mini_story
from .generation_helpers import write_story
from .mix_helpers import CAST, score

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def story(tmp_path: Path) -> Path:
    """A scene with an ambience, then a talk node with its clips, then two endings."""
    return mini_story(tmp_path)


def render(folder: Path, *args: str) -> int:
    return main(["--engine", "fake", "render", str(folder), "--takes", "1", *args])


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def rendered_copy(mini_copy) -> Path:
    """A copy of the rendered small story root (story, cache, dist/) that the test may change."""
    return mini_copy


def test_render_writes_every_output_then_reuses_everything(mini_render, rendered_copy):
    root, before, code, printed = mini_render.root, mini_render.story_files, mini_render.exit_code, mini_render.printed
    folder = mini_render.folder
    assert code == 0
    out = root / "dist" / "mini"
    for name in ("manifest.json", "review.html", "eval-report.json", "eval-report.md", "render-report.json"):
        assert f"wrote {out / name}" in printed
    assert "blocking evals: pass" in printed and "MB to publish" in printed

    manifest = read_manifest(out / "manifest.json")
    validate_manifest(manifest, root)
    assert manifest["variants"] == ["plain", "rich"]
    published = referenced_files(manifest)
    assert all((out / name).is_file() for name in published)
    assert any(name.endswith(".flac") for name in published), "the rich loop of the scene before the talk"
    assert sorted(path.name for path in out.iterdir() if path.suffix in (".m4a", ".flac")) == sorted(published)
    assert any((out / "review").glob("*.m4a")), "takes for the review page"

    report = read_json(out / "render-report.json")
    assert report["schema"] == "earscape.render-report/1"
    assert list(report["stages"]) == list(STAGES) and report["total_seconds"] > 0
    assert report["engines"]["fake"]["generated"] > 0 and report["takes_generated"] > 0
    assert report["eval"]["passed"] and report["peak_ram_mb"] > 0
    assert report["sizes"]["published_mb"] > 0 and set(report["sizes"]["first_segment_mb"]) == {"plain", "rich"}
    if report["encode"]["encoder"] == "aac":
        assert {"stage": "encode", "from": "aac_at", "to": "aac"}.items() <= report["fallbacks"][-1].items()
    assert read_json(out / "eval-report.json")["passed"] is True
    assert files_of(folder) == before, "a fake render never writes in the story folder"

    # A second render (on a copy of the same root) generates nothing and encodes nothing (PRD M2).
    copy_out = rendered_copy / "dist" / "mini"
    assert render(rendered_copy / "stories" / "mini") == 0
    again = read_json(copy_out / "render-report.json")
    assert again["takes_generated"] == 0 and again["engines"]["fake"]["generated"] == 0
    assert again["engines"]["fake"]["cached"] > 0 and again["stt"]["transcribed"] == 0
    assert again["encode"]["new"] == 0 and again["encode"]["reused"] == len(again["encode"]["files"])
    assert again["eval"]["passed"] and again["removed"] == []
    assert read_json(copy_out / "eval-report.json")["transcription"]["transcribed"] == 0, "transcripts are cached"
    assert read_manifest(copy_out / "manifest.json")["nodes"] == manifest["nodes"]


def test_one_variant_replaces_the_manifest_and_removes_the_other_files(rendered_copy, capsys):
    folder = rendered_copy / "stories" / "mini"
    out = rendered_copy / "dist" / "mini"
    assert render(folder, "--variant", "plain") == 0
    manifest = read_manifest(out / "manifest.json")
    assert manifest["variants"] == ["plain"]
    left = sorted(path.name for path in out.iterdir() if path.suffix in (".m4a", ".flac"))
    assert left == sorted(referenced_files(manifest))
    assert not any(".rich." in name for name in left)
    assert "files of earlier renders" in capsys.readouterr().out


def test_only_updates_one_node_of_the_existing_manifest(tmp_path, rendered_copy, capsys):
    fresh = story(tmp_path / "fresh")
    assert render(fresh, "--only", "win") == 0
    assert not (tmp_path / "fresh" / "dist" / "mini" / "manifest.json").exists(), "no manifest to update yet"
    assert "render the whole story once" in capsys.readouterr().out

    folder = rendered_copy / "stories" / "mini"  # rendered in full once
    out = rendered_copy / "dist" / "mini"
    old = read_manifest(out / "manifest.json")
    score_path = folder / "story.score.md"
    score_path.write_text(score_path.read_text(encoding="utf-8").replace("Gagné.", "Gagné, enfin."), encoding="utf-8")
    assert render(folder, "--only", "win") == 0
    new = read_manifest(out / "manifest.json")
    validate_manifest(new, rendered_copy)
    assert new["nodes"]["win"]["audio"] != old["nodes"]["win"]["audio"]
    assert new["nodes"]["win"]["captions"] != old["nodes"]["win"]["captions"]
    for node in ("s", "t", "lose"):
        assert new["nodes"][node] == old["nodes"][node]
    assert not (out / old["nodes"]["win"]["audio"]["plain"]["src"]).exists(), "the old file is removed"
    report = read_json(out / "render-report.json")
    assert report["command"]["only"] == "win"
    assert {item["node"] for item in report["encode"]["files"]} == {"win"}


def test_only_an_unknown_node_stops(tmp_path, capsys):
    assert render(story(tmp_path), "--only", "nowhere") == 1
    assert "plan: unknown node 'nowhere'" in capsys.readouterr().err


def test_strict_exits_1_when_a_blocking_eval_fails(rendered_copy, capsys, monkeypatch):
    def too_loud(context):
        return [EvalItem("everything", 1.0, False, "test row")]

    failing = AudioEval("always_fails", "Always fails", True, "never", "LU", too_loud)
    monkeypatch.setattr(report_module, "AUDIO_EVALS", [*report_module.AUDIO_EVALS, failing])
    folder = rendered_copy / "stories" / "mini"
    assert render(folder) == 0, "without --strict a failing eval is reported only"
    assert "blocking evals: FAIL (always_fails)" in capsys.readouterr().out
    assert render(folder, "--strict") == 1
    assert "--strict: a blocking eval failed" in capsys.readouterr().out
    out = rendered_copy / "dist" / "mini"
    assert read_json(out / "eval-report.json")["blocking_failures"] == ["always_fails"]
    assert read_json(out / "render-report.json")["eval"]["passed"] is False


def test_no_generate_stops_when_takes_are_missing(tmp_path, capsys):
    assert render(story(tmp_path), "--no-generate") == 1
    err = capsys.readouterr().err
    assert err.startswith("immerscore render: generate: --no-generate:") and "missing takes" in err


def test_a_story_with_errors_does_not_render(tmp_path, capsys):
    folder = write_story(tmp_path, score("INCONNU: Bonjour."), CAST)
    assert render(folder) == 1
    err = capsys.readouterr().err
    assert "unknown cast name 'INCONNU'" in err and "render stopped: the story has 1 errors" in err
    assert not (tmp_path / "dist").exists()


def test_prune_removes_lock_entries_the_story_no_longer_uses(rendered_copy, capsys):
    folder = rendered_copy / "stories" / "mini"
    path = lock_path(rendered_copy, folder, "mini", "fake")
    assert rendered_copy / ".cache" in path.parents, "the fake lock is not the committed one"
    lock = Lock.load(path)
    lock.set_auto("line:0123456789abcdef", {"take": 1, "ref": "gone:1", "engine": "fake"})
    assert lock.save()
    assert render(folder, "--prune") == 0
    assert "--prune removed 1 lock entries: line:0123456789abcdef" in capsys.readouterr().out
    assert Lock.load(path).entry("line:0123456789abcdef") is None
    assert read_json(rendered_copy / "dist" / "mini" / "render-report.json")["pruned"] == ["line:0123456789abcdef"]


def test_review_page_lists_takes_picks_and_casting_candidates(tmp_path, capsys):
    folder = story(tmp_path)
    assert main(["--engine", "fake", "cast", str(folder), "BASTIEN", "--candidates", "2"]) == 0
    assert render(folder, "--takes", "2") == 0
    out = tmp_path / "dist" / "mini"
    page = (out / "review.html").read_text(encoding="utf-8")
    start = page.index('<script type="application/json" id="review-data">') + len(
        '<script type="application/json" id="review-data">'
    )
    data = json.loads(page[start : page.index("</script>", start)])
    assert "http://" not in page and "https://" not in page, "no external assets"
    assets = [asset for node in data["nodes"] for asset in node["assets"]]
    line = next(asset for asset in assets if asset["kind"] == "line")
    assert len(line["takes"]) == 2 and line["chosen_take"] in (1, 2) and line["chosen_by"] == "auto"
    assert [take["chosen"] for take in line["takes"]].count(True) == 1
    assert all((out / take["src"]).is_file() for take in line["takes"])
    command = f"uv run --project engine immerscore --engine fake pick {folder} {line['key']} 1"
    assert line["takes"][0]["command"] == command
    assert f'data-copy="{line["takes"][0]["command"]}"' in page
    group = next(group for group in data["casting"] if group["name"] == "BASTIEN")
    assert len(group["candidates"]) == 2 and all((out / item["src"]).is_file() for item in group["candidates"])
    assert data["evals"]["passed"] is True
    media = [item for node in data["nodes"] for item in node["media"]]
    assert {item["kind"] for item in media} == {"segment", "loop", "clip"}
    assert all((out / item["src"]).is_file() for item in media)
    assert "Copy" in page and "navigator.clipboard" in page


def test_rich_alone_is_a_complete_manifest(tmp_path):
    folder = story(tmp_path)
    assert render(folder, "--variant", "rich") == 0
    report = read_json(tmp_path / "dist" / "mini" / "render-report.json")
    assert {item["variant"] for item in report["encode"]["files"]} == {"rich"}
    manifest = read_manifest(tmp_path / "dist" / "mini" / "manifest.json")
    assert manifest["variants"] == ["rich"] and manifest["nodes"]["s"]["loop"]["rich"]["src"].endswith(".flac")
