"""Room presets and occlusion (PRD 13.5.4).

Each preset is a `pedalboard.Reverb` used as a send: the reverb returns only its wet signal, which is
added to the dry source. The output is longer than the input by the preset's tail, so the reverb
rings out instead of being cut. `none` is dry.

Occlusion (a voice behind a window): low-pass at 1.2 kHz, -6 dB, and a reverb send 50% stronger,
taken from the occluded sound.

Reverb is linear: sources that share a preset and a send level can be summed and sent once, which
is faster than one reverb per source.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.signal import butter

from .io import SR, as_frames, db_to_gain, gain_to_db, iir_filter, pad_to, raised_cosine, seconds_to_frames


@dataclass(frozen=True)
class RoomPreset:
    """pedalboard.Reverb settings, and how long the wet signal rings after the input stops."""

    name: str
    room_size: float
    damping: float
    wet_level: float
    width: float
    tail_s: float


# Wet levels were set from the wet/dry energy ratio on noise: about -14 dB for `room`, -9 dB for
# `hall`, -20 dB for `outdoor`, -15 dB for `outdoor-rain` and -7 dB for `cave`. Tails are the time an
# impulse takes to fall 60 dB below its peak, rounded up.
PRESETS: dict[str, RoomPreset] = {
    "none": RoomPreset("none", 0.0, 0.0, 0.0, 0.0, 0.0),
    "room": RoomPreset("room", 0.3, 0.5, 0.18, 0.8, 1.0),
    "hall": RoomPreset("hall", 0.85, 0.35, 0.21, 1.0, 3.2),
    "outdoor": RoomPreset("outdoor", 0.2, 0.7, 0.086, 1.0, 0.8),
    "outdoor-rain": RoomPreset("outdoor-rain", 0.5, 0.6, 0.14, 1.0, 1.3),
    "cave": RoomPreset("cave", 0.95, 0.85, 0.3, 1.0, 5.0),
}

OCCLUSION_LOWPASS_HZ = 1200.0
OCCLUSION_GAIN_DB = -6.0
OCCLUSION_SEND_FACTOR = 1.5  # "a reverb send 50% stronger"
TAIL_FADE_S = 0.1  # the last part of the tail fades out, so the ring-out never stops abruptly


def preset(name: str) -> RoomPreset:
    """The preset with this name, or a ValueError that lists the valid names."""
    try:
        return PRESETS[name]
    except KeyError:
        raise ValueError(f"unknown room preset '{name}' (use one of: {', '.join(PRESETS)})") from None


def tail_frames(name: str) -> int:
    """How many frames `apply_room` adds after the input for this preset."""
    return seconds_to_frames(preset(name).tail_s)


def occlude(audio: np.ndarray) -> np.ndarray:
    """A sound heard through a wall or a window: low-pass at 1.2 kHz and -6 dB."""
    sos = butter(2, OCCLUSION_LOWPASS_HZ, btype="lowpass", fs=SR, output="sos")
    return (iir_filter(sos, audio) * db_to_gain(OCCLUSION_GAIN_DB)).astype(np.float32)


def reverb_wet(audio: np.ndarray, name: str, send_db: float = 0.0) -> np.ndarray:
    """Only the wet signal of a preset, with the input sent at `send_db`. Pad the input first for the tail."""
    from pedalboard import Reverb

    room = preset(name)
    data = as_frames(audio)
    if room.name == "none" or data.shape[0] == 0:
        return np.zeros_like(data)
    plugin = Reverb(
        room_size=room.room_size, damping=room.damping, wet_level=room.wet_level, dry_level=0.0, width=room.width
    )
    send = np.ascontiguousarray((data * np.float32(db_to_gain(send_db))).T)
    wet = np.asarray(plugin(send, SR), dtype=np.float32).T
    return np.ascontiguousarray(wet)


def apply_room(audio: np.ndarray, name: str, send_db: float = 0.0, occluded: bool = False) -> np.ndarray:
    """The dry source plus the preset's reverb, sent at `send_db`. Returns input frames plus the tail.

    `send_db` is the distance send of PRD 13.5.3 (0 dB at 1 m, +9 dB at 12 m). With `occluded`, the
    source is low-passed and lowered first, then sent 50% stronger. `none` adds no reverb and no tail.
    """
    data = as_frames(audio)
    room = preset(name)
    if occluded:
        data = occlude(data)
    if room.name == "none":
        return data.copy()
    frames = data.shape[0] + tail_frames(name)
    dry = pad_to(data, frames)
    if occluded:
        send_db += gain_to_db(OCCLUSION_SEND_FACTOR)
    wet = reverb_wet(dry, name, send_db)
    fade = min(seconds_to_frames(TAIL_FADE_S), tail_frames(name))
    if fade:
        wet[frames - fade :] *= raised_cosine(fade)[::-1, None]
    return (dry + wet).astype(np.float32)
