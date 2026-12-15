"""Artifact evals (PRD 16.1): true peak and clipping of every encoded file.

Each function takes the `EvalContext` of `evals/report.py` and returns one `EvalItem` per file
(segments, loops and talk clips). The values were measured by the encode stage: the true peak on the
decoded file (4x oversampling; a loop also across its loop point), and samples at full scale on the
audio that was encoded, after the master.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .report import EvalContext, EvalItem

TRUE_PEAK_LIMIT_DBTP = -1.0
MAX_CLIPPED_SAMPLES = 0
FILE_KINDS = ("segment", "loop", "clip")


def _files(context: EvalContext) -> list:
    return [item for item in context.files if item.kind in FILE_KINDS]


def true_peak(context: EvalContext) -> list[EvalItem]:
    """Every file at or under -1.0 dBTP. A silent file has no peak and passes."""
    from .report import EvalItem

    items = []
    for item in _files(context):
        value = item.true_peak_dbtp
        passed = value is None or value <= TRUE_PEAK_LIMIT_DBTP
        detail = (
            "silent"
            if value is None
            else (f"limited again at {item.ceiling_dbtp:.2f} dBTP" if item.ceiling_dbtp else "")
        )
        items.append(EvalItem(item.name, value, passed, detail))
    return items


def clipping(context: EvalContext) -> list[EvalItem]:
    """No sample at full scale (absolute value 1.0 or more) in the audio after the master."""
    from .report import EvalItem

    return [
        EvalItem(item.name, float(item.clipped_samples), item.clipped_samples <= MAX_CLIPPED_SAMPLES)
        for item in _files(context)
    ]


def loop_seam(context: EvalContext) -> list[EvalItem]:
    """Spectral jump at the loop point of every rich loop (PRD 16.1 "Loop seam", warning).

    The value is `audio/loops.loop_seam_score`: about 0 dB is seamless; SEAM_WARNING_DB (3 dB) or more
    is reported. The threshold was set in M3 (docs/decisions.md, "Loop seam score").
    """
    from ..audio.loops import SEAM_WARNING_DB
    from .report import EvalItem

    if context.mix is None:
        return []
    return [
        EvalItem(f"{node} (rich)", loop.seam_db, loop.seam_db < SEAM_WARNING_DB)
        for node, loop in context.mix.loops.items()
    ]
