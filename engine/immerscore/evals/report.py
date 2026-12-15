"""Audio evals of PRD 16.1, run by `immerscore render` and `immerscore eval --audio`, and their reports.

Usage (the render command):

    from immerscore.evals.report import EvalContext, run_audio_evals
    report = run_audio_evals(EvalContext(story, plan, lock, cache, files, clip_targets=...))
    report.passed                      # False when a blocking eval failed or was skipped (`--strict` exits 1)
    report.verdict()                   # "pass", "FAIL (true_peak)", "SKIPPED (mix_intelligibility)", ...
    report.write(dist_folder)          # eval-report.json and eval-report.md

Every eval is one row of `AUDIO_EVALS`: an id, a name, blocking or warning, the threshold as text,
the unit, and a function that takes the `EvalContext` and returns one `EvalItem` per thing it
measured (a line, a file, a scene). To add a row, write that function in the module of its family
(`evals/spatial.py`, `evals/timing.py`, `evals/artifacts.py`, ...) and append one `AudioEval` to the
list. Nothing else changes: the reports, the render summary and `--strict` read the list.

Status of a row:

- `pass`: every item was measured and passes;
- `fail`: an item fails;
- `error`: the eval itself crashed (the summary says where);
- `skipped`: not everything was measured. Either there was nothing to measure in this render (no
  positioned cue, a single variant: the row blocks nothing), or the eval could not measure what was
  there: it raised `EvalSkipped` with the reason (no transcription engine, no speaker-embedding
  engine), or one of its items or more could not be measured (the summary counts them).

A blocking row in `fail` or `error`, or skipped although there was something to measure, makes the
evals not pass: `--strict` then exits 1, and the reports and the command line say which rows and why.
A warning row never does.

The context holds the audio from the mix (render) or decoded from `dist/` (`eval --audio`); rows read
it through `EvalContext.segment_audio()` and `EvalContext.loop_seams()`, so they work in both.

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

from . import artifacts, intelligibility, loudness, spatial, speaker, timing
from .intelligibility import MAX_CER, MAX_DURATION_RATIO, MAX_MIX_CER_GAP_POINTS, MIN_DURATION_RATIO

REPORT_SCHEMA = "earscape.eval-report/1"
JSON_FILE = "eval-report.json"
MARKDOWN_FILE = "eval-report.md"
MAX_LISTED = 30  # failing items listed per row in the Markdown report
NOTHING_TO_MEASURE = "nothing to measure"


class EvalSkipped(Exception):
    """Raised by an eval that cannot measure what is there (no engine, for example). The message says why."""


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
class SegmentAudio:
    """A mastered segment as the evals read it: its audio, its timeline and its encoded file."""

    node: str
    variant: str
    audio: Any  # float32, (frames, 2), 48 kHz: the mix (render) or the decoded file (eval --audio)
    timeline: Any  # audio.timeline.Timeline: where the lines, cues and pauses are
    path: Path | None = None  # the file in dist/; its bytes key the transcript cache (evals/transcripts.py)


@dataclass
class EvalContext:
    """What the evals can read. Built by the render command after the encode stage, or by `eval --audio`."""

    story: Any  # score.model.Story
    plan: Any  # plan.Plan of what this render produced
    lock: Any  # lock.Lock
    cache: Any  # cache.AssetCache
    files: list[Any] = field(default_factory=list)  # export.encode.EncodedFile: segments, loops, clips
    clip_targets: dict[tuple[str, str], float] = field(default_factory=dict)  # (variant, ref) -> target LUFS
    mix: Any = None  # mix.StoryMix of the render: mastered segments, timelines and loops
    mixer: Any = None  # mix.Mixer, for rows that render one source alone (left and right)
    folder: Path | None = None  # dist/<story id>/, where the encoded files are
    decoded_segments: dict[tuple[str, str], SegmentAudio] = field(default_factory=dict)  # eval --audio, no mix
    decoded_loops: dict[str, Any] = field(default_factory=dict)  # eval --audio: scene id -> decoded rich loop
    transcriber: Any = None  # evals.transcripts.SegmentTranscriber (mix intelligibility)
    engines: Any = None  # engines.base.EngineRegistry: engines.yaml (speaker consistency looks for its engine)

    def files_of(self, kind: str) -> list[Any]:
        return [item for item in self.files if item.kind == kind]

    def segment_audio(self) -> dict[tuple[str, str], SegmentAudio]:
        """(scene id, variant) -> mastered segment: from the mix when there is one, else the decoded files."""
        if self.mix is None:
            return self.decoded_segments
        names = {(item.node, item.variant): item.name for item in self.files_of("segment")}
        found = {}
        for (node, variant), scene in self.mix.scenes.items():
            name = names.get((node, variant))
            path = self.folder / name if self.folder is not None and name else None
            found[(node, variant)] = SegmentAudio(node, variant, scene.audio, scene.timeline, path)
        return found

    def loop_seams(self) -> dict[str, float]:
        """Scene id -> loop seam score in dB (audio/loops.loop_seam_score) of every rich loop."""
        if self.mix is not None:
            return {node: loop.seam_db for node, loop in self.mix.loops.items()}
        from ..audio.loops import loop_seam_score

        return {node: loop_seam_score(audio) for node, audio in self.decoded_loops.items()}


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
    nothing_to_measure: bool = False  # skipped because this render has nothing this row measures

    @property
    def failed_items(self) -> list[EvalItem]:
        return [item for item in self.items if item.passed is False]

    @property
    def failed(self) -> bool:
        return self.status in ("fail", "error")

    @property
    def not_measured(self) -> bool:
        """Skipped although there was something to measure: not a pass (blocking rows stop `--strict`)."""
        return self.status == "skipped" and not self.nothing_to_measure

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "blocking": self.blocking,
            "threshold": self.threshold,
            "unit": self.unit,
            "status": self.status,
            "not_measured": self.not_measured,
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
        if value is None:
            detail = "no transcript: no transcription engine at the last generation"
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
        "mix_intelligibility",
        "Mix intelligibility",
        True,
        f"CER of the rich segment minus CER of the plain one <= {MAX_MIX_CER_GAP_POINTS:g} points per scene",
        "points",
        intelligibility.mix_intelligibility,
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
    AudioEval(
        "speaker_consistency",
        "Speaker consistency",
        False,
        f"speaker-embedding similarity >= {speaker.MIN_SIMILARITY:g} between takes of the same voice",
        "similarity",
        speaker.speaker_consistency,
        worst="min",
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
    if unit == "similarity":
        return f"{value:.2f}"
    return f"{value:.2f} {unit}"


def _first_line(exc: BaseException) -> str:
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


def evaluate(spec: AudioEval, context: EvalContext) -> EvalResult:
    """Run one row. An eval that crashes gives status `error` with the reason, instead of stopping the render."""
    head = (spec.id, spec.name, spec.blocking, spec.threshold, spec.unit)
    try:
        items = spec.run(context)
        notes = spec.notes(context) if spec.notes else []
    except EvalSkipped as exc:
        return EvalResult(*head, "skipped", f"not measured: {_first_line(exc)}", None)
    except Exception as exc:  # noqa: BLE001 (an eval bug must not lose the render)
        where = traceback.extract_tb(exc.__traceback__)[-1]
        summary = f"the eval crashed: {_first_line(exc)} ({Path(where.filename).name}:{where.lineno})"
        return EvalResult(*head, "error", summary, None)
    measured = [item for item in items if item.passed is not None]
    failed = [item for item in items if item.passed is False]
    unmeasured = [item for item in items if item.passed is None]
    worst = _worst(items, spec.worst)
    if failed:
        status = "fail"
        summary = f"{len(failed)} of {len(measured)} fail, worst {_format_value(worst, spec.unit)}"
    elif measured:
        # Every item must be measured to pass: an item that could not be measured is not a pass (PRD 6, "100%
        # pass"), so a row with one is `skipped` and, when blocking, keeps the evals from passing.
        status = "skipped" if unmeasured else "pass"
        summary = f"{len(measured)} measured, worst {_format_value(worst, spec.unit)}"
    else:
        status = "skipped"
        summary = NOTHING_TO_MEASURE
    if unmeasured:
        reason = next((item.detail for item in unmeasured if item.detail), "")
        missing = f"{len(unmeasured)} not measured" + (f": {reason}" if reason else "")
        summary = f"{summary}; {missing}" if measured else missing
    return EvalResult(*head, status, summary, worst, items, notes, nothing_to_measure=status == "skipped" and not items)


@dataclass
class EvalReport:
    rows: list[EvalResult]
    story_id: str = ""
    version: str = ""
    title: str = ""
    rendered_at: str = ""
    variants: list[str] = field(default_factory=list)
    only: str | None = None
    source: str = "render"  # the command that ran the evals: "render" or "eval --audio"
    evaluated_at: str = ""  # set by eval --audio: when the files of the render were evaluated again
    transcription: dict[str, Any] | None = None  # segment transcripts of mix intelligibility: engine, counts

    @property
    def blocking_failures(self) -> list[EvalResult]:
        return [row for row in self.rows if row.blocking and row.failed]

    @property
    def blocking_skipped(self) -> list[EvalResult]:
        """Blocking rows that could not measure what the render holds: they are not a pass."""
        return [row for row in self.rows if row.blocking and row.not_measured]

    @property
    def warnings(self) -> list[EvalResult]:
        return [row for row in self.rows if not row.blocking and row.failed]

    @property
    def passed(self) -> bool:
        """Every blocking eval was measured and passes."""
        return not self.blocking_failures and not self.blocking_skipped

    def verdict(self) -> str:
        """`pass`, `FAIL (ids)`, `SKIPPED (ids)` or both, for the last line of render and eval."""
        parts = []
        if self.blocking_failures:
            parts.append("FAIL (" + ", ".join(row.id for row in self.blocking_failures) + ")")
        if self.blocking_skipped:
            parts.append("SKIPPED (" + ", ".join(row.id for row in self.blocking_skipped) + ")")
        return "; ".join(parts) or "pass"

    def strict_reason(self) -> str:
        """Why `--strict` exits 1, or an empty string when it does not."""
        if self.blocking_failures:
            return "a blocking eval failed"
        if self.blocking_skipped:
            return "a blocking eval was skipped: it was not measured, so it does not pass"
        return ""

    def summary(self) -> dict[str, Any]:
        """The short form kept in render-report.json and shown on the review page."""
        blocking = [row for row in self.rows if row.blocking]
        return {
            "passed": self.passed,
            "blocking": len(blocking),
            "blocking_passed": sum(1 for row in blocking if row.status == "pass"),
            "blocking_failures": [row.id for row in self.blocking_failures],
            "blocking_skipped": [row.id for row in self.blocking_skipped],
            "warnings": [row.id for row in self.warnings],
            "skipped": [row.id for row in self.rows if row.status == "skipped"],
            "rows": {row.id: row.status for row in self.rows},
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema": REPORT_SCHEMA,
            "story": {"id": self.story_id, "title": self.title, "version": self.version},
            "rendered_at": self.rendered_at,
            "source": self.source,
            "evaluated_at": self.evaluated_at or None,
            "scope": {"variants": self.variants, "only": self.only},
            **self.summary(),
            "transcription": self.transcription,
            "rows": [row.to_dict() for row in self.rows],
        }

    def lines(self) -> list[str]:
        """One line per row for the terminal. A skipped blocking row says that it is not a pass."""
        lines = []
        for row in self.rows:
            kind = "blocking" if row.blocking else "warning"
            if row.blocking and row.not_measured:
                kind = "blocking, not a pass"
            lines.append(f"eval: {row.name}: {row.status} ({kind}): {row.summary}")
            if row.failed:
                for item in row.failed_items[:5]:
                    lines.append(f"eval:   {item.what}: {_format_value(item.value, row.unit)} {item.detail}".rstrip())
                if len(row.failed_items) > 5:
                    lines.append(f"eval:   and {len(row.failed_items) - 5} more in eval-report.md")
        return lines

    def _header(self) -> list[str]:
        scope = " and ".join(self.variants) or "none"
        if self.only:
            scope += f", only node `{self.only}` and the nodes it needs"
        line = f"Rendered {self.rendered_at}. Variants: {scope}."
        if self.evaluated_at:
            line += f" Evaluated again {self.evaluated_at} with `immerscore {self.source}`, from the files in dist/."
        out = [line]
        if self.transcription and self.transcription.get("engine"):
            stt = self.transcription
            out += [
                "",
                f"Segment transcripts: {stt['engine']} ({stt.get('model')}), {stt.get('transcribed', 0)} transcribed, "
                f"{stt.get('cached', 0)} from the cache.",
            ]
        return out

    def to_markdown(self) -> str:
        verdict = "pass" if self.passed else ("fail" if self.blocking_failures else "incomplete")
        blocking = [row for row in self.rows if row.blocking]
        out = [
            f"# Eval report: {self.title or self.story_id} {self.version}".rstrip(),
            "",
            *self._header(),
            "",
            f"Result: **{verdict}**. {sum(1 for row in blocking if row.status == 'pass')} of {len(blocking)} "
            f"blocking evals pass, {len(self.blocking_failures)} fail, {len(self.blocking_skipped)} skipped, "
            f"{len(self.warnings)} warnings.",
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
            out += ["", "## Skipped", ""]
            if self.blocking_skipped:
                out += [
                    "A skipped blocking eval is not a pass: the result stays incomplete until it is measured.",
                    "",
                ]
            for row in skipped:
                kind = "blocking" if row.blocking else "warning"
                out.append(f"- {row.name} ({kind}): {row.summary}")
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
    """Run every row of `evals` (default AUDIO_EVALS). `details` fill the report header (story_id, ...).

    The segment transcriber of the context (if any) is not closed here: the caller owns it.
    """
    rows = [evaluate(spec, context) for spec in (AUDIO_EVALS if evals is None else evals)]
    report = EvalReport(rows=rows, **details)
    if context.transcriber is not None and report.transcription is None:
        report.transcription = dict(context.transcriber.stats)
    return report
