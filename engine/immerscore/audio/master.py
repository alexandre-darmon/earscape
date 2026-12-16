"""Loudness measurement, asset normalization and the master chain (PRD 13.5.1 and 13.5.7).

Measurements follow ITU-R BS.1770: integrated loudness with pyloudnorm, short-term loudness over
3-second windows, and true peak with 4x oversampling. The master chain is: high-pass at 30 Hz,
gentle compressor, loudness normalization to -16 LUFS, true-peak limiter at -1.0 dBTP, then a new
measurement. Loops reuse the gain of their scene (`fixed_gain_db`) so their level matches it.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
from scipy.ndimage import maximum_filter1d, uniform_filter1d
from scipy.signal import butter, resample_poly, sosfilt

from .io import SR, as_frames, db_to_gain, gain_to_db, guard_denormals, iir_filter

# PRD 13.5.1 step 1: level of every generated asset before the mix.
ASSET_LUFS = -20.0
SHORT_SFX_PEAK_DBFS = -6.0
SHORT_SFX_SECONDS = 1.0

# PRD 13.5.7.
MASTER_LUFS = -16.0
CEILING_DBTP = -1.0
HIGHPASS_HZ = 30.0
COMPRESSOR = {"threshold_db": -20.0, "ratio": 2.0, "attack_ms": 10.0, "release_ms": 150.0}

# Limiter settings. The look-ahead lets the gain reach its value before a peak arrives, and the
# release brings it back smoothly, so the limiter never clicks.
LIMITER_LOOKAHEAD_S = 0.005
LIMITER_RELEASE_S = 0.1
LIMITER_MARGIN_DB = 0.1  # aim slightly under the ceiling: gain changes between samples can add a little
LOUDNESS_TOLERANCE_LU = 0.1
MAX_LOUDNESS_PASSES = 4

OVERSAMPLE = 4
BLOCK_S = 0.4  # BS.1770 gating block
SHORT_TERM_S = 3.0
SHORT_TERM_HOP_S = 0.1

# Kinds accepted by normalize_asset, with the rule that applies to each.
SPEECH_KINDS = {"line", "tts", "speech", "reply", "clip", "sing"}
BED_KINDS = {"ambience", "music"}
SFX_KINDS = {"sfx"}


@dataclass(frozen=True)
class MasterReport:
    """What the master did to one segment or loop. Gains and levels in dB, LUFS or dBTP."""

    gain_db: float
    lufs_before: float
    lufs_after: float
    true_peak_dbtp: float
    max_gain_reduction_db: float

    def to_dict(self) -> dict:
        """Values rounded for reports. A silent measurement (-inf) becomes None, which JSON can hold."""
        return {key: (round(value, 3) if math.isfinite(value) else None) for key, value in asdict(self).items()}


# --- Measurement -------------------------------------------------------------------------------


def integrated_lufs(audio: np.ndarray) -> float:
    """Integrated loudness (BS.1770, gated) in LUFS, measured with pyloudnorm.

    Defined edge cases: an empty or silent signal returns -inf. A signal shorter than one 400 ms
    gating block is repeated until it fills a block, so a short filler is measured at the level it
    plays at instead of being diluted by padding.
    """
    import pyloudnorm

    data = as_frames(audio).astype(np.float64)
    if data.shape[0] == 0 or not np.any(data):
        return -math.inf
    block = int(round(BLOCK_S * SR))
    if data.shape[0] <= block:
        repeats = block // data.shape[0] + 1
        data = np.tile(data, (repeats, 1))
    value = float(pyloudnorm.Meter(SR).integrated_loudness(guard_denormals(data)))
    return value if math.isfinite(value) else -math.inf


def _k_weighted(data: np.ndarray) -> np.ndarray:
    """Apply the two BS.1770 K-weighting stages (coefficients given by the standard at 48 kHz)."""
    shelf_b = [1.53512485958697, -2.69169618940638, 1.19839281085285]
    shelf_a = [1.0, -1.69065929318241, 0.73248077421585]
    high_b = [1.0, -2.0, 1.0]
    high_a = [1.0, -1.99004745483398, 0.99007225036621]
    sos = np.array([shelf_b + shelf_a, high_b + high_a])
    return sosfilt(sos, guard_denormals(data), axis=0)


def short_term_lufs(audio: np.ndarray) -> np.ndarray:
    """Short-term loudness (3 s windows, every 100 ms) in LUFS.

    A signal shorter than 3 s is measured as one window. Silence returns -inf.
    """
    data = as_frames(audio).astype(np.float64)
    if data.shape[0] == 0 or not np.any(data):
        return np.array([-math.inf])
    power = _k_weighted(data) ** 2
    window = int(round(SHORT_TERM_S * SR))
    if data.shape[0] <= window:
        mean_square = power.mean(axis=0)[None, :]
    else:
        hop = int(round(SHORT_TERM_HOP_S * SR))
        cumulative = np.concatenate([np.zeros((1, power.shape[1])), np.cumsum(power, axis=0)])
        starts = np.arange(0, data.shape[0] - window + 1, hop)
        mean_square = (cumulative[starts + window] - cumulative[starts]) / window
    total = np.maximum(mean_square.sum(axis=1), 0.0)
    with np.errstate(divide="ignore"):
        return -0.691 + 10.0 * np.log10(total)


def max_short_term_lufs(audio: np.ndarray) -> float:
    """Highest short-term loudness (3 s windows) in LUFS. Silence returns -inf."""
    value = float(np.max(short_term_lufs(audio)))
    return value if math.isfinite(value) else -math.inf


def frame_peaks(audio: np.ndarray) -> np.ndarray:
    """True peak per frame (linear): the highest absolute value of the 4x oversampled signal near each frame.

    The interpolated values between frames n-1 and n count for both frames, because a gain applied to
    either of them changes them. The signal is processed in chunks so a 90 s scene needs little memory.
    """
    data = as_frames(audio)
    frames = data.shape[0]
    peaks = np.zeros(frames)
    chunk, pad = 1 << 18, 32  # pad > the half length of resample_poly's filter (10 input frames at 4x)
    for start in range(0, frames, chunk):
        stop = min(frames, start + chunk)
        lo, hi = max(0, start - pad), min(frames, stop + pad)
        over = resample_poly(data[lo:hi], OVERSAMPLE, 1, axis=0)
        # Element-wise maxima are much faster in numpy than max() along a short axis.
        magnitude = np.abs(over[:, 0])
        for channel in range(1, over.shape[1]):
            np.maximum(magnitude, np.abs(over[:, channel]), out=magnitude)
        phases = magnitude.reshape(hi - lo, OVERSAMPLE)
        per_frame = np.maximum(np.maximum(phases[:, 0], phases[:, 1]), np.maximum(phases[:, 2], phases[:, 3]))
        peaks[start:stop] = per_frame[start - lo : stop - lo]
    if frames > 1:
        peaks[1:] = np.maximum(peaks[1:], peaks[:-1])
    return peaks


def true_peak_dbtp(audio: np.ndarray) -> float:
    """True peak in dBTP: the highest absolute value of the signal oversampled 4 times (BS.1770)."""
    peaks = frame_peaks(audio)
    return gain_to_db(float(peaks.max())) if peaks.size else gain_to_db(0.0)


def sample_peak_dbfs(audio: np.ndarray) -> float:
    """Highest absolute sample value in dBFS."""
    data = as_frames(audio)
    return gain_to_db(float(np.max(np.abs(data)))) if data.shape[0] else gain_to_db(0.0)


# --- Normalization (PRD 13.5.1 step 1) ----------------------------------------------------------


def apply_gain_db(audio: np.ndarray, gain_db: float) -> np.ndarray:
    """Scale a signal by a gain in dB."""
    return (as_frames(audio).astype(np.float64) * db_to_gain(gain_db)).astype(np.float32)


def normalize_lufs(audio: np.ndarray, target_lufs: float = ASSET_LUFS, *, short_term: bool = False) -> np.ndarray:
    """Scale to an integrated loudness (or, with `short_term`, a maximum short-term loudness).

    Silent audio is returned unchanged.
    """
    measured = max_short_term_lufs(audio) if short_term else integrated_lufs(audio)
    if not math.isfinite(measured):
        return as_frames(audio).copy()
    return apply_gain_db(audio, target_lufs - measured)


def normalize_peak(audio: np.ndarray, target_dbfs: float = SHORT_SFX_PEAK_DBFS) -> np.ndarray:
    """Scale so the highest sample sits at `target_dbfs`. Silent audio is returned unchanged."""
    data = as_frames(audio)
    peak = float(np.max(np.abs(data))) if data.shape[0] else 0.0
    if peak == 0.0:
        return data.copy()
    return apply_gain_db(data, target_dbfs - gain_to_db(peak))


def normalize_asset(audio: np.ndarray, kind: str, is_loop: bool = False) -> np.ndarray:
    """Bring a generated asset to its reference level before the mix (PRD 13.5.1 step 1).

    - spoken lines, talk clips and sung cues: -20 LUFS integrated;
    - ambiences and music: -20 LUFS integrated;
    - SFX with `loop` (continuous): -20 LUFS integrated, like an ambience;
    - one-shot SFX shorter than 1 s: sample peak at -6 dBFS;
    - longer one-shot SFX: -20 LUFS short-term maximum.

    `kind` is case-insensitive: line (or tts, speech, reply, clip), sing, ambience, music, sfx.
    """
    name = kind.lower()
    if name in SPEECH_KINDS or name in BED_KINDS:
        return normalize_lufs(audio, ASSET_LUFS)
    if name in SFX_KINDS:
        if is_loop:
            return normalize_lufs(audio, ASSET_LUFS)
        if as_frames(audio).shape[0] < SHORT_SFX_SECONDS * SR:
            return normalize_peak(audio, SHORT_SFX_PEAK_DBFS)
        return normalize_lufs(audio, ASSET_LUFS, short_term=True)
    raise ValueError(f"unknown asset kind '{kind}' (expected line, sing, ambience, music or sfx)")


# --- Master chain (PRD 13.5.7) ------------------------------------------------------------------


def highpass(audio: np.ndarray, cutoff_hz: float = HIGHPASS_HZ) -> np.ndarray:
    """Second-order Butterworth high-pass: removes rumble that costs headroom without being heard."""
    return iir_filter(butter(2, cutoff_hz, btype="highpass", fs=SR, output="sos"), audio)


def compress(audio: np.ndarray) -> np.ndarray:
    """Gentle compressor (threshold -20 dBFS, ratio 2:1, attack 10 ms, release 150 ms) with pedalboard."""
    from pedalboard import Compressor

    data = as_frames(audio)
    if data.shape[0] == 0:
        return data.copy()
    plugin = Compressor(**COMPRESSOR)
    out = plugin(np.ascontiguousarray(data.T), SR)
    return np.ascontiguousarray(np.asarray(out, dtype=np.float32).T)


def limiter_gain_db(peaks: np.ndarray, ceiling_dbtp: float = CEILING_DBTP) -> np.ndarray:
    """Gain in dB (zero or negative) per frame that keeps the true peak under the ceiling.

    `peaks` comes from `frame_peaks`. The reduction each frame needs is held with an exponential
    release, spread over a 5 ms look-ahead with a moving maximum, then smoothed with a 5 ms moving
    average. Every value inside the averaging window is at least the reduction needed at the peak,
    so the smoothed curve still reaches it in time, and the curve has no step that could click.
    """
    frames = peaks.shape[0]
    target = ceiling_dbtp - LIMITER_MARGIN_DB
    with np.errstate(divide="ignore"):
        need = np.maximum(0.0, 20.0 * np.log10(peaks) - target)
    if frames == 0 or not np.any(need > 0):
        return np.zeros(frames)
    held = _hold_release(need, LIMITER_RELEASE_S)
    lookahead = max(1, int(round(LIMITER_LOOKAHEAD_S * SR)))
    # Forward-looking moving maximum: frame n sees what frames n to n + lookahead - 1 need.
    ahead = maximum_filter1d(held, size=lookahead, origin=-(lookahead // 2), mode="nearest")
    # Backward-looking moving average over the same length.
    smooth = uniform_filter1d(ahead, size=lookahead, origin=(lookahead - 1) // 2, mode="nearest")
    return -np.maximum(smooth, 0.0)


def _hold_release(need_db: np.ndarray, release_s: float) -> np.ndarray:
    """Running maximum with exponential decay, e[n] = max(need[n], a * e[n-1]), without a Python loop.

    In the log domain, e[n] = a^n * max over k <= n of need[k] / a^k, which is a cumulative maximum.
    """
    log_a = -1.0 / (release_s * SR)
    n = np.arange(need_db.shape[0], dtype=np.float64)
    with np.errstate(divide="ignore"):
        log_need = np.log(need_db)
    running = np.maximum.accumulate(log_need - n * log_a)
    return np.exp(n * log_a + running)


def _apply_limiter(data: np.ndarray, peaks: np.ndarray, gain_db: float, ceiling_dbtp: float):
    """Apply a static gain and the limiter computed from the peaks of the input. Returns (audio, reduction)."""
    reduction = limiter_gain_db(peaks * db_to_gain(gain_db), ceiling_dbtp)
    out = data.astype(np.float64) * db_to_gain(gain_db + reduction)[:, None]
    return out, float(-reduction.min()) if reduction.size else 0.0


def _enforce_ceiling(data: np.ndarray, ceiling_dbtp: float) -> tuple[np.ndarray, float, float]:
    """Measure the true peak; in the rare case it is still above the ceiling, trim the whole signal.

    Returns the audio, the trim in dB (zero or negative) and the final true peak.
    """
    peak = true_peak_dbtp(data)
    if peak <= ceiling_dbtp:
        return data, 0.0, peak
    trim = -(peak - ceiling_dbtp + 0.01)
    data = data * db_to_gain(trim)
    return data, trim, true_peak_dbtp(data)


def limit(audio: np.ndarray, ceiling_dbtp: float = CEILING_DBTP) -> tuple[np.ndarray, float]:
    """True-peak limiter with 4x oversampling. Returns the audio and the largest gain reduction in dB (positive)."""
    data = as_frames(audio)
    out, reduction = _apply_limiter(data, frame_peaks(data), 0.0, ceiling_dbtp)
    out, trim, _ = _enforce_ceiling(out, ceiling_dbtp)
    return out.astype(np.float32), reduction - trim


def normalize_limited(audio: np.ndarray, target_lufs: float, ceiling_dbtp: float = CEILING_DBTP) -> np.ndarray:
    """Bring a talk clip to `target_lufs` under the true-peak ceiling (PRD 13.5.7).

    Normalize, then limit. When the limiter lowers the loudness, the gain is raised and the limiter
    runs again (at most four passes), as `master` does for a segment. Silent audio is returned as is.
    """
    data = as_frames(audio)
    loudness = integrated_lufs(data)
    if not math.isfinite(loudness):
        return data.astype(np.float32)
    peaks = frame_peaks(data)
    gain_db = target_lufs - loudness
    for attempt in range(MAX_LOUDNESS_PASSES):
        out, _ = _apply_limiter(data, peaks, gain_db, ceiling_dbtp)
        error = target_lufs - integrated_lufs(out)
        if attempt == MAX_LOUDNESS_PASSES - 1 or not math.isfinite(error) or abs(error) <= LOUDNESS_TOLERANCE_LU:
            break
        gain_db += error
    out, _, _ = _enforce_ceiling(out, ceiling_dbtp)
    return out.astype(np.float32)


def stem_after_chain(stem: np.ndarray, mixed: np.ndarray, mastered: np.ndarray) -> np.ndarray:
    """One stem of a mix as it sounds inside the mastered segment, for example the dialogue bus.

    The master chain is a high-pass, which is linear (the high-passed mix is the sum of the high-passed
    stems), then gains that change over time: compressor, master gain, limiter and the segment's end
    fade. Their product, per channel and per frame, is the mastered mix divided by the high-passed mix.
    Where the mix is close to zero (silence, zero crossings) the gain is taken from its neighbours: it
    changes slowly (10 ms attack, 5 ms look-ahead). A loudness change measured on the whole mix would
    be wrong for a stem: when loud effects dominate a scene, the compressor works on the voice alone.
    """
    before = highpass(as_frames(mixed)).astype(np.float64)
    after = as_frames(mastered).astype(np.float64)
    part = highpass(as_frames(stem)).astype(np.float64)
    out = np.zeros_like(part)
    peak = float(np.max(np.abs(before))) if before.size else 0.0
    frames = np.arange(before.shape[0])
    for channel in range(before.shape[1]):
        known = np.abs(before[:, channel]) > 1e-4 * peak
        if peak > 0.0 and np.any(known):
            gain = np.interp(frames, frames[known], after[known, channel] / before[known, channel])
            out[:, channel] = part[:, channel] * gain
    return out.astype(np.float32)


def master(
    stereo: np.ndarray,
    *,
    fixed_gain_db: float | None = None,
    ceiling_dbtp: float = CEILING_DBTP,
    target_lufs: float = MASTER_LUFS,
) -> tuple[np.ndarray, MasterReport]:
    """Master a segment: high-pass, compressor, loudness normalization, true-peak limiter, measure.

    The gain is computed after the compressor so the segment lands at `target_lufs` once limited.
    When the limiter lowers the loudness, the gain is raised and the limiter runs again (at most
    four passes). With `fixed_gain_db` (a loop reusing its scene's gain), that gain is applied as is.
    """
    data = as_frames(stereo)
    lufs_before = integrated_lufs(data)
    compressed = compress(highpass(data))
    peaks = frame_peaks(compressed)
    if fixed_gain_db is not None:
        gain_db = float(fixed_gain_db)
        out, reduction = _apply_limiter(compressed, peaks, gain_db, ceiling_dbtp)
        lufs_after = integrated_lufs(out)
    else:
        loudness = integrated_lufs(compressed)
        gain_db = target_lufs - loudness if math.isfinite(loudness) else 0.0
        for attempt in range(MAX_LOUDNESS_PASSES):
            out, reduction = _apply_limiter(compressed, peaks, gain_db, ceiling_dbtp)
            lufs_after = integrated_lufs(out)
            error = target_lufs - lufs_after
            if attempt == MAX_LOUDNESS_PASSES - 1 or not math.isfinite(error) or abs(error) <= LOUDNESS_TOLERANCE_LU:
                break
            gain_db += error
    out, trim, peak = _enforce_ceiling(out, ceiling_dbtp)
    if trim:
        lufs_after = integrated_lufs(out)
    out = out.astype(np.float32)
    report = MasterReport(
        gain_db=float(gain_db),
        lufs_before=lufs_before,
        lufs_after=lufs_after,
        true_peak_dbtp=peak,
        max_gain_reduction_db=max(0.0, reduction - trim),
    )
    return out, report
