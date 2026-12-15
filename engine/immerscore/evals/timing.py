"""Silence gaps eval (PRD 16.1, warning): the longest digital silence inside a segment, outside a PAUSE.

A frame is silent when both channels of the mastered segment are under -80 dBFS. Frames of a `PAUSE`
do not count, and neither does the silence that ends the segment (its tail), which the timeline
puts there on purpose (PRD 11.7). The threshold is 2.5 seconds.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .report import EvalContext, EvalItem

MAX_GAP_S = 2.5
SILENCE_DBFS = -80.0


def longest_gap_seconds(audio: np.ndarray, pauses: list[tuple[float, float]]) -> float:
    """The longest run of silent frames, outside the pauses and not counting the run that ends the audio."""
    from ..audio.io import SR, db_to_gain, seconds_to_frames

    data = np.asarray(audio)
    if data.shape[0] == 0:
        return 0.0
    silent = np.max(np.abs(data), axis=1) < db_to_gain(SILENCE_DBFS)
    for start, end in pauses:
        silent[seconds_to_frames(start) : seconds_to_frames(end)] = False
    edges = np.flatnonzero(np.diff(np.concatenate([[0], silent.astype(np.int8), [0]])))
    runs = [(begin, end) for begin, end in zip(edges[::2], edges[1::2], strict=True) if end < data.shape[0]]
    return max((end - begin for begin, end in runs), default=0) / SR


def silence_gaps(context: EvalContext) -> list[EvalItem]:
    """One item per mastered segment (mixed, or decoded by `eval --audio`): its longest silence in seconds."""
    from .report import EvalItem

    items = []
    for (node, variant), segment in context.segment_audio().items():
        gap = longest_gap_seconds(segment.audio, segment.timeline.pauses)
        items.append(EvalItem(f"{node} ({variant})", gap, gap <= MAX_GAP_S))
    return items
