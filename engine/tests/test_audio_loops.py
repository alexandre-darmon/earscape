"""Seamless loops, the loop seam score and continuous sources (PRD 13.5.5 and 16.1)."""

from __future__ import annotations

import numpy as np
import pytest
from scipy.signal import butter, sosfilt

from immerscore.audio import loops
from immerscore.audio.io import SR


def _rain(seconds: float, seed: int = 0) -> np.ndarray:
    noise = np.random.default_rng(seed).standard_normal((int(seconds * SR), 2))
    return (sosfilt(butter(2, 2500, fs=SR, output="sos"), noise, axis=0) * 0.1).astype(np.float32)


def _tone(seconds: float, freq: float = 221.37, amplitude: float = 0.3) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    return np.repeat((amplitude * np.sin(2 * np.pi * freq * t))[:, None], 2, axis=1).astype(np.float32)


def _max_step(audio: np.ndarray) -> float:
    return float(np.abs(np.diff(audio, axis=0)).max())


def test_loop_has_the_exact_length():
    render = _rain(23.0)
    loop = loops.make_seamless_loop(render)
    assert loop.shape == (20 * SR, 2) and loop.dtype == np.float32
    assert loops.make_seamless_loop(render, length_s=10.0, crossfade_s=1.5).shape == (10 * SR, 2)
    np.testing.assert_array_equal(loop[3 * SR :], render[3 * SR : 20 * SR])  # outside the crossfade: untouched


def test_loop_needs_enough_audio():
    with pytest.raises(ValueError, match="needs 23.00s of audio"):
        loops.make_seamless_loop(_rain(22.0))


def test_loop_point_is_continuous():
    render = _tone(23.0)
    loop = loops.make_seamless_loop(render)
    # Playing the loop twice: the last frame is followed by the first one.
    twice = np.concatenate([loop, loop])
    assert _max_step(twice) <= _max_step(render) * 1.01
    np.testing.assert_allclose(loop[0], render[20 * SR], atol=1e-3)


def test_equal_power_crossfade_keeps_the_level_of_uncorrelated_sound():
    render = _rain(23.0)
    loop = loops.make_seamless_loop(render)
    middle = slice(int(1.0 * SR), int(2.0 * SR))  # inside the crossfade
    level = 10 * np.log10(np.mean(loop[middle] ** 2) / np.mean(render[5 * SR : 15 * SR] ** 2))
    assert abs(level) < 1.0


def test_seam_score_separates_good_and_bad_loops():
    rain, tone = _rain(23.0), _tone(23.0)
    assert loops.loop_seam_score(loops.make_seamless_loop(rain)) < 1.0
    assert loops.loop_seam_score(loops.make_seamless_loop(tone)) < 1.0
    # A cut without crossfade: the tone jumps in phase (a click), the rain jumps in level.
    assert loops.loop_seam_score(tone[: 20 * SR]) > 10.0
    ramp = (rain * np.linspace(0.3, 1.0, rain.shape[0])[:, None]).astype(np.float32)
    assert loops.loop_seam_score(ramp[: 20 * SR]) > loops.SEAM_WARNING_DB
    assert loops.loop_seam_score(np.zeros((20 * SR, 2))) == 0.0


def test_extend_continuous_plays_a_short_asset_without_a_seam():
    rain = _rain(5.0)
    longer = loops.extend_continuous(rain, 30.0)
    assert longer.shape == (30 * SR, 2)
    assert _max_step(longer) <= _max_step(rain) * 1.2
    tone = _tone(5.0)
    extended = loops.extend_continuous(tone, 17.0)
    assert extended.shape == (17 * SR, 2)
    # An equal-power crossfade of a tone with itself can raise its level up to 3 dB, never click.
    assert _max_step(extended) <= _max_step(tone) * 1.5
    # Two repetitions: the wrap point is a junction between two copies, like the one in the middle.
    period = tone.shape[0] - int(min(loops.CROSSFADE_S, 5.0 / 4) * SR)
    assert loops.loop_seam_score(extended[: 2 * period]) < 1.0


def test_extend_continuous_cuts_a_long_asset():
    rain = _rain(30.0)
    np.testing.assert_array_equal(loops.extend_continuous(rain, 12.5), rain[: int(12.5 * SR)])
    assert loops.extend_continuous(np.zeros((0, 2), dtype=np.float32), 1.0).shape == (SR, 2)
