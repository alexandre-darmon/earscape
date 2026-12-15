"""The `fake` engine: deterministic placeholder audio for every audio kind, without any model.

It lets CI and development run the whole pipeline. The same request and seed always give the same
samples. Spoken lines last about 14 characters per second, the rate the duration eval expects (PRD 16.1).

It also has the `stt` kind: `transcribe()` returns the script it is given, so the CER of every fake
take is 0 and CI tests the scoring path without a transcription model. Its preset voices are
`fake-1` to `fake-4`, so `immerscore cast` works without a model.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from ..audio.io import SR, as_frames
from .base import AUDIO_KINDS, EngineError, Request

CHARS_PER_SECOND = 14.0
MIN_SECONDS = 0.3
DEFAULT_SECONDS = {"sfx": 2.0, "ambience": 30.0, "music": 30.0, "sing": 8.0}
PEAK = 0.5  # about -6 dBFS, so later gain stages have headroom
VOICES = ("fake-1", "fake-2", "fake-3", "fake-4")
KINDS = (*AUDIO_KINDS, "stt")


class FakeEngine:
    id = "fake"
    version = "1"
    model = "fake"
    license = "CC0-1.0"
    loads_model = False  # no RAM guard: nothing is loaded
    needs_prompt_en = False  # the description in the story language is enough

    def __init__(self, kind: str = "tts", options: Mapping[str, Any] | None = None):
        if kind not in KINDS:
            raise EngineError(f"the fake engine has no '{kind}' kind (it makes {', '.join(KINDS)})")
        self.kind = kind
        self.loaded = False

    def voices(self, lang: str) -> list[str]:
        return list(VOICES)

    def transcribe(self, audio: Any, lang: str, reference: str | None = None) -> str:
        """Return the script: fake takes say exactly what is written."""
        return reference or ""

    def available(self) -> tuple[bool, str]:
        return True, "built in"

    def load(self) -> None:
        self.loaded = True

    def unload(self) -> None:
        self.loaded = False

    def generate(self, request: Request, seed: int) -> np.ndarray:
        kind = request.kind or self.kind
        if kind not in AUDIO_KINDS:
            raise EngineError(f"the fake engine cannot generate '{kind}' (use transcribe() for stt)")
        rng = np.random.default_rng(seed)
        seconds = self.duration(request)
        frames = max(1, int(round(seconds * SR)))
        if kind == "tts":
            audio = _speech(rng, frames)
        elif kind == "music":
            audio = _tone(rng, frames)
        elif kind == "sing":
            audio = _hum(rng, frames)
        elif request.params.get("cue") == "AMBIENCE":
            audio = _ambience(rng, frames)
        elif request.params.get("loop"):
            audio = _steady(rng, frames)
        else:
            audio = _effect(rng, frames)
        return as_frames(_normalize(audio))

    def duration(self, request: Request) -> float:
        """The requested duration, else about 14 characters per second for speech, else a default per kind."""
        if request.duration is not None and request.duration > 0:
            return float(request.duration)
        if request.kind == "tts":
            return max(MIN_SECONDS, len((request.text or "").strip()) / CHARS_PER_SECOND)
        if request.kind == "sfx" and request.params.get("cue") == "AMBIENCE":
            return DEFAULT_SECONDS["ambience"]
        return DEFAULT_SECONDS.get(request.kind, DEFAULT_SECONDS["sfx"])


def _band_noise(rng: np.random.Generator, frames: int, low: float, high: float, channels: int = 1) -> np.ndarray:
    """White noise filtered to a frequency band in the spectral domain.

    The FFT runs on a length with small prime factors (then the result is cut), because an FFT of an
    arbitrary length, such as a line of 7.93 s, can be a hundred times slower.
    """
    from scipy.fft import irfft, next_fast_len, rfft

    size = next_fast_len(frames, real=True)
    noise = rng.standard_normal((size, channels))
    spectrum = rfft(noise, axis=0)
    freqs = np.fft.rfftfreq(size, 1.0 / SR)
    mask = ((freqs >= low) & (freqs <= high)).astype(np.float64)
    return irfft(spectrum * mask[:, None], n=size, axis=0)[:frames]


def _speech(rng: np.random.Generator, frames: int) -> np.ndarray:
    """Noise in the voice band, modulated at a syllable rate of about 4.5 per second."""
    t = np.arange(frames) / SR
    rate = 4.5 + rng.uniform(-0.5, 0.5)
    phase = rng.uniform(0, 2 * np.pi)
    envelope = 0.5 * (1 - np.cos(2 * np.pi * rate * t + phase))
    return _band_noise(rng, frames, 250.0, 3500.0)[:, 0] * envelope * _fades(frames, 0.02)


def _effect(rng: np.random.Generator, frames: int) -> np.ndarray:
    """A noise burst that decays, like a knock or a splash."""
    t = np.arange(frames) / SR
    decay = np.exp(-t * rng.uniform(2.0, 5.0) / max(t[-1], 1e-3))
    return _band_noise(rng, frames, 80.0, 6000.0)[:, 0] * decay * _fades(frames, 0.005)


def _steady(rng: np.random.Generator, frames: int) -> np.ndarray:
    """Mono noise without decay, like a river: a looped SFX is a continuous point source."""
    return _band_noise(rng, frames, 60.0, 4000.0)[:, 0] * _fades(frames, 0.3)


def _ambience(rng: np.random.Generator, frames: int) -> np.ndarray:
    """Stereo low-passed noise, like rain or wind."""
    return _band_noise(rng, frames, 40.0, 2500.0, channels=2) * _fades(frames, 0.5)[:, None]


def _tone(rng: np.random.Generator, frames: int) -> np.ndarray:
    """A low stereo tone with a slow tremolo, like a drone."""
    t = np.arange(frames) / SR
    freq = 110.0 * 2 ** (rng.integers(0, 12) / 12)
    tremolo = 0.8 + 0.2 * np.sin(2 * np.pi * 0.25 * t)
    left = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * 2 * freq * t)
    right = np.sin(2 * np.pi * freq * 1.003 * t) + 0.3 * np.sin(2 * np.pi * 2 * freq * t)
    return np.stack([left, right], axis=1) * (tremolo * _fades(frames, 0.5))[:, None]


def _hum(rng: np.random.Generator, frames: int) -> np.ndarray:
    """A hummed tone with vibrato and a few harmonics."""
    t = np.arange(frames) / SR
    freq = 220.0 * 2 ** (rng.integers(0, 7) / 12)
    vibrato = 1 + 0.01 * np.sin(2 * np.pi * 5.0 * t)
    phase = 2 * np.pi * np.cumsum(freq * vibrato) / SR
    voice = np.sin(phase) + 0.4 * np.sin(2 * phase) + 0.15 * np.sin(3 * phase)
    return voice * _fades(frames, 0.3)


def _fades(frames: int, seconds: float) -> np.ndarray:
    """Linear fade in and out, so placeholders never click."""
    length = min(frames // 2, int(seconds * SR))
    envelope = np.ones(frames)
    if length > 0:
        ramp = np.linspace(0.0, 1.0, length)
        envelope[:length] = ramp
        envelope[-length:] = ramp[::-1]
    return envelope


def _normalize(audio: np.ndarray) -> np.ndarray:
    peak = float(np.max(np.abs(audio))) if audio.size else 0.0
    if peak == 0.0:
        return audio.astype(np.float32)
    return (audio * (PEAK / peak)).astype(np.float32)
