"""Audio conventions shared by every stage.

Audio in memory is a numpy float32 array of shape (frames, channels), with 1 or 2 channels,
always at 48 kHz (PRD 13.5). Reading, writing and resampling arrive in M2.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

SR = 48_000


def as_frames(audio: np.ndarray) -> np.ndarray:
    """Return float32 audio of shape (frames, channels). A 1-D array becomes one channel."""
    import numpy as np

    data = np.asarray(audio, dtype=np.float32)
    if data.ndim == 1:
        data = data[:, None]
    if data.ndim != 2 or data.shape[1] not in (1, 2):
        raise ValueError(f"audio must have shape (frames, 1 or 2 channels), got {data.shape}")
    return data
