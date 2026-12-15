"""Ducking: lower the ambience and music beds while a voice speaks (PRD 13.5.6).

Voice activity is read on the dialogue bus: the RMS of each 20 ms window above -45 dBFS. While a
voice is active the bed goes down (ambience -4 dB, music -6 dB) with an attack of 80 ms, stays down
for 200 ms after the voice stops (hold), then comes back over 500 ms (release). The gain moves
linearly in dB and is interpolated per sample, so it never steps. The `sfx` bus is not ducked.
"""

from __future__ import annotations

import numpy as np

from .io import SR, as_frames, db_to_gain, pad_to, seconds_to_frames

WINDOW_S = 0.02
THRESHOLD_DBFS = -45.0
ATTACK_S = 0.08
HOLD_S = 0.2
RELEASE_S = 0.5
AMBIENCE_DUCK_DB = -4.0
MUSIC_DUCK_DB = -6.0


def voice_activity(
    dialogue: np.ndarray, threshold_db: float = THRESHOLD_DBFS, window_s: float = WINDOW_S
) -> np.ndarray:
    """One boolean per window: True when the RMS of the loudest channel is above `threshold_db` dBFS.

    Window k covers frames k * window to (k + 1) * window; the last window is padded with silence.
    """
    data = as_frames(dialogue).astype(np.float64)
    window = max(1, seconds_to_frames(window_s))
    count = -(-data.shape[0] // window)
    if count == 0:
        return np.zeros(0, dtype=bool)
    padded = np.zeros((count * window, data.shape[1]))
    padded[: data.shape[0]] = data
    mean_square = (padded**2).reshape(count, window, data.shape[1]).mean(axis=1).max(axis=1)
    return mean_square > 10.0 ** (threshold_db / 10.0)


def ducking_gain(
    activity: np.ndarray,
    frames: int,
    depth_db: float,
    *,
    window_s: float = WINDOW_S,
    attack_s: float = ATTACK_S,
    hold_s: float = HOLD_S,
    release_s: float = RELEASE_S,
) -> np.ndarray:
    """Linear gain per frame (float32, length `frames`) from the voice activity of `voice_activity`.

    The amount of ducking goes from 0 to 1 in `attack_s` once a window is active, stays at 1 for
    `hold_s` after the last active window, and returns to 0 in `release_s`. `depth_db` is the gain at
    full ducking; its sign is ignored (-4 and 4 both lower the bed by 4 dB).
    """
    window = max(1, seconds_to_frames(window_s))
    active = np.asarray(activity, dtype=bool)
    if frames <= 0:
        return np.zeros(0, dtype=np.float32)
    if not np.any(active):
        return np.ones(frames, dtype=np.float32)
    index = np.arange(active.shape[0])
    last_active = np.maximum.accumulate(np.where(active, index, -(10**9)))
    held = (index - last_active) <= int(round(hold_s / window_s))
    up = window / max(1.0, attack_s * SR)
    down = window / max(1.0, release_s * SR)
    amount = np.zeros(active.shape[0] + 1)  # amount[k] is the value at the start of window k
    for k, on in enumerate(held):
        amount[k + 1] = min(1.0, amount[k] + up) if on else max(0.0, amount[k] - down)
    boundaries = np.arange(active.shape[0] + 1) * window
    per_frame = np.interp(np.arange(frames), boundaries, amount)
    return db_to_gain(-abs(depth_db) * per_frame).astype(np.float32)


def duck(bed: np.ndarray, dialogue: np.ndarray, depth_db: float) -> np.ndarray:
    """The ambience or music bed, lowered by `depth_db` while the dialogue bus is active.

    Use AMBIENCE_DUCK_DB (-4) for the ambience bus and MUSIC_DUCK_DB (-6) for the music bus. The
    dialogue is padded or cut to the length of the bed.
    """
    data = as_frames(bed)
    frames = data.shape[0]
    activity = voice_activity(pad_to(dialogue, frames))
    gain = ducking_gain(activity, frames, depth_db)
    return (data * gain[:, None]).astype(np.float32)
