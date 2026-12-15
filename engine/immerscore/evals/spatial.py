"""Left and right eval (PRD 16.1): each positioned one-shot cue is heard on its side.

For every one-shot SFX or SING of the rich variant that has a position, the mixer renders the source
alone (distance, spatializer, room), and the energy of the ear on the cue's side is compared with the
other ear. The value is that difference in dB: above 0 means the cue is on the right side.

A cue straight ahead, behind, above or below (less than 20 degrees from the middle plane) has no side
and is not judged, as in the spatializer test of PRD 13.5.2. A moving cue is judged twice: its first
quarter against where it starts, its last quarter against where it ends.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .report import EvalContext, EvalItem

MIN_SIDE = math.sin(math.radians(20.0))  # |sin(az) cos(el)| under this: the cue has no side
QUARTER = 0.25


def side_of(az: float, el: float) -> float:
    """-1 full left to +1 full right; 0 in the middle plane (front, back, above, below)."""
    return math.sin(math.radians(az)) * math.cos(math.radians(el))


def side_margin_db(audio: np.ndarray, side: float) -> float:
    """Energy of the ear on `side` minus energy of the other ear, in dB."""
    data = np.asarray(audio, dtype=np.float64)
    left, right = float(np.sum(data[:, 0] ** 2)), float(np.sum(data[:, 1] ** 2))
    near, far = (right, left) if side > 0 else (left, right)
    if near <= 0.0:
        return -math.inf if far > 0.0 else 0.0
    return 10.0 * math.log10(near / far) if far > 0.0 else math.inf


def left_right(context: EvalContext) -> list[EvalItem]:
    """One item per judged position of a positioned one-shot cue in the rich variant."""
    from ..audio.io import seconds_to_frames
    from .report import EvalItem

    if context.mix is None or context.mixer is None:
        return []
    items = []
    for (node, variant), scene in context.mix.scenes.items():
        if variant != "rich":
            continue
        for source in scene.timeline.cues():
            if source.continuous or source.trajectory is None or source.head or source.length <= 0:
                continue
            frames = seconds_to_frames(source.length)
            if source.trajectory.is_static:
                windows = [("", 0, frames, 0.5)]
            else:
                quarter = max(1, int(frames * QUARTER))
                windows = [(" start", 0, quarter, QUARTER / 2), (" end", frames - quarter, frames, 1 - QUARTER / 2)]
            audio = None
            for label, begin, end, where in windows:
                position = source.trajectory.position_at(source.length * where)
                side = side_of(position.az, position.el)
                if abs(side) < MIN_SIDE:
                    continue
                if audio is None:
                    audio = context.mixer.render_source(source)
                margin = side_margin_db(audio[begin:end], side)
                expected = "right" if side > 0 else "left"
                what = f"{source.ref} ({node}){label}"
                detail = f"az {position.az:.0f}, expected on the {expected}"
                items.append(EvalItem(what, margin, margin > 0.0, detail))
    return items
