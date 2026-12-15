"""Audio evals that read the mix (PRD 16.1): left and right, silence gaps and loop seam.

Small partitions are generated with the fake engine and mixed (see mix_helpers.py); the evals then
read the `StoryMix` and its mixer, as the render command passes them.
"""

from __future__ import annotations

import dataclasses

import numpy as np

from immerscore.audio import spatial
from immerscore.evals.report import AUDIO_EVALS, EvalContext, run_audio_evals
from immerscore.mix import mix_story

from .mix_helpers import render


class SwappedEars(spatial.SimpleSpatializer):
    """A spatializer with its ears swapped: every positioned sound is on the wrong side."""

    def render(self, mono, trajectory):
        return super().render(mono, trajectory)[:, ::-1].copy()


def mixed(tmp_path, body, after="END", spatializer=None):
    rendered = render(tmp_path, body, after)
    mix = mix_story(rendered.story, rendered.plan, rendered.lock, cache=rendered.cache, spatializer=spatializer)
    return mix, EvalContext(rendered.story, rendered.plan, rendered.lock, rendered.cache, mix=mix, mixer=mix.mixer)


def row(context, eval_id):
    spec = next(spec for spec in AUDIO_EVALS if spec.id == eval_id)
    return run_audio_evals(context, [spec]).rows[0]


SIDES = (
    "[SFX coup | pos=left-mid, en=x]\n[SFX coup | pos=right-near, en=x]\n[SFX coup | pos=front-mid, en=x]\n"
    "[SFX tronc | from=left-mid, to=right-mid, dur=3s, en=log]\n[AMBIENCE pluie | en=rain]\n\nIl pleut."
)


def test_registry_has_the_mix_rows_with_their_blocking_level():
    levels = {spec.id: spec.blocking for spec in AUDIO_EVALS}
    assert levels["left_right"] is True
    assert levels["silence_gaps"] is False and levels["loop_seam"] is False


def test_left_and_right_checks_every_positioned_one_shot(tmp_path):
    _, context = mixed(tmp_path, SIDES)
    result = row(context, "left_right")
    assert result.status == "pass", result.summary
    labels = [item.what for item in result.items]
    # left-mid, right-near, the start and the end of the moving log; front-mid and the ambience are not judged.
    assert len(labels) == 4 and all(item.value > 3.0 for item in result.items)
    assert any("s:cue:4" in label and "start" in label for label in labels)
    assert any("s:cue:4" in label and "end" in label for label in labels)
    assert not any("s:cue:3" in label or "s:cue:5" in label for label in labels)


def test_left_and_right_fails_when_the_ears_are_swapped(tmp_path):
    _, context = mixed(tmp_path, SIDES, spatializer=SwappedEars())
    result = row(context, "left_right")
    assert result.status == "fail" and len(result.failed_items) == 4


def test_without_a_mix_the_mix_rows_measure_nothing(tmp_path):
    context = EvalContext(None, type("Plan", (), {"lines": lambda self: []})(), None, None)
    assert {row(context, eval_id).status for eval_id in ("left_right", "silence_gaps", "loop_seam")} == {"skipped"}


def test_silence_gaps_ignore_pauses_and_report_long_holes(tmp_path):
    _, quiet = mixed(tmp_path / "pause", "Il pleut.\n\n[PAUSE 4s]\n\nTu attends.")
    result = row(quiet, "silence_gaps")
    assert result.status == "pass" and all(item.value < 1.0 for item in result.items)
    _, hole = mixed(tmp_path / "hole", "Il pleut.\n\n[SFX coup | at=+4s, wait, en=x]\n\nFini.")
    result = row(hole, "silence_gaps")
    rich = next(item for item in result.items if "(rich)" in item.what)
    assert result.status == "fail" and rich.passed is False and rich.value > 2.5
    report = run_audio_evals(hole, [spec for spec in AUDIO_EVALS if spec.id == "silence_gaps"])
    assert report.passed and [item.id for item in report.warnings] == ["silence_gaps"], "a warning, not blocking"


def test_loop_seam_reads_the_loops_of_the_mix(tmp_path):
    mix, context = mixed(tmp_path, "[AMBIENCE pluie | en=rain]\n\nIl pleut.", after="choice")
    result = row(context, "loop_seam")
    assert result.status == "pass" and [item.what for item in result.items] == ["s (rich)"]
    mix.loops["s"] = dataclasses.replace(mix.loops["s"], seam_db=6.0)
    assert row(context, "loop_seam").status == "fail"


def test_render_source_alone_is_what_the_scene_adds(tmp_path):
    """The left/right eval renders one source alone: it must match what the mix places in the bus."""
    mix, context = mixed(tmp_path, "[SFX coup | pos=left-mid, en=x]")
    scene = mix.scenes[("s", "rich")]
    source = scene.timeline.cues()[0]
    alone = context.mixer.render_source(source)
    assert alone.shape[1] == 2 and np.sum(alone[:, 0] ** 2) > np.sum(alone[:, 1] ** 2)
