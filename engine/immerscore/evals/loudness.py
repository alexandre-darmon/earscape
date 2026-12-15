"""Loudness evals (PRD 13.5.7 and 16.1): segment loudness, variant match and talk clip loudness.

Each function takes the `EvalContext` of `evals/report.py` and returns one `EvalItem` per segment,
scene or clip. Loudness is the integrated loudness (BS.1770) of the audio that was encoded, measured
by the encode stage (`EncodedFile.lufs`), so a file limited again for AAC is measured as it was sent.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .report import EvalContext, EvalItem

TARGET_LUFS = -16.0
LOUDNESS_TOLERANCE_LU = 1.0
VARIANT_MATCH_LU = 0.5
CLIP_TOLERANCE_LU = 1.0


def segment_loudness(context: EvalContext) -> list[EvalItem]:
    """Every segment at -16 +/- 1 LUFS. A silent segment fails (its loudness cannot be measured)."""
    from .report import EvalItem

    items = []
    for item in context.files_of("segment"):
        value = item.lufs
        passed = value is not None and abs(value - TARGET_LUFS) <= LOUDNESS_TOLERANCE_LU
        items.append(
            EvalItem(f"{item.node} ({item.variant}) {item.name}", value, passed, "" if value is not None else "silent")
        )
    return items


def variant_match(context: EvalContext) -> list[EvalItem]:
    """Plain and rich segments of the same scene within 0.5 LU (a fair blind test, PRD 13.5.7)."""
    from .report import EvalItem

    levels: dict[str, dict[str, float | None]] = {}
    for item in context.files_of("segment"):
        levels.setdefault(item.node, {})[item.variant] = item.lufs
    items = []
    for node, by_variant in levels.items():
        if "plain" not in by_variant or "rich" not in by_variant:
            continue
        plain, rich = by_variant["plain"], by_variant["rich"]
        if plain is None or rich is None:
            items.append(EvalItem(node, None, False, "a variant is silent"))
            continue
        difference = abs(plain - rich)
        detail = f"plain {plain:.2f} LUFS, rich {rich:.2f} LUFS"
        items.append(EvalItem(node, difference, difference <= VARIANT_MATCH_LU, detail))
    return items


def talk_clip_loudness(context: EvalContext) -> list[EvalItem]:
    """Talk clips and reprompts within 1 LU of the dialogue of the preceding scene, after the master.

    The value is the clip's loudness minus its target (`ClipMix.target_lufs`, the loudness of the
    dialogue stem of the preceding scene after mastering).
    """
    from .report import EvalItem

    items = []
    for item in context.files_of("clip"):
        target = context.clip_targets.get((item.variant, item.ref or ""))
        if target is None or item.lufs is None:
            items.append(EvalItem(f"{item.ref} ({item.variant})", None, None, "no target or silent clip"))
            continue
        difference = item.lufs - target
        detail = f"{item.lufs:.2f} LUFS, target {target:.2f} LUFS"
        items.append(EvalItem(f"{item.ref} ({item.variant})", difference, abs(difference) <= CLIP_TOLERANCE_LU, detail))
    return items
