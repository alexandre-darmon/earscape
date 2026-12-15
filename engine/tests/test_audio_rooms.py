"""Room presets and occlusion (PRD 13.5.4)."""

from __future__ import annotations

import numpy as np
import pytest

from immerscore.audio import rooms
from immerscore.audio.io import SR, gain_to_db, pad_to

WET_PRESETS = [name for name in rooms.PRESETS if name != "none"]


def _burst(seconds: float = 1.0, active: float = 0.3, channels: int = 2) -> np.ndarray:
    """Noise for `active` seconds, then silence."""
    audio = np.zeros((int(seconds * SR), channels), dtype=np.float32)
    audio[: int(active * SR)] = np.random.default_rng(0).standard_normal((int(active * SR), channels)) * 0.1
    return audio


def _energy(audio: np.ndarray) -> float:
    return float(np.sum(np.asarray(audio, dtype=np.float64) ** 2))


def _band_energy(audio: np.ndarray, low: float, high: float) -> float:
    spectrum = np.abs(np.fft.rfft(audio[:, 0])) ** 2
    freqs = np.fft.rfftfreq(audio.shape[0], 1 / SR)
    return float(spectrum[(freqs >= low) & (freqs < high)].sum())


def test_none_is_dry():
    audio = _burst()
    np.testing.assert_array_equal(rooms.apply_room(audio, "none"), audio)
    np.testing.assert_array_equal(rooms.apply_room(audio, "none", send_db=9.0), audio)
    assert rooms.tail_frames("none") == 0


@pytest.mark.parametrize("name", WET_PRESETS)
def test_presets_add_a_tail_that_rings_out(name):
    audio = _burst()
    out = rooms.apply_room(audio, name)
    assert out.shape == (audio.shape[0] + rooms.tail_frames(name), 2) and out.dtype == np.float32
    wet = out - pad_to(audio, out.shape[0])
    assert _energy(wet[audio.shape[0] :]) > 0, "the reverb must ring after the input stops"
    peak = np.abs(wet).max()
    assert np.abs(out[-int(0.01 * SR) :]).max() < peak * 1e-3, "the tail must end close to silence"
    np.testing.assert_allclose(out[: audio.shape[0]] - wet[: audio.shape[0]], audio, atol=1e-6)  # dry kept


def test_preset_character():
    def wet_ratio_db(name: str) -> float:
        audio = _burst()
        wet = rooms.apply_room(audio, name) - pad_to(audio, audio.shape[0] + rooms.tail_frames(name))
        return 10 * np.log10(_energy(wet) / _energy(audio))

    ratios = {name: wet_ratio_db(name) for name in WET_PRESETS}
    assert ratios["outdoor"] < ratios["room"] < ratios["hall"] < ratios["cave"]
    assert rooms.preset("cave").tail_s > rooms.preset("hall").tail_s > rooms.preset("room").tail_s


def test_send_db_scales_the_wet_signal_only():
    audio = _burst()
    frames = audio.shape[0] + rooms.tail_frames("hall")
    wet_0 = rooms.apply_room(audio, "hall") - pad_to(audio, frames)
    wet_6 = rooms.apply_room(audio, "hall", send_db=6.0) - pad_to(audio, frames)
    assert 10 * np.log10(_energy(wet_6) / _energy(wet_0)) == pytest.approx(6.0, abs=0.05)


def test_occlusion_filters_lowers_and_sends_more():
    audio = _burst(seconds=1.0, active=1.0, channels=1)
    muffled = rooms.occlude(audio)
    # -6 dB where the low-pass does not act, and the treble mostly gone.
    low = 10 * np.log10(_band_energy(muffled, 50, 300) / _band_energy(audio, 50, 300))
    high = 10 * np.log10(_band_energy(muffled, 5000, 15000) / _band_energy(audio, 5000, 15000))
    assert low == pytest.approx(-6.0, abs=0.3)
    assert high < -30.0
    # The reverb send of an occluded source is 50% stronger than for the same sound unoccluded.
    expected = rooms.apply_room(muffled, "room", send_db=2.0 + gain_to_db(1.5))
    np.testing.assert_allclose(rooms.apply_room(audio, "room", send_db=2.0, occluded=True), expected, atol=1e-6)


def test_occlusion_applies_without_a_room():
    audio = _burst(channels=1)
    np.testing.assert_allclose(rooms.apply_room(audio, "none", occluded=True), rooms.occlude(audio), atol=1e-7)


def test_unknown_preset():
    with pytest.raises(ValueError, match="unknown room preset 'garage'"):
        rooms.apply_room(_burst(), "garage")


def test_presets_match_the_partition_room_names():
    from immerscore.score.units import ROOMS

    assert set(rooms.PRESETS) == set(ROOMS)
