"""Audio evals run by render (PRD 16.1) and their reports: eval-report.json and eval-report.md."""

from __future__ import annotations

import json

import pytest

from immerscore.cache import AssetCache
from immerscore.evals import report as report_module
from immerscore.evals.report import (
    AUDIO_EVALS,
    AudioEval,
    EvalContext,
    EvalItem,
    run_audio_evals,
)
from immerscore.export.encode import EncodedFile
from immerscore.generate import generate_assets

from .generation_helpers import fake_plan, write_story


def encoded(name, kind="segment", node="s", variant="plain", ref=None, lufs=-16.0, peak=-1.5, clipped=0):
    return EncodedFile(name, kind, node, variant, ref, 2.0, 100, False, peak, lufs, peak - 0.1, clipped)


def context(files, clip_targets=None, plan=None, lock=None, cache=None):
    plan = plan or type("EmptyPlan", (), {"lines": lambda self: []})()
    return EvalContext(None, plan, lock, cache, files, clip_targets or {})


def row(report, eval_id):
    return next(item for item in report.rows if item.id == eval_id)


def test_registry_rows_are_unique_and_blocking_as_in_the_prd():
    ids = [spec.id for spec in AUDIO_EVALS]
    assert len(ids) == len(set(ids))
    assert ids == [
        "line_intelligibility",
        "line_duration",
        "mix_intelligibility",
        "loudness",
        "variant_match",
        "true_peak",
        "clipping",
        "talk_clip_loudness",
        "left_right",
        "silence_gaps",
        "loop_seam",
        "speaker_consistency",
    ]
    warnings = [spec.id for spec in AUDIO_EVALS if not spec.blocking]
    assert warnings == ["silence_gaps", "loop_seam", "speaker_consistency"]


def test_everything_in_range_passes():
    files = [
        encoded("s.plain.a.m4a", lufs=-16.2),
        encoded("s.rich.b.m4a", variant="rich", lufs=-15.9),
        encoded("s.loop.rich.c.flac", kind="loop", variant="rich", lufs=-24.0),
        encoded("t.thinking.rich.d.m4a", kind="clip", node="t", variant="rich", ref="t:thinking", lufs=-17.0),
    ]
    report = run_audio_evals(context(files, {("rich", "t:thinking"): -17.4}))
    assert report.passed
    assert row(report, "loudness").status == "pass" and len(row(report, "loudness").items) == 2
    assert row(report, "variant_match").worst == pytest.approx(0.3)
    assert len(row(report, "true_peak").items) == 4, "segments, loops and clips"
    assert row(report, "talk_clip_loudness").worst == pytest.approx(0.4)
    assert row(report, "line_intelligibility").status == "skipped"


@pytest.mark.parametrize(
    "files, failing",
    [
        ([encoded("a.m4a", lufs=-17.2)], "loudness"),
        ([encoded("a.m4a", lufs=None)], "loudness"),
        ([encoded("a.m4a", lufs=-16.4), encoded("b.m4a", variant="rich", lufs=-15.8)], "variant_match"),
        ([encoded("a.m4a", peak=-0.9)], "true_peak"),
        ([encoded("l.flac", kind="loop", variant="rich", lufs=-30.0, peak=-0.5)], "true_peak"),
        ([encoded("a.m4a", clipped=3)], "clipping"),
        ([encoded("c.m4a", kind="clip", ref="t:idle", lufs=-14.0)], "talk_clip_loudness"),
    ],
)
def test_each_threshold_fails_its_row(files, failing):
    report = run_audio_evals(context(files, {("plain", "t:idle"): -15.2}))
    assert not report.passed
    assert [item.id for item in report.blocking_failures] == [failing]
    assert row(report, failing).failed_items


def test_line_rows_read_the_generation_scores_and_list_flagged_lines(tmp_path):
    plan, registry, lock = fake_plan(write_story(tmp_path))
    generate_assets(plan, root=tmp_path, registry=registry, lock=lock, takes=1)
    cache = AssetCache(tmp_path)
    report = run_audio_evals(context([], plan=plan, lock=lock, cache=cache))
    lines = row(report, "line_intelligibility")
    assert lines.status == "pass" and len(lines.items) == len(plan.lines())
    assert row(report, "line_duration").status == "pass"
    # A bad take: CER 20% and every take fails, as generate.py records it.
    asset = plan.lines()[0]
    meta = cache.read_meta(asset.kind, asset.key)
    meta["takes"]["1"]["scores"] = {"cer": 0.2, "duration_ratio": 2.0}
    meta["flagged"] = True
    meta["flag_reasons"] = ["take 1: CER 20.0% above 8%"]
    cache.write_meta(asset.kind, asset.key, meta)
    report = run_audio_evals(context([], plan=plan, lock=lock, cache=cache))
    assert {item.id for item in report.blocking_failures} == {"line_intelligibility", "line_duration"}
    failed = row(report, "line_intelligibility").failed_items[0]
    assert failed.what.startswith(f"{asset.ref} ({asset.key}) take 1") and "flagged" in failed.detail
    assert row(report, "line_intelligibility").notes == [
        f"flagged {asset.ref} ({asset.key}): take 1: CER 20.0% above 8%"
    ]
    markdown = report.to_markdown()
    assert "## Flagged lines" in markdown and "20.0%" in markdown


def test_a_new_row_is_one_entry_in_the_list(monkeypatch):
    def long_holes(ctx):
        return [EvalItem("intro (rich)", 3.1, False, "longest gap")]

    extra = AudioEval("long_holes", "Long holes", False, "<= 2.5 s", "s", long_holes)
    monkeypatch.setattr(report_module, "AUDIO_EVALS", [*AUDIO_EVALS, extra])
    report = run_audio_evals(context([encoded("a.m4a")]))
    assert report.passed, "a warning row does not fail the render"
    assert [item.id for item in report.warnings] == ["long_holes"]
    assert report.summary()["warnings"] == ["long_holes"]
    assert "| Long holes | warning | <= 2.5 s | fail | 3.10 s | 1 |" in report.to_markdown()


def test_a_numpy_verdict_counts_like_a_python_one():
    """`gap <= 2.5` on a numpy value is a numpy bool, which is not `False`: the item must still fail the row."""
    import numpy as np

    def numpy_items(ctx):
        return [EvalItem("intro (rich)", np.float64(3.1), np.float64(3.1) <= 2.5)]

    report = run_audio_evals(context([]), [AudioEval("numpy", "Numpy", True, "-", "s", numpy_items)])
    assert row(report, "numpy").status == "fail" and not report.passed
    assert json.dumps(report.to_dict())


def test_a_crashing_eval_is_an_error_row():
    def broken(ctx):
        raise ZeroDivisionError("division by zero")

    report = run_audio_evals(context([]), [AudioEval("broken", "Broken", True, "-", "", broken)])
    assert row(report, "broken").status == "error" and not report.passed
    assert "division by zero" in row(report, "broken").summary


def test_reports_are_written(tmp_path):
    files = [encoded("a.m4a", peak=-0.5)]
    report = run_audio_evals(
        context(files),
        story_id="mini",
        version="0.1.0",
        title="Mini",
        rendered_at="2026-12-20T10:00:00Z",
        variants=["plain"],
    )
    json_path, md_path = report.write(tmp_path)
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["schema"] == "earscape.eval-report/1" and data["passed"] is False
    assert data["blocking_failures"] == ["true_peak"]
    true_peak = next(item for item in data["rows"] if item["id"] == "true_peak")
    assert true_peak["items"][0] == {"what": "a.m4a", "value": -0.5, "passed": False, "detail": ""}
    markdown = md_path.read_text(encoding="utf-8")
    assert markdown.startswith("# Eval report: Mini 0.1.0")
    assert "Result: **fail**" in markdown and "- `a.m4a`: -0.50 dBTP" in markdown
    assert "—" not in markdown, "no em dash in public text"
    assert any(line.startswith("eval: True peak: fail (blocking)") for line in report.lines())


def test_a_blocking_row_with_an_item_not_measured_is_not_a_pass():
    """PRD 6: blocking evals pass 100% on published renders. A clip that could not be measured is not a pass,
    even when the other clips of the row pass."""
    files = [
        encoded("a.m4a", "clip", "t", "plain", "t:reply:a", lufs=-20.0),
        encoded("b.m4a", "clip", "t", "plain", "t:reply:b", lufs=-20.0),
    ]
    spec = next(item for item in AUDIO_EVALS if item.id == "talk_clip_loudness")
    report = run_audio_evals(context(files, {("plain", "t:reply:a"): -20.0}), [spec])
    clips = row(report, "talk_clip_loudness")
    assert clips.status == "skipped" and clips.not_measured
    assert (
        clips.summary.startswith("1 measured, worst ") and "1 not measured: no target or silent clip" in clips.summary
    )
    assert not report.passed and [item.id for item in report.blocking_skipped] == ["talk_clip_loudness"]
    assert report.verdict() == "SKIPPED (talk_clip_loudness)"
    assert report.to_dict()["passed"] is False

    def half_measured(ctx):
        return [EvalItem("a", 0.1, True), EvalItem("b", None, None, "no engine")]

    warning = AudioEval("half", "Half", False, "-", "s", half_measured)
    assert run_audio_evals(context([]), [warning]).passed, "a warning row never blocks"
