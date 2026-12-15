"""Loudness measurement, asset normalization and the master chain (PRD 13.5.1 and 13.5.7)."""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.signal import butter, sosfilt

from immerscore.audio import master as m
from immerscore.audio.io import SR


def _rng(seed: int = 0) -> np.random.Generator:
    return np.random.default_rng(seed)


def _noise(seconds: float, level: float = 0.05, seed: int = 0) -> np.ndarray:
    return (_rng(seed).standard_normal((int(seconds * SR), 2)) * level).astype(np.float32)


def _speech_like(seconds: float, seed: int = 0) -> np.ndarray:
    """Voice-band noise with a syllable envelope and pauses, plus some digital silence."""
    rng = _rng(seed)
    n = int(seconds * SR)
    t = np.arange(n) / SR
    voice = sosfilt(butter(4, [250, 3500], btype="bandpass", fs=SR, output="sos"), rng.standard_normal(n))
    envelope = 0.5 * (1 - np.cos(2 * np.pi * 4.5 * t)) * (np.sin(2 * np.pi * 0.3 * t) > -0.3)
    mono = voice * envelope * 0.3
    return np.stack([mono, 0.8 * mono], axis=1).astype(np.float32)


def _with_transients(audio: np.ndarray, seed: int = 0) -> np.ndarray:
    """Add loud, short bursts every 2 seconds (door slams), which the limiter must catch."""
    rng = _rng(seed)
    out = audio.copy()
    length = int(0.05 * SR)
    decay = np.exp(-np.arange(length) / 800.0)[:, None]
    for start in range(SR, out.shape[0] - length, 2 * SR):
        out[start : start + length] += (rng.standard_normal((length, 2)) * decay * 1.5).astype(np.float32)
    return out


def _sine(freq: float, seconds: float, amplitude: float, channels: int = 1) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    mono = amplitude * np.sin(2 * np.pi * freq * t)
    return np.repeat(mono[:, None], channels, axis=1).astype(np.float32)


# --- Measurement --------------------------------------------------------------------------------


def test_integrated_lufs_of_a_reference_sine():
    # BS.1770: a 997 Hz sine at 0 dBFS in one channel reads -3.01 LUFS, so -20 dBFS reads -23.01.
    assert m.integrated_lufs(_sine(997.0, 5.0, 0.1)) == pytest.approx(-23.01, abs=0.1)


def test_integrated_lufs_of_silent_and_short_input():
    assert m.integrated_lufs(np.zeros((SR, 2))) == -math.inf
    assert m.integrated_lufs(np.zeros((0, 2))) == -math.inf
    long = m.integrated_lufs(_sine(997.0, 5.0, 0.1))
    short = m.integrated_lufs(_sine(997.0, 0.1, 0.1))  # shorter than one 400 ms block: repeated
    assert short == pytest.approx(long, abs=0.3)


def test_max_short_term_lufs_finds_the_loudest_three_seconds():
    quiet, loud = _noise(10.0, 0.01, seed=1), _noise(3.0, 0.1, seed=2)
    audio = np.concatenate([quiet, loud, quiet])
    assert m.max_short_term_lufs(audio) == pytest.approx(m.integrated_lufs(loud), abs=0.5)
    assert m.max_short_term_lufs(audio) > m.max_short_term_lufs(quiet) + 15
    assert m.max_short_term_lufs(np.zeros((SR, 2))) == -math.inf
    assert math.isfinite(m.max_short_term_lufs(_noise(1.5)))  # shorter than 3 s: one window


def test_true_peak_catches_peaks_between_samples():
    # A sine at a quarter of the sample rate, phase 45 degrees: every sample is at +/-0.707,
    # but the waveform reaches 1.0 between samples.
    n = np.arange(SR)
    audio = np.sin(2 * np.pi * n / 4 + np.pi / 4)[:, None].astype(np.float32)
    assert m.sample_peak_dbfs(audio) == pytest.approx(-3.01, abs=0.05)
    assert m.true_peak_dbtp(audio) > -0.5


# --- Normalization ------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["line", "sing", "ambience", "music", "LINE", "tts"])
def test_lines_sing_beds_go_to_minus_20_lufs_integrated(kind):
    out = m.normalize_asset(_speech_like(6.0), kind)
    assert m.integrated_lufs(out) == pytest.approx(-20.0, abs=0.05)


def test_short_sfx_goes_to_a_peak_of_minus_6_dbfs():
    out = m.normalize_asset(_noise(0.5, 0.01), "sfx")
    assert m.sample_peak_dbfs(out) == pytest.approx(-6.0, abs=1e-3)


def test_longer_sfx_goes_to_minus_20_lufs_short_term_maximum():
    burst = np.concatenate([_noise(1.0, 0.2), _noise(4.0, 0.01)])
    out = m.normalize_asset(burst, "sfx")
    assert m.max_short_term_lufs(out) == pytest.approx(-20.0, abs=0.05)
    assert m.integrated_lufs(out) != pytest.approx(-20.0, abs=0.5)


def test_looped_sfx_is_normalized_like_an_ambience():
    out = m.normalize_asset(_noise(0.8, 0.3), "sfx", is_loop=True)
    assert m.integrated_lufs(out) == pytest.approx(-20.0, abs=0.05)


def test_normalize_asset_edge_cases():
    silent = np.zeros((SR, 2), dtype=np.float32)
    np.testing.assert_array_equal(m.normalize_asset(silent, "line"), silent)
    np.testing.assert_array_equal(m.normalize_asset(silent[:100], "sfx"), silent[:100])
    with pytest.raises(ValueError, match="unknown asset kind"):
        m.normalize_asset(silent, "pause")


# --- Master -------------------------------------------------------------------------------------

SIGNALS = {
    "noise": lambda: _noise(15.0, 0.05),
    "speech": lambda: _speech_like(15.0),
    "speech_with_slams": lambda: _with_transients(_speech_like(15.0, seed=3)),
    "loud_noise": lambda: _noise(10.0, 0.9, seed=4),
    "quiet_speech": lambda: _speech_like(10.0, seed=5) * 0.003,
}


@pytest.mark.parametrize("name", sorted(SIGNALS))
def test_master_lands_at_minus_16_lufs_under_the_true_peak_ceiling(name):
    out, report = m.master(SIGNALS[name]())
    assert out.dtype == np.float32 and out.shape[1] == 2
    assert m.integrated_lufs(out) == pytest.approx(-16.0, abs=0.5)
    assert m.true_peak_dbtp(out) <= -1.0
    assert np.max(np.abs(out)) < 1.0, "no sample may reach full scale"
    assert report.lufs_after == pytest.approx(m.integrated_lufs(out), abs=1e-6)
    assert report.true_peak_dbtp == pytest.approx(m.true_peak_dbtp(out), abs=1e-6)
    assert report.true_peak_dbtp <= -1.0


def test_limiter_engages_on_transients_without_steps():
    audio = _with_transients(_speech_like(15.0, seed=3))
    _, report = m.master(audio)
    assert report.max_gain_reduction_db > 3.0
    # The limiter's gain moves over at least the 5 ms look-ahead: no step that would click.
    compressed = m.compress(m.highpass(audio))
    gain = m.limiter_gain_db(m.frame_peaks(compressed) * 10 ** (report.gain_db / 20))
    lookahead = int(m.LIMITER_LOOKAHEAD_S * SR)
    assert np.max(np.abs(np.diff(gain))) <= -gain.min() / lookahead * 1.01


def test_fixed_gain_is_reused_for_a_loop():
    bed = _noise(20.0, 0.02, seed=6)
    scene = bed + _speech_like(20.0, seed=7)
    _, scene_report = m.master(scene)
    loop, loop_report = m.master(bed[: 12 * SR], fixed_gain_db=scene_report.gain_db)
    assert loop_report.gain_db == scene_report.gain_db
    expected = m.integrated_lufs(m.compress(m.highpass(bed[: 12 * SR]))) + scene_report.gain_db
    assert loop_report.lufs_after == pytest.approx(expected, abs=0.05)
    assert loop_report.lufs_after < -16.0  # the bed alone is quieter than the scene, as it should be
    assert m.true_peak_dbtp(loop) <= -1.0


def test_ceiling_is_a_parameter():
    out, report = m.master(_with_transients(_speech_like(20.0)), ceiling_dbtp=-3.0)
    assert m.true_peak_dbtp(out) <= -3.0 and report.true_peak_dbtp <= -3.0


def test_master_of_silence_is_defined():
    out, report = m.master(np.zeros((2 * SR, 2), dtype=np.float32))
    assert np.all(np.isfinite(out)) and np.max(np.abs(out)) < 1e-6
    data = report.to_dict()
    assert data["gain_db"] == 0.0 and data["lufs_before"] is None and data["lufs_after"] is None


def test_report_to_dict_rounds_values():
    report = m.MasterReport(1.23456, -20.0, -16.04321, -1.2, 0.0)
    assert report.to_dict() == {
        "gain_db": 1.235,
        "lufs_before": -20.0,
        "lufs_after": -16.043,
        "true_peak_dbtp": -1.2,
        "max_gain_reduction_db": 0.0,
    }
