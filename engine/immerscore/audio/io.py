"""Audio conventions and small helpers shared by every stage.

Audio in memory is a numpy float32 array of shape (frames, channels), with 1 or 2 channels,
always at 48 kHz (PRD 13.5). Files on disk are 32-bit float WAV at 48 kHz (PRD 13.3).

numpy, scipy and soundfile are imported inside the functions, so importing this module stays cheap
for commands such as `immerscore check` that never touch audio.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

SR = 48_000

# Decibel value used for a gain of zero, so reports never contain -inf.
DB_FLOOR = -200.0


def as_frames(audio: np.ndarray) -> np.ndarray:
    """Return float32 audio of shape (frames, channels). A 1-D array becomes one channel."""
    import numpy as np

    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    if data.ndim != 2 or data.shape[1] not in (1, 2):
        raise ValueError(f"audio must have shape (frames, 1 or 2 channels), got {data.shape}")
    return data


def seconds_to_frames(seconds: float) -> int:
    """A duration in seconds as a whole number of frames at 48 kHz."""
    return max(0, int(round(float(seconds) * SR)))


def resample(audio: np.ndarray, sr_from: int, sr_to: int = SR) -> np.ndarray:
    """Resample along the frame axis with a polyphase filter (scipy.signal.resample_poly)."""
    import math

    import numpy as np
    from scipy.signal import resample_poly

    data = np.asarray(audio, dtype=np.float64)
    if int(sr_from) == int(sr_to) or data.shape[0] == 0:
        return data.astype(np.float32)
    common = math.gcd(int(sr_from), int(sr_to))
    up, down = int(sr_to) // common, int(sr_from) // common
    return resample_poly(data, up, down, axis=0).astype(np.float32)


def read_audio(path: str | Path) -> np.ndarray:
    """Read any file soundfile can open, as float32 (frames, channels) at 48 kHz.

    Files with more than two channels keep their first two (left and right in the usual layouts).
    """
    import soundfile as sf

    data, rate = sf.read(str(path), dtype="float32", always_2d=True)
    if data.shape[1] > 2:
        data = data[:, :2]
    return as_frames(resample(data, rate, SR))


def write_wav(path: str | Path, audio: np.ndarray) -> Path:
    """Write 32-bit float WAV at 48 kHz, creating the parent folder. Returns the path."""
    import soundfile as sf

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(target), as_frames(audio), SR, subtype="FLOAT", format="WAV")
    return target


def to_mono(audio: np.ndarray) -> np.ndarray:
    """Average the channels into one: shape (frames, 1)."""
    data = as_frames(audio)
    if data.shape[1] == 1:
        return data.copy()
    return data.mean(axis=1, keepdims=True, dtype="float64").astype("float32")


def to_stereo(audio: np.ndarray) -> np.ndarray:
    """Copy a mono signal into both channels: shape (frames, 2). Stereo input is returned as a copy."""
    import numpy as np

    data = as_frames(audio)
    if data.shape[1] == 2:
        return data.copy()
    return np.repeat(data, 2, axis=1)


def pad_to(audio: np.ndarray, frames: int) -> np.ndarray:
    """Return exactly `frames` frames: zeros added at the end, or the end cut off."""
    import numpy as np

    data = as_frames(audio)
    frames = max(0, int(frames))
    if data.shape[0] >= frames:
        return data[:frames].copy()
    out = np.zeros((frames, data.shape[1]), dtype=np.float32)
    out[: data.shape[0]] = data
    return out


def raised_cosine(frames: int) -> np.ndarray:
    """A ramp from 0 to 1 over `frames` samples, shaped as half a cosine period (smooth at both ends)."""
    import numpy as np

    if frames <= 0:
        return np.zeros(0, dtype=np.float32)
    t = (np.arange(frames, dtype=np.float64) + 0.5) / frames
    return (0.5 - 0.5 * np.cos(np.pi * t)).astype(np.float32)


def fade_in(audio: np.ndarray, seconds: float) -> np.ndarray:
    """Raised-cosine fade in over the first `seconds` (at most the whole signal)."""
    data = as_frames(audio).copy()
    n = min(seconds_to_frames(seconds), data.shape[0])
    if n > 0:
        data[:n] *= raised_cosine(n)[:, None]
    return data


def fade_out(audio: np.ndarray, seconds: float) -> np.ndarray:
    """Raised-cosine fade out over the last `seconds` (at most the whole signal)."""
    data = as_frames(audio).copy()
    n = min(seconds_to_frames(seconds), data.shape[0])
    if n > 0:
        data[data.shape[0] - n :] *= raised_cosine(n)[::-1, None]
    return data


def db_to_gain(db):
    """Decibels to a linear amplitude factor. Works on numbers and numpy arrays."""
    import numpy as np

    value = np.power(10.0, np.asarray(db, dtype=np.float64) / 20.0)
    return float(value) if value.ndim == 0 else value


def gain_to_db(gain):
    """Linear amplitude to decibels, never below DB_FLOOR (a gain of 0 gives -200 dB, not -inf)."""
    import numpy as np

    magnitude = np.abs(np.asarray(gain, dtype=np.float64))
    floor = 10.0 ** (DB_FLOOR / 20.0)
    value = 20.0 * np.log10(np.maximum(magnitude, floor))
    return float(value) if value.ndim == 0 else value


def trim_silence(audio: np.ndarray, threshold_db: float = -60.0, keep_ms: float = 30.0) -> np.ndarray:
    """Cut leading and trailing frames whose peak is below `threshold_db` dBFS, keeping `keep_ms` of margin.

    Generated speech often starts and ends with near-silence that would add to the line gap.
    A signal that is silent everywhere gives zero frames.
    """
    import numpy as np

    data = as_frames(audio)
    level = np.abs(data).max(axis=1) if data.shape[0] else np.zeros(0)
    loud = np.flatnonzero(level > db_to_gain(threshold_db))
    if loud.size == 0:
        return data[:0].copy()
    keep = seconds_to_frames(keep_ms / 1000.0)
    start = max(0, int(loud[0]) - keep)
    end = min(data.shape[0], int(loud[-1]) + 1 + keep)
    return data[start:end].copy()


# An inaudible signal (-400 dBFS) added before recursive filters. On x86 processors a recursive filter
# whose output decays toward zero after a sound produces subnormal numbers and runs many times slower.
DENORMAL_GUARD = 1e-20
# Values this small after a filter are set to exact zero, so digital silence stays digital silence.
FLUSH_BELOW = 1e-15


def guard_denormals(audio: np.ndarray) -> np.ndarray:
    """Float64 copy with a -400 dBFS signal (DC plus the Nyquist frequency) added to every channel."""
    import numpy as np

    data = np.array(audio, dtype=np.float64)
    if data.size:
        data[0::2] += 2 * DENORMAL_GUARD
    return data


def iir_filter(sos: np.ndarray, audio: np.ndarray) -> np.ndarray:
    """Apply a recursive filter (second-order sections) along the frame axis, fast and silence-preserving.

    The input gets an inaudible guard signal so the filter never computes with subnormal numbers,
    and values under 1e-15 (-300 dBFS) in the output are set to zero. Returns float32 (frames, channels).
    """
    import numpy as np
    from scipy.signal import sosfilt

    data = as_frames(audio)
    if data.shape[0] == 0:
        return data.copy()
    out = sosfilt(sos, guard_denormals(data), axis=0)
    out[np.abs(out) < FLUSH_BELOW] = 0.0
    return out.astype(np.float32)
