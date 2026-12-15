"""Audio evals run by `immerscore render` (PRD 13.1 step 6 and 16.1), and their reports.

Usage (the render command):

    from immerscore.evals.report import EvalContext, run_audio_evals
    report = run_audio_evals(EvalContext(story, plan, lock, cache, files, clip_targets=...))
    report.passed                      # False when a blocking eval failed (`--strict` exits 1)
    report.write(dist_folder)          # eval-report.json and eval-report.md

Every eval is one row of `AUDIO_EVALS`: an id, a name, blocking or warning, the threshold as text,
the unit, and a function that takes the `EvalContext` and returns one `EvalItem` per thing it
measured (a line, a file, a scene). To add a row (mix intelligibility, speaker consistency), write
that function in the module of its family
(`evals/spatial.py`, `evals/timing.py`, `evals/artifacts.py`, ...) and append one `AudioEval` to the
list. Nothing else changes: the reports, the render summary and `--strict` read the list.

Status of a row: `fail` when an item fails, `pass` when every measured item passes, `skipped` when
nothing could be measured (for example CER without a transcription engine), `error` when the eval
itself crashed. A blocking row in `fail` or `error` makes the render fail its evals.

This module also holds the two rows that read the generation scores (line CER and duration ratio of
the chosen take, PRD 16.1): the scores are computed by `generate.py` with `evals/intelligibility.py`.
"""

from __future__ import annotations

import json
import math
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import artifacts, loudness, spatial, timing
from .intelligibility import MAX_CER, MAX_DURATION_RATIO, MIN_DURATION_RATIO

REPORT_SCHEMA = "earscape.eval-report/1"
JSON_FILE = "eval-report.json"
MARKDOWN_FILE = "eval-report.md"
MAX_LISTED = 30  # failing items listed per row in the Markdown report


@dataclass
class EvalItem:
    """One measured thing: a line, a file or a scene, with its value and whether it passes."""

    what: str
    value: float | None
    passed: bool | None  # None: not measured
    detail: str = ""

    def __post_init__(self) -> None:
        # Numpy results become Python ones: `numpy.False_ is False` is false, and JSON cannot write them.
        self.value = None if self.value is None else float(self.value)
        self.passed = None if self.passed is None else bool(self.passed)

    def to_dict(self) -> dict[str, Any]:
        value = self.value
        if isinstance(value, float):
            value = round(value, 4) if math.isfinite(value) else None
        return {"what": self.what, "value": value, "passed": self.passed, "detail": self.detail}


@dataclass
class EvalContext:
    """What the evals can read. Built by the render command after the encode stage."""

    story: Any  # score.model.Story
    plan: Any  # plan.Plan of what this render produced
    lock: Any  # lock.Lock
    cache: Any  # cache.AssetCache
    files: list[Any] = field(default_factory=list)  # export.encode.EncodedFile: segments, loops, clips
    clip_targets: dict[tuple[str, str], float] = field(default_factory=dict)  # (variant, ref) -> target LUFS
    mix: Any = None  # mix.StoryMix, for rows that need the mixed audio (timelines, loops, stems)
    mixer: Any = None  # mix.Mixer, for rows that render one source alone (left and right)

    def files_of(self, kind: str) -> list[Any]:
        return [item for item in self.files if item.kind == kind]


@dataclass(frozen=True)
class AudioEval:
    """One row of the audio evals."""

    id: str
    name: str
    blocking: bool
    threshold: str
    unit: str
    run: Callable[[EvalContext], list[EvalItem]]
    worst: str = "max"  # which value is the worst: "max", "min" or "abs" (largest absolute value)
    notes: Callable[[EvalContext], list[str]] | None = None  # extra lines for the report (flagged lines)


@dataclass
class EvalResult:
    id: str
    name: str
    blocking: bool
    threshold: str
    unit: str
    status: str  # pass, fail, skipped, error
    summary: str
    worst: float | None
    items: list[EvalItem] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def failed_items(self) -> list[EvalItem]:
        return [item for item in self.items if item.passed is False]

    @property
    def failed(self) -> bool:
        return self.status in ("fail", "error")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "blocking": self.blocking,
            "threshold": self.threshold,
            "unit": self.unit,
            "status": self.status,
            "summary": self.summary,
            "worst": round(self.worst, 4) if self.worst is not None else None,
            "measured": sum(1 for item in self.items if item.passed is not None),
            "failed": len(self.failed_items),
            "notes": self.notes,
            "items": [item.to_dict() for item in self.items],
        }


# Rows from the generation scores (PRD 16.1: line intelligibility and duration sanity) --------------------------


def _chosen_line_scores(context: EvalContext) -> list[tuple[Any, int, dict[str, Any], dict[str, Any]]]:
    """(asset, chosen take, take scores, meta) for every spoken line of the plan that has a take."""
    from ..generate import chosen_take

    found = []
    for asset in context.plan.lines():
        take = chosen_take(asset, context.lock, context.cache)
        if take is None:
            continue
        meta = context.cache.read_meta(asset.kind, asset.key)
        scores = (meta.get("takes", {}).get(str(take)) or {}).get("scores") or {}
        if not scores:
            scores = (context.lock.entry(asset.key) or {}).get("scores") or {}
        found.append((asset, take, scores, meta))
    return found


def _line_label(asset: Any, take: int) -> str:
    return f"{asset.ref} ({asset.key}) take {take}"


def line_intelligibility(context: EvalContext) -> list[EvalItem]:
    """CER of the chosen take of every spoken line, from the cached transcript (PRD 16.1)."""
    items = []
    for asset, take, scores, meta in _chosen_line_scores(context):
        value = scores.get("cer")
        passed = None if value is None else value <= MAX_CER
        detail = "flagged: every take fails" if meta.get("flagged") else ""
        items.append(EvalItem(_line_label(asset, take), value, passed, detail))
    return items


def line_duration(context: EvalContext) -> list[EvalItem]:
    """Duration ratio (take seconds / expected seconds at 14 characters per second) of the chosen take."""
    items = []
    for asset, take, scores, meta in _chosen_line_scores(context):
        value = scores.get("duration_ratio")
        passed = None if value is None else MIN_DURATION_RATIO <= value <= MAX_DURATION_RATIO
        detail = "flagged: every take fails" if meta.get("flagged") else ""
        items.append(EvalItem(_line_label(asset, take), value, passed, detail))
    return items


def flagged_lines(context: EvalContext) -> list[str]:
    """Lines whose every take fails a check: they are highlighted on the review page."""
    notes = []
    for asset, _, _, meta in _chosen_line_scores(context):
        if meta.get("flagged"):
            reasons = "; ".join(meta.get("flag_reasons") or []) or "every take fails"
            notes.append(f"flagged {asset.ref} ({asset.key}): {reasons}")
    return notes


# The registry ---------------------------------------------------------------------------------------------------

AUDIO_EVALS: list[AudioEval] = [
    AudioEval(
        "line_intelligibility",
        "Line intelligibility",
        True,
        f"CER <= {MAX_CER:.0%} for the chosen take",
        "CER",
        line_intelligibility,
        notes=flagged_lines,
    ),
    AudioEval(
        "line_duration",
        "Duration sanity",
        True,
        f"{MIN_DURATION_RATIO} to {MAX_DURATION_RATIO} times the expected duration",
        "ratio",
        line_duration,
        worst="abs1",
    ),
    AudioEval(
        "loudness",
        "Loudness",
        True,
        f"{loudness.TARGET_LUFS:g} +/- {loudness.LOUDNESS_TOLERANCE_LU:g} LUFS per segment",
        "LUFS",
        loudness.segment_loudness,
        worst="target",
    ),
    AudioEval(
        "variant_match",
        "Variant match",
        True,
        f"plain and rich within {loudness.VARIANT_MATCH_LU:g} LU per scene",
        "LU",
        loudness.variant_match,
    ),
    AudioEval(
        "true_peak",
        "True peak",
        True,
        f"<= {artifacts.TRUE_PEAK_LIMIT_DBTP:.1f} dBTP per file, measured on the decoded file",
        "dBTP",
        artifacts.true_peak,
    ),
    AudioEval(
        "clipping",
        "Clipping",
        True,
        "0 samples at full scale after the master",
        "samples",
        artifacts.clipping,
    ),
    AudioEval(
        "talk_clip_loudness",
        "Talk clip loudness",
        True,
        f"within {loudness.CLIP_TOLERANCE_LU:g} LU of the dialogue of the preceding scene",
        "LU",
        loudness.talk_clip_loudness,
        worst="abs",
    ),
    AudioEval(
        "left_right",
        "Left and right",
        True,
        "every positioned one-shot cue louder in the ear of its side",
        "dB",
        spatial.left_right,
        worst="min",
    ),
    AudioEval(
        "silence_gaps",
        "Silence gaps",
        False,
        f"longest digital silence outside a PAUSE <= {timing.MAX_GAP_S:g} s",
        "s",
        timing.silence_gaps,
    ),
    AudioEval(
        "loop_seam",
        "Loop seam",
        False,
        "spectral jump at the loop point under 3 dB",
        "dB",
        artifacts.loop_seam,
    ),
]


def _worst(items: list[EvalItem], rule: str) -> float | None:
    values = [item.value for item in items if item.value is not None and math.isfinite(item.value)]
    if not values:
        return None
    if rule == "min":
        return min(values)
    if rule == "abs":
        return max(values, key=abs)
    if rule == "abs1":  # ratios: the farthest from 1
        return max(values, key=lambda value: abs(value - 1.0))
    if rule == "target":  # loudness: the farthest from the target
        return max(values, key=lambda value: abs(value - loudness.TARGET_LUFS))
    return max(values)


def _format_value(value: float | None, unit: str) -> str:
    if value is None:
        return "n/a"
    if unit == "samples":
        return f"{value:.0f} {unit}"
    if unit == "ratio":
        return f"{value:.2f}"
    if unit == "CER":
        return f"{value:.1%}"
    return f"{value:.2f} {unit}"


def evaluate(spec: AudioEval, context: EvalContext) -> EvalResult:
    """Run one row. An eval that crashes gives status `error` with the reason, instead of stopping the render."""
    try:
        items = spec.run(context)
        notes = spec.notes(context) if spec.notes else []
    except Exception as exc:  # noqa: BLE001 (an eval bug must not lose the render)
        reason = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        where = traceback.extract_tb(exc.__traceback__)[-1]
        summary = f"the eval crashed: {reason} ({Path(where.filename).name}:{where.lineno})"
        return EvalResult(spec.id, spec.name, spec.blocking, spec.threshold, spec.unit, "error", summary, None)
    measured = [item for item in items if item.passed is not None]
    failed = [item for item in items if item.passed is False]
    worst = _worst(items, spec.worst)
    if failed:
        status = "fail"
        summary = f"{len(failed)} of {len(measured)} fail, worst {_format_value(worst, spec.unit)}"
    elif measured:
        status = "pass"
        summary = f"{len(measured)} measured, worst {_format_value(worst, spec.unit)}"
    else:
        status = "skipped"
        summary = "nothing measured" if not items else f"not measured ({len(items)} items)"
    return EvalResult(
        spec.id, spec.name, spec.blocking, spec.threshold, spec.unit, status, summary, worst, items, notes
    )


@dataclass
class EvalReport:
    rows: list[EvalResult]
    story_id: str = ""
    version: str = ""
    title: str = ""
    rendered_at: str = ""
    variants: list[str] = field(default_factory=list)
    only: str | None = None

    @property
    def blocking_failures(self) -> list[EvalResult]:
        return [row for row in self.rows if row.blocking and row.failed]

    @property
    def warnings(self) -> list[EvalResult]:
        return [row for row in self.rows if not row.blocking and row.failed]

    @property
    def passed(self) -> bool:
        return not self.blocking_failures

    def summary(self) -> dict[str, Any]:
        """The short form kept in render-report.json and shown on the review page."""
        blocking = [row for row in self.rows if row.blocking]
        return {
            "passed": self.passed,
            "blocking": len(blocking),
            "blocking_passed": sum(1 for row in blocking if row.status == "pass"),
            "blocking_failures": [row.id for row in self.blocking_failures],
            "warnings": [row.id for row in self.warnings],
            "skipped": [row.id for row in self.rows if row.status == "skipped"],
            "rows": {row.id: row.status for row in self.rows},
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "story": {"id": self.story_id, "title": self.title, "version": self.version},
            "rendered_at": self.rendered_at,
            "scope": {"variants": self.variants, "only": self.only},
            **self.summary(),
            "rows": [row.to_dict() for row in self.rows],
        }

    def lines(self) -> list[str]:
        """One line per row for the terminal."""
        lines = []
        for row in self.rows:
            kind = "blocking" if row.blocking else "warning"
            lines.append(f"eval: {row.name}: {row.status} ({kind}): {row.summary}")
            if row.failed:
                for item in row.failed_items[:5]:
                    lines.append(f"eval:   {item.what}: {_format_value(item.value, row.unit)} {item.detail}".rstrip())
                if len(row.failed_items) > 5:
                    lines.append(f"eval:   and {len(row.failed_items) - 5} more in eval-report.md")
        return lines

    def to_markdown(self) -> str:
        verdict = "pass" if self.passed else "fail"
        blocking = [row for row in self.rows if row.blocking]
        scope = " and ".join(self.variants) or "none"
        if self.only:
            scope += f", only node `{self.only}` and the nodes it needs"
        out = [
            f"# Eval report: {self.title or self.story_id} {self.version}".rstrip(),
            "",
            f"Rendered {self.rendered_at}. Variants: {scope}.",
            "",
            f"Result: **{verdict}**. {sum(1 for row in blocking if row.status == 'pass')} of {len(blocking)} "
            f"blocking evals pass, {len(self.blocking_failures)} fail, {len(self.warnings)} warnings.",
            "",
            "| Eval | Blocking | Threshold | Result | Worst | Measured |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        for row in self.rows:
            measured = sum(1 for item in row.items if item.passed is not None)
            out.append(
                f"| {row.name} | {'yes' if row.blocking else 'warning'} | {row.threshold} | {row.status} | "
                f"{_format_value(row.worst, row.unit)} | {measured} |"
            )
        failing = [row for row in self.rows if row.failed]
        if failing:
            out += ["", "## Failures"]
            for row in failing:
                out += ["", f"### {row.name}", "", row.summary, ""]
                for item in row.failed_items[:MAX_LISTED]:
                    detail = f" ({item.detail})" if item.detail else ""
                    out.append(f"- `{item.what}`: {_format_value(item.value, row.unit)}{detail}")
                if len(row.failed_items) > MAX_LISTED:
                    out.append(f"- and {len(row.failed_items) - MAX_LISTED} more in eval-report.json")
        notes = [note for row in self.rows for note in row.notes]
        if notes:
            out += ["", "## Flagged lines", "", "Every take of these lines fails a check. Listen on review.html.", ""]
            out += [f"- {note}" for note in notes]
        skipped = [row for row in self.rows if row.status == "skipped"]
        if skipped:
            out += ["", "## Not measured", ""]
            out += [f"- {row.name}: {row.summary}" for row in skipped]
        return "\n".join(out) + "\n"

    def write(self, folder: Path) -> list[Path]:
        """Write eval-report.json and eval-report.md. Returns their paths."""
        from ..cache import write_text

        folder = Path(folder)
        json_path, md_path = folder / JSON_FILE, folder / MARKDOWN_FILE
        write_text(json_path, json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n")
        write_text(md_path, self.to_markdown())
        return [json_path, md_path]


def run_audio_evals(context: EvalContext, evals: list[AudioEval] | None = None, **details: Any) -> EvalReport:
    """Run every row of `evals` (default AUDIO_EVALS). `details` fill the report header (story_id, ...)."""
    rows = [evaluate(spec, context) for spec in (AUDIO_EVALS if evals is None else evals)]
    return EvalReport(rows=rows, **details)
