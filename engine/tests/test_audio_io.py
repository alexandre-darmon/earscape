"""Audio file and helper functions (PRD 13.5: 48 kHz, 32-bit float, (frames, channels))."""

from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from immerscore.audio import io
from immerscore.audio.io import SR


def _sine(freq: float, seconds: float, rate: int = SR, amplitude: float = 0.5) -> np.ndarray:
    t = np.arange(int(round(seconds * rate))) / rate
    return (amplitude * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_write_and_read_round_trip_in_float(tmp_path):
    audio = np.random.default_rng(1).uniform(-0.9, 0.9, (4800, 2)).astype(np.float32)
    path = io.write_wav(tmp_path / "sub" / "take-1.wav", audio)
    info = sf.info(str(path))
    assert (info.samplerate, info.channels, info.subtype) == (SR, 2, "FLOAT")
    back = io.read_audio(path)
    assert back.dtype == np.float32 and back.shape == (4800, 2)
    np.testing.assert_array_equal(back, audio)


def test_read_resamples_to_48k(tmp_path):
    path = tmp_path / "in.wav"
    sf.write(str(path), _sine(1000.0, 1.0, rate=44_100), 44_100, subtype="PCM_16")
    audio = io.read_audio(path)
    assert audio.shape == (48_000, 1)
    spectrum = np.abs(np.fft.rfft(audio[:, 0] * np.hanning(audio.shape[0])))
    peak_hz = np.fft.rfftfreq(audio.shape[0], 1 / SR)[np.argmax(spectrum)]
    assert abs(peak_hz - 1000.0) <= 1.0


def test_read_keeps_the_first_two_channels(tmp_path):
    path = tmp_path / "quad.wav"
    data = np.zeros((480, 4), dtype=np.float32)
    data[:, 0], data[:, 1], data[:, 2] = 0.1, 0.2, 0.9
    sf.write(str(path), data, SR, subtype="FLOAT")
    audio = io.read_audio(path)
    assert audio.shape == (480, 2)
    assert np.allclose(audio[:, 0], 0.1) and np.allclose(audio[:, 1], 0.2)


def test_mono_and_stereo_conversions():
    stereo = np.stack([np.full(10, 0.2), np.full(10, 0.6)], axis=1)
    mono = io.to_mono(stereo)
    assert mono.shape == (10, 1) and np.allclose(mono, 0.4)
    back = io.to_stereo(mono)
    assert back.shape == (10, 2) and np.allclose(back, 0.4)
    assert io.to_stereo(stereo).shape == (10, 2)
    with pytest.raises(ValueError):
        io.as_frames(np.zeros((10, 3)))


def test_pad_to_pads_or_cuts_to_the_exact_length():
    audio = np.ones((100, 2), dtype=np.float32)
    padded = io.pad_to(audio, 150)
    assert padded.shape == (150, 2) and padded[:100].all() and not padded[100:].any()
    assert io.pad_to(audio, 40).shape == (40, 2)
    assert io.pad_to(audio, 0).shape == (0, 2)


def test_fades_are_raised_cosine():
    ones = np.ones((SR, 1), dtype=np.float32)
    faded = io.fade_in(ones, 0.1)[:, 0]
    n = int(0.1 * SR)
    assert faded[0] < 1e-6 and np.all(np.diff(faded[:n]) >= 0) and np.all(faded[n:] == 1.0)
    assert abs(faded[n // 2] - 0.5) < 1e-3
    # Raised cosine: the slope is zero at both ends of the fade.
    assert faded[1] - faded[0] < 1e-4 and faded[n - 1] - faded[n - 2] < 1e-4
    out = io.fade_out(ones, 0.1)[:, 0]
    np.testing.assert_allclose(out[::-1][:n], faded[:n], atol=1e-7)
    assert io.fade_in(np.ones((10, 2)), 5.0).shape == (10, 2)  # a fade longer than the signal is fine


def test_decibel_conversions():
    assert io.db_to_gain(-6.0) == pytest.approx(0.501187, rel=1e-5)
    assert io.gain_to_db(0.5) == pytest.approx(-6.0206, abs=1e-4)
    assert io.gain_to_db(0.0) == io.DB_FLOOR
    np.testing.assert_allclose(io.db_to_gain(np.array([0.0, -20.0])), [1.0, 0.1])


def test_trim_silence_keeps_a_margin():
    tone = _sine(440.0, 0.2)
    audio = np.concatenate([np.zeros(SR // 2), tone, np.zeros(SR // 2)]).astype(np.float32)
    trimmed = io.trim_silence(audio, threshold_db=-60.0, keep_ms=30.0)
    expected = tone.shape[0] + 2 * int(0.03 * SR)
    assert abs(trimmed.shape[0] - expected) <= 2
    assert io.trim_silence(np.zeros((SR, 2))).shape == (0, 2)


def test_iir_filter_keeps_digital_silence():
    from scipy.signal import butter

    audio = np.zeros((SR * 3, 1), dtype=np.float32)
    audio[:480] = 0.5
    out = io.iir_filter(butter(2, 1000, fs=SR, output="sos"), audio)
    assert out.dtype == np.float32 and out.shape == audio.shape
    assert np.abs(out[:2000]).max() > 0.1
    assert not out[SR:].any(), "the filter tail must end in exact zeros"
