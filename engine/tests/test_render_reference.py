"""End to end: the reference story rendered with the fake engine (PRD 13.1, 16.1, 17.1).

The render is the session fixture `reference_render` (conftest.py): it generates every take, mixes,
encodes and evaluates both variants once, and the mix, eval and generation tests read the same render.
Every blocking eval passes and the manifest validates. That a second render generates and encodes
nothing is checked on a small story in test_render.py, which renders much faster.
"""

from __future__ import annotations

import json

from immerscore.export.manifest import read_manifest, referenced_files, validate_manifest


def test_reference_story_renders_with_every_blocking_eval_passing(reference_render):
    first, out, root = reference_render.result, reference_render.out, reference_render.root
    failures = [f"{row.id}: {row.summary}" for row in first.eval_report.blocking_failures]
    assert first.eval_report.passed, failures
    assert all(row.status == "pass" for row in first.eval_report.rows if row.blocking), first.eval_report.summary()
    assert first.exit_code == 0
    manifest = read_manifest(out / "manifest.json")
    validate_manifest(manifest, root)
    assert manifest["variants"] == ["plain", "rich"]
    assert all((out / name).is_file() for name in referenced_files(manifest))
    report = first.report
    assert report["takes_generated"] > 0 and report["engines"]["fake"]["failed"] == 0
    assert report["sizes"]["published_mb"] < 30, "PRD 17.1: under 30 MB"
    assert all(size < 2 for size in report["sizes"]["first_segment_mb"].values()), "PRD 17.1: first segment"
    folder = reference_render.folder
    assert sorted(path.relative_to(folder) for path in folder.rglob("*")) == reference_render.story_files
    saved = json.loads((out / "render-report.json").read_text(encoding="utf-8"))
    assert saved["eval"]["passed"] is True and saved["removed"] == []


def test_reference_story_measures_mix_intelligibility_on_every_scene(reference_render):
    rows = {row.id: row for row in reference_render.result.eval_report.rows}
    scenes = {item.what for item in rows["mix_intelligibility"].items}
    assert scenes == {node for node, _ in reference_render.mix.scenes}, "every scene, both variants"
    assert all(item.value == 0.0 for item in rows["mix_intelligibility"].items), "fake transcripts are the script"
    assert rows["speaker_consistency"].status == "skipped" and not rows["speaker_consistency"].blocking
    transcripts = list((reference_render.root / ".cache" / "immerscore" / "transcripts").glob("*.json"))
    assert len(transcripts) == len(reference_render.mix.scenes)
