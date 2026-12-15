"""Seamless loops and continuous sources (PRD 13.4.3 and 13.5.5).

A choice or talk loop is rendered 23 seconds long, then the last 3 seconds are crossfaded into the
first 3 (equal power), which gives exactly 20 seconds that repeat without a seam. The same trick
lets a short continuous asset (a 30-second rain) play for as long as a scene needs.
"""

from __future__ import annotations

import math

import numpy as np

from .io import SR, as_frames, seconds_to_frames

LOOP_S = 20.0
CROSSFADE_S = 3.0

# Loop seam score (PRD 16.1 "Loop seam"): above this many dB, the seam is reported as a warning.
SEAM_WARNING_DB = 3.0
SEAM_WINDOW_S = 0.05
SEAM_BANDS = 24
SEAM_LOW_HZ, SEAM_HIGH_HZ = 50.0, 16_000.0
SEAM_REFERENCE_POINTS = 16
SEAM_FLOOR_DB = -120.0
SEAM_RANGE_DB = 60.0  # bands more than 60 dB under the loudest band are not compared


def make_seamless_loop(audio: np.ndarray, length_s: float = LOOP_S, crossfade_s: float = CROSSFADE_S) -> np.ndarray:
    """Exactly `length_s` of audio that loops without a seam, from a render at least `length_s + crossfade_s` long.

    The audio that follows the loop length is faded out over the start of the loop while the start
    fades in (sine and cosine, equal power). The last frame of the loop is followed in the render by
    the frame that now opens the loop, so the loop point is continuous.
    """
    data = as_frames(audio).astype(np.float64)
    length, fade = seconds_to_frames(length_s), seconds_to_frames(crossfade_s)
    if length <= 0 or fade > length:
        raise ValueError(
            f"a loop needs a length above 0 and a crossfade no longer than it ({length_s}s, {crossfade_s}s)"
        )
    if data.shape[0] < length + fade:
        raise ValueError(
            f"a {length_s:g}s loop with a {crossfade_s:g}s crossfade needs {(length + fade) / SR:.2f}s of audio, "
            f"got {data.shape[0] / SR:.2f}s"
        )
    loop = data[:length].copy()
    if fade:
        t = (np.arange(fade) + 0.5) / fade
        fade_in, fade_out = np.sin(0.5 * np.pi * t)[:, None], np.cos(0.5 * np.pi * t)[:, None]
        loop[:fade] = data[:fade] * fade_in + data[length : length + fade] * fade_out
    return loop.astype(np.float32)


def extend_continuous(asset: np.ndarray, seconds: float, crossfade_s: float = CROSSFADE_S) -> np.ndarray:
    """Play a continuous asset (ambience, music, looped SFX) for exactly `seconds`, looping it seamlessly.

    A long enough asset is cut. A shorter one becomes a seamless loop (its end crossfaded into its
    start, the crossfade at most a quarter of its length) repeated as many times as needed.
    """
    data = as_frames(asset)
    target = seconds_to_frames(seconds)
    if data.shape[0] >= target or data.shape[0] == 0:
        return np.ascontiguousarray(data[:target]) if data.shape[0] else np.zeros((target, data.shape[1]), np.float32)
    fade = min(seconds_to_frames(crossfade_s), data.shape[0] // 4)
    loop = make_seamless_loop(data, (data.shape[0] - fade) / SR, fade / SR)
    repeats = math.ceil(target / loop.shape[0])
    return np.ascontiguousarray(np.tile(loop, (repeats, 1))[:target])


def _band_levels(segment: np.ndarray) -> np.ndarray:
    """Energy in dB of a Hann-windowed segment in log-spaced bands from 50 Hz to 16 kHz."""
    mono = segment.mean(axis=1)
    spectrum = np.abs(np.fft.rfft(mono * np.hanning(mono.shape[0]))) ** 2
    freqs = np.fft.rfftfreq(mono.shape[0], 1.0 / SR)
    edges = np.geomspace(SEAM_LOW_HZ, SEAM_HIGH_HZ, SEAM_BANDS + 1)
    band = np.digitize(freqs, edges) - 1
    inside = (band >= 0) & (band < SEAM_BANDS)
    energy = np.bincount(band[inside], weights=spectrum[inside], minlength=SEAM_BANDS)
    with np.errstate(divide="ignore"):
        return np.maximum(10.0 * np.log10(energy), SEAM_FLOOR_DB)


def _spectral_jump(data: np.ndarray, center: int) -> float:
    """Mean spectral difference in dB around a point: three adjacent 50 ms windows, before, across, after.

    The audio wraps around, so the point can be the loop point (frame 0). A click falls in the middle
    of the window across the point and shows as broadband energy; a change of level or timbre shows
    as a difference between the windows before and after.
    """
    width = seconds_to_frames(SEAM_WINDOW_S)
    half = width // 2

    def window(start: int) -> np.ndarray:
        return _band_levels(np.take(data, np.arange(start, start + width), axis=0, mode="wrap"))

    levels = np.stack([window(center - half - width), window(center - half), window(center + half)])
    # Bands far below the loudest one hold only window leakage, whose level is meaningless: clamp them.
    levels = np.maximum(levels, levels.max() - SEAM_RANGE_DB)
    before, across, after = levels
    return float((np.mean(np.abs(before - across)) + np.mean(np.abs(across - after))) / 2.0)


def loop_seam_score(loop: np.ndarray) -> float:
    """How much the loop point stands out, in dB (PRD 16.1 "Loop seam"). Lower is better.

    Definition: the spectral jump at the loop point (see `_spectral_jump`: 24 log-spaced bands from
    50 Hz to 16 kHz, 50 ms windows, mean absolute level difference) minus the median jump at 16 points
    spread inside the loop. About 0 means the seam changes the sound no more than the loop changes on
    its own; SEAM_WARNING_DB (3 dB) or more is reported. A loop shorter than 1 second scores 0.
    """
    data = as_frames(loop).astype(np.float64)
    if data.shape[0] < SR or not np.any(data):
        return 0.0
    seam = _spectral_jump(data, 0)
    points = np.linspace(0.1, 0.9, SEAM_REFERENCE_POINTS) * data.shape[0]
    reference = float(np.median([_spectral_jump(data, int(point)) for point in points]))
    return seam - reference
