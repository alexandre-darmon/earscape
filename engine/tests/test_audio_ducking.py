"""Ducking of the ambience and music beds under the dialogue (PRD 13.5.6)."""

from __future__ import annotations

import numpy as np
import pytest

from immerscore.audio import ducking
from immerscore.audio.io import SR, gain_to_db


def _voice(level_dbfs: float, seconds: float, seed: int = 0) -> np.ndarray:
    """Noise whose RMS is `level_dbfs`."""
    noise = np.random.default_rng(seed).standard_normal((int(seconds * SR), 1))
    return (noise / np.sqrt(np.mean(noise**2)) * 10 ** (level_dbfs / 20)).astype(np.float32)


def _dialogue(before: float = 1.0, speech: float = 1.0, after: float = 2.0) -> np.ndarray:
    silence = np.zeros((int(before * SR), 1), dtype=np.float32)
    rest = np.zeros((int(after * SR), 1), dtype=np.float32)
    return np.concatenate([silence, _voice(-20.0, speech), rest])


def test_voice_activity_threshold():
    assert not ducking.voice_activity(np.zeros((SR, 2))).any()
    assert ducking.voice_activity(_voice(-30.0, 1.0)).all()
    assert not ducking.voice_activity(_voice(-50.0, 1.0)).any()
    activity = ducking.voice_activity(_dialogue())
    assert activity.shape == (200,)  # 4 s in 20 ms windows
    assert not activity[:50].any() and activity[50:100].all() and not activity[100:].any()


def test_ducking_timing():
    dialogue = _dialogue(before=1.0, speech=1.0, after=2.0)
    gain_db = gain_to_db(ducking.ducking_gain(ducking.voice_activity(dialogue), dialogue.shape[0], -4.0))

    def at(seconds: float) -> float:
        return float(gain_db[int(seconds * SR)])

    assert at(0.99) == pytest.approx(0.0, abs=1e-6)  # nothing before the voice
    assert -4.0 < at(1.04) < -1.0  # attack in progress
    assert at(1.08) == pytest.approx(-4.0, abs=1e-3)  # full depth after the 80 ms attack
    assert at(1.9) == pytest.approx(-4.0, abs=1e-3)
    assert at(2.19) == pytest.approx(-4.0, abs=1e-3)  # hold: 200 ms after the voice stops
    assert at(2.2 + 0.25) == pytest.approx(-2.0, abs=0.1)  # half way through the 500 ms release
    assert at(2.72) == pytest.approx(0.0, abs=1e-6)  # back to 0 dB
    # The gain never steps: at most one 80 ms ramp of 4 dB.
    assert np.abs(np.diff(gain_db)).max() <= 4.0 / (0.08 * SR) * 1.01


@pytest.mark.parametrize(("depth", "expected"), [(ducking.AMBIENCE_DUCK_DB, -4.0), (ducking.MUSIC_DUCK_DB, -6.0)])
def test_duck_lowers_the_bed_while_the_voice_speaks(depth, expected):
    bed = np.full((4 * SR, 2), 0.1, dtype=np.float32)
    out = ducking.duck(bed, _dialogue(), depth)
    assert out.shape == bed.shape
    assert gain_to_db(out[int(1.5 * SR), 0] / 0.1) == pytest.approx(expected, abs=1e-3)
    assert out[int(0.5 * SR), 0] == pytest.approx(0.1)
    assert out[-1, 1] == pytest.approx(0.1)


def test_duck_without_voice_or_with_a_shorter_dialogue():
    bed = np.full((3 * SR, 2), 0.1, dtype=np.float32)
    np.testing.assert_allclose(ducking.duck(bed, np.zeros((SR, 1)), -6.0), bed)
    short = _voice(-20.0, 0.5)
    out = ducking.duck(bed, short, -6.0)
    assert out.shape == bed.shape and out[int(0.3 * SR), 0] < 0.06 and out[-1, 0] == pytest.approx(0.1)
