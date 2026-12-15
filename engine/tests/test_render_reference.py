"""End to end: render the reference story with the fake engine, twice (PRD 13.1, 16.1, 17.1).

The first render generates every take, mixes, encodes and evaluates both variants: every blocking
eval passes and the manifest validates. The second render generates nothing: every take is a cache
hit and every encoded file is reused.
"""

from __future__ import annotations

import json
import shutil

import pytest

from immerscore.export.manifest import read_manifest, referenced_files, validate_manifest
from immerscore.render import RenderOptions, render_story

from .generation_helpers import copy_reference

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def test_reference_story_renders_and_renders_again_from_the_cache(tmp_path):
    folder = copy_reference(tmp_path)
    before = sorted(path.relative_to(folder) for path in folder.rglob("*"))
    options = RenderOptions(forced="fake")
    said: list[str] = []

    first = render_story(folder, options, say=said.append)
    out = tmp_path / "dist" / "ep00-la-crue"
    failures = [f"{row.id}: {row.summary}" for row in first.eval_report.blocking_failures]
    assert first.eval_report.passed, failures
    assert all(row.status == "pass" for row in first.eval_report.rows if row.blocking), first.eval_report.summary()
    manifest = read_manifest(out / "manifest.json")
    validate_manifest(manifest, tmp_path)
    assert manifest["variants"] == ["plain", "rich"]
    assert all((out / name).is_file() for name in referenced_files(manifest))
    report = first.report
    assert report["takes_generated"] > 0 and report["engines"]["fake"]["failed"] == 0
    assert report["sizes"]["published_mb"] < 30, "PRD 17.1: under 30 MB"
    assert all(size < 2 for size in report["sizes"]["first_segment_mb"].values()), "PRD 17.1: first segment"
    assert sorted(path.relative_to(folder) for path in folder.rglob("*")) == before

    second = render_story(folder, options, say=said.append)
    again = second.report
    assert again["takes_generated"] == 0
    assert again["engines"]["fake"]["generated"] == 0 and again["engines"]["fake"]["cached"] > 0
    assert again["encode"]["new"] == 0
    assert second.eval_report.passed
    assert read_manifest(out / "manifest.json")["nodes"] == manifest["nodes"]
    saved = json.loads((out / "render-report.json").read_text(encoding="utf-8"))
    assert saved["takes_generated"] == 0 and saved["removed"] == []
