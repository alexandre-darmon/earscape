"""`immerscore eval <story> --audio`: the audio evals of PRD 16.1 again, on the last render.

Usage (the command line does this):

    from immerscore.evals.last_render import LastRenderError, evaluate_last_render
    run = evaluate_last_render(Path("stories/ep00-la-crue"), forced="fake", strict=False, say=print)
    run.exit_code                     # 0, or 1 with strict=True when a blocking eval fails or is skipped

Nothing is generated or mixed. The command reads what the last `immerscore render` left:

- `dist/<story id>/manifest.json` and every file it names. Each file is decoded and measured again
  (integrated loudness, true peak with 4x oversampling, samples at full scale), so the verdict is about
  the files that `publish` uploads. Segments keep their decoded audio for the silence gaps and mix
  intelligibility rows, and loops for the loop seam.
- The cache and the lock: chosen takes and their scores (line intelligibility and duration), the takes
  that the left and right eval renders alone, and the timelines (where lines, cues and pauses are).
- `.cache/immerscore/evals/<story id>.json`: the loudness target of each talk clip, keyed by file name.
  Only the mix can measure it (the dialogue stem of the preceding scene), so render writes it there.
  Render also records, for each file it encodes, a short hash of what the mix was made from
  (story.score.md, cast.yaml, engines.yaml and the lock): a position, a volume or a pick changes no
  asset key and no text, but the files no longer match the story, and the left and right row would
  judge positions the files do not have.
- `.cache/immerscore/transcripts/`: segment transcripts. render and this command share them, so the
  same files are never transcribed twice.

It stops with exit code 1 (LastRenderError) when there is no render yet, when the last render used
another engine setting (`--engine fake` or not), or when the render no longer matches the story: a
scene's text changed, a node was added or removed, a take is missing from the cache, a file is
missing from dist/, or story.score.md, cast.yaml, engines.yaml or the lock changed since the files
were mixed. Render again first (it reuses every take and file that did not change). It writes
eval-report.json and eval-report.md like render does (render-report.json and review.html keep what
the render wrote) and prints the same summary.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .. import paths

CLIP_TARGETS_SCHEMA = "earscape.eval-cache/1"
MAX_PROBLEMS_SHOWN = 8

Say = Callable[[str], None]


class LastRenderError(RuntimeError):
    """`eval --audio` cannot run. The message says why and what to do."""


@dataclass
class AudioEvalRun:
    report: Any  # evals.report.EvalReport
    exit_code: int
    written: list[Path] = field(default_factory=list)


# Clip targets, written by render ---------------------------------------------------------------------------------


def clip_targets_path(root: Path, story_id: str) -> Path:
    return paths.cache_dir(Path(root)) / "evals" / f"{story_id}.json"


def render_inputs(root: Path, folder: Path, lock_file: Path) -> dict[str, str]:
    """Short SHA-256 of each file a mix is made from: the partition, the cast, engines.yaml and the lock."""

    def digest(path: Path) -> str:
        try:
            data = Path(path).read_bytes()
        except OSError:
            data = b""  # a lock that does not exist yet
        return hashlib.sha256(data).hexdigest()[:16]

    return {
        "story.score.md": digest(Path(folder) / "story.score.md"),
        "cast.yaml": digest(Path(folder) / "cast.yaml"),
        "engines.yaml": digest(Path(root) / "engines.yaml"),
        Path(lock_file).name: digest(lock_file),
    }


def save_clip_targets(
    root: Path,
    story_id: str,
    out: Path,
    files: list[Any],
    targets: dict[tuple[str, str], float],
    inputs: dict[str, str] | None = None,
) -> Path:
    """Keep the loudness target of every encoded talk clip and the inputs of every encoded file (`render_inputs`),
    by file name, for `eval --audio`.

    Entries of earlier renders stay while their file is still in `out` (a `render --only` keeps the
    other files), and are dropped once it is gone.
    """
    import math

    from ..cache import write_text

    path = clip_targets_path(root, story_id)
    known, mixed_from = _read_eval_cache(root, story_id)
    for item in files:
        target = targets.get((item.variant, item.ref or "")) if item.kind == "clip" else None
        if target is not None and math.isfinite(target):
            known[item.name] = round(float(target), 4)
        if inputs is not None:
            mixed_from[item.name] = dict(inputs)
    known = {name: value for name, value in sorted(known.items()) if (Path(out) / name).is_file()}
    mixed_from = {name: value for name, value in sorted(mixed_from.items()) if (Path(out) / name).is_file()}
    data = {"schema": CLIP_TARGETS_SCHEMA, "clip_targets": known, "inputs": mixed_from}
    write_text(path, json.dumps(data, indent=1) + "\n")
    return path


def _read_eval_cache(root: Path, story_id: str) -> tuple[dict[str, float], dict[str, dict[str, str]]]:
    """(clip targets, inputs) by file name, from `.cache/immerscore/evals/<story id>.json` (empty when unknown)."""
    try:
        data = json.loads(clip_targets_path(root, story_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, {}
    if not isinstance(data, dict) or data.get("schema") != CLIP_TARGETS_SCHEMA:
        return {}, {}
    targets = data.get("clip_targets") if isinstance(data.get("clip_targets"), dict) else {}
    inputs = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
    return (
        {str(name): float(value) for name, value in targets.items() if isinstance(value, int | float)},
        {str(name): dict(value) for name, value in inputs.items() if isinstance(value, dict)},
    )


def load_clip_targets(root: Path, story_id: str) -> dict[str, float]:
    """File name -> target LUFS of the talk clips of the last renders (empty when unknown)."""
    return _read_eval_cache(root, story_id)[0]


def load_inputs(root: Path, story_id: str) -> dict[str, dict[str, str]]:
    """File name -> `render_inputs` of the render that encoded it (empty when unknown)."""
    return _read_eval_cache(root, story_id)[1]


def changed_inputs(names: list[str], recorded: dict[str, dict[str, str]], current: dict[str, str]) -> list[str]:
    """Why files of the manifest were mixed from other inputs than the story, cast, engines.yaml and lock of now."""
    problems = []
    unknown = [name for name in names if name not in recorded]
    if unknown:
        problems.append(f"{len(unknown)} files of dist/ have no record of what they were mixed from")
    changed = sorted(
        {
            field
            for name in names
            if name in recorded
            for field, value in current.items()
            if recorded[name].get(field) != value
        }
    )
    if changed:
        problems.append(f"{', '.join(changed)} changed since the files in dist/ were mixed")
    return problems


# The command ------------------------------------------------------------------------------------------------------


def evaluate_last_render(folder: Path, forced: str | None = None, strict: bool = False, say: Say = print):
    """Run every audio eval on the last render of a story. Raises LastRenderError (exit code 1)."""
    from ..audio import spatial
    from ..cache import AssetCache
    from ..engines.base import EngineError, EngineRegistry, load_config
    from ..export.encode import EncodeError, EncodeIndex, Encoder
    from ..export.manifest import MANIFEST_FILE, read_manifest
    from ..lock import Lock, LockError, lock_path
    from ..mix import Mixer, MixError
    from ..plan import PlanError, plan_story
    from ..render import REPORT_FILE, RenderError, _parse, display_path
    from .report import EvalContext, SegmentAudio, run_audio_evals
    from .transcripts import SegmentTranscriber

    folder = Path(folder)
    story_arg = display_path(folder)
    try:
        story, root, _ = _parse(folder)
    except RenderError as exc:
        raise LastRenderError(str(exc)) from exc
    story_id = story.front.id
    out = root / "dist" / story_id
    manifest = read_manifest(out / MANIFEST_FILE)
    if manifest is None or (manifest.get("story") or {}).get("id") != story_id:
        raise LastRenderError(
            f"no render of {story_id} in {display_path(out)} yet: run immerscore render {story_arg} first"
        )
    _check_engine_setting(out / REPORT_FILE, forced, story_arg)
    variants = [variant for variant in ("plain", "rich") if variant in (manifest.get("variants") or [])]
    say(
        f"eval: {story_id} {story.front.version}: last render {manifest['story'].get('rendered_at')}, "
        f"{' and '.join(variants)}"
    )

    try:
        registry = EngineRegistry.from_root(root, forced)
        plan = plan_story(story, root, registry, tuple(variants))
        lock = Lock.load(lock_path(root, folder, story_id, forced))
    except (PlanError, EngineError, LockError) as exc:
        raise LastRenderError(f"plan: {exc}") from exc
    cache = AssetCache(root)
    from ..export.manifest import referenced_files

    current = render_inputs(root, folder, lock.path)
    problems = changed_inputs(sorted(referenced_files(manifest)), load_inputs(root, story_id), current)
    problems += stale_reasons(story, plan, lock, cache, manifest, out, variants)
    if problems:
        shown = problems[:MAX_PROBLEMS_SHOWN]
        if len(problems) > len(shown):
            shown.append(f"and {len(problems) - len(shown)} more")
        raise LastRenderError(
            "\n".join(
                [
                    "the last render does not match the story and the cache any more:",
                    *[f"  {problem}" for problem in shown],
                    f"run immerscore render {story_arg} first",
                ]
            )
        )
    try:
        encoder = Encoder.find()
    except EncodeError as exc:
        raise LastRenderError(f"decode: {exc}") from exc

    warnings: list[str] = []
    spatializer = spatial.spatializer_from_config(load_config(root), root, warnings.append)
    mixer = Mixer(story, plan, lock, cache, spatializer)
    index = EncodeIndex.load(paths.cache_dir(root) / "encoded" / f"{story_id}.json")
    files, decoded = measure_files(manifest, out, encoder, index.files)
    try:
        segments = {
            (item.node, item.variant): SegmentAudio(
                item.node, item.variant, decoded[item.name], mixer.timeline(item.node, item.variant), out / item.name
            )
            for item in files
            if item.kind == "segment"
        }
    except MixError as exc:
        raise LastRenderError(f"timeline: {exc}; run immerscore render {story_arg} first") from exc
    loops = {item.node: decoded[item.name] for item in files if item.kind == "loop"}
    by_name = load_clip_targets(root, story_id)
    clip_targets = {
        (item.variant, item.ref or ""): by_name[item.name]
        for item in files
        if item.kind == "clip" and item.name in by_name
    }
    say(f"eval: decoded and measured {len(files)} files of {display_path(out)}")

    transcriber = SegmentTranscriber(registry, root, plan.lang)
    context = EvalContext(
        story=story,
        plan=plan,
        lock=lock,
        cache=cache,
        files=files,
        clip_targets=clip_targets,
        mixer=mixer,
        folder=out,
        decoded_segments=segments,
        decoded_loops=loops,
        transcriber=transcriber,
        engines=registry,
    )
    try:
        report = run_audio_evals(
            context,
            story_id=story_id,
            version=story.front.version,
            title=story.front.title,
            rendered_at=str(manifest["story"].get("rendered_at") or ""),
            variants=variants,
            source="eval --audio",
            evaluated_at=_now(),
        )
    finally:
        transcriber.close()
    written = report.write(out)
    for line in report.lines():
        say(line)
    for warning in warnings:
        say(f"eval: warning: {warning}")
    for path in written:
        say(f"wrote {display_path(path)}")
    say(f"eval: blocking evals: {report.verdict()}")
    exit_code = 1 if strict and not report.passed else 0
    if exit_code:
        say(f"eval: --strict: {report.strict_reason()}")
    return AudioEvalRun(report, exit_code, written)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _check_engine_setting(report_path: Path, forced: str | None, story_arg: str) -> None:
    """The evals read the lock and the cache of the render's engine setting: they must be the same."""
    try:
        used = json.loads(report_path.read_text(encoding="utf-8"))["command"].get("engine")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return  # no render report: nothing to compare with
    if used == forced:
        return
    if used:
        raise LastRenderError(
            f"the last render used --engine {used}: run immerscore --engine {used} eval {story_arg} --audio"
        )
    raise LastRenderError(
        f"the last render used the engines of engines.yaml, not --engine {forced}: run immerscore eval "
        f"{story_arg} --audio without it (and without IMMERSCORE_ENGINE)"
    )


def stale_reasons(
    story: Any, plan: Any, lock: Any, cache: Any, manifest: dict[str, Any], out: Path, variants: list[str]
) -> list[str]:
    """Why the files in dist/ no longer describe the story, the lock and the cache (empty when they do)."""
    from ..export.manifest import AudioIndex, referenced_files
    from ..generate import chosen_take
    from ..score.model import Scene

    problems = []
    rendered_nodes = set(manifest.get("nodes") or {})
    if rendered_nodes != set(story.nodes):
        added = sorted(set(story.nodes) - rendered_nodes)
        removed = sorted(rendered_nodes - set(story.nodes))
        problems.append(f"nodes changed since the render (new: {added or 'none'}, removed: {removed or 'none'})")
    index = AudioIndex.from_manifest(manifest)
    for node in story.nodes.values():
        if not isinstance(node, Scene):
            continue
        for variant in variants:
            if (node.id, variant) not in index.segments:
                problems.append(f"{node.id} ({variant}): no segment in manifest.json")
                continue
            heard = [caption.get("text") for caption in index.captions.get((node.id, variant)) or []]
            if heard != [line.text for line in node.lines]:
                problems.append(f"{node.id} ({variant}): the text changed since the render")
    for asset in plan.assets.values():
        if chosen_take(asset, lock, cache) is None:
            problems.append(f"{asset.ref} ({asset.key}): no take in the cache")
    for name in sorted(referenced_files(manifest)):
        if not (Path(out) / name).is_file():
            problems.append(f"{name}: missing from {Path(out).name}/")
    return problems


def measure_files(
    manifest: dict[str, Any], out: Path, encoder: Any, known: dict[str, dict[str, Any]]
) -> tuple[list[Any], dict[str, Any]]:
    """Decode and measure every segment, loop and clip of the manifest.

    Returns `EncodedFile` records (the rows of evals/loudness.py and evals/artifacts.py read them, as
    after render's encode stage) and the decoded audio of the segments and loops, by file name. The
    ceiling of a file that encode limited again is read from the encode index (`known`).
    """
    from ..audio.io import SR
    from ..export.encode import EncodedFile, workers
    from ..export.manifest import AudioIndex

    index = AudioIndex.from_manifest(manifest)
    wanted: list[tuple[str, str, str, str | None, dict[str, Any]]] = []
    wanted += [("segment", node, variant, None, ref) for (node, variant), ref in index.segments.items()]
    wanted += [("loop", node, "rich", None, ref) for node, ref in index.loops.items()]
    wanted += [("clip", ref.split(":")[0], variant, ref, audio) for (ref, variant), audio in index.clips.items()]

    def run(entry: tuple[str, str, str, str | None, dict[str, Any]]) -> tuple[Any, Any]:
        kind, node, variant, ref, audio_ref = entry
        name = str(audio_ref["src"])
        path = Path(out) / name
        audio = _decode(path, encoder)
        lufs, true_peak, sample_peak, clipped = measure_audio(audio, loop=kind == "loop")
        stored = known.get(name) or {}
        record = EncodedFile(
            name=name,
            kind=kind,
            node=node,
            variant=variant,
            ref=ref,
            duration=float(audio_ref.get("duration") or audio.shape[0] / SR),
            bytes=path.stat().st_size,
            reused=True,
            true_peak_dbtp=true_peak,
            lufs=lufs,
            sample_peak_dbfs=sample_peak,
            clipped_samples=clipped,
            ceiling_dbtp=stored.get("ceiling_dbtp"),
            attempts=int(stored.get("attempts", 1)),
        )
        return record, (audio if kind in ("segment", "loop") else None)

    with ThreadPoolExecutor(max_workers=workers()) as pool:
        results = list(pool.map(run, wanted))
    files = [record for record, _ in results]
    decoded = {record.name: audio for record, audio in results if audio is not None}
    return files, decoded


def _decode(path: Path, encoder: Any) -> Any:
    if path.suffix == ".flac":
        import soundfile

        audio, _ = soundfile.read(str(path), dtype="float32", always_2d=True)
        return audio
    return encoder.decode(path, 2)


def measure_audio(audio: Any, loop: bool = False) -> tuple[float | None, float | None, float | None, int]:
    """(integrated LUFS, true peak dBTP, sample peak dBFS, samples at full scale); None for silence.

    A loop's true peak is also measured across its loop point (its end followed by its start), as encode does.
    """
    import math

    import numpy as np

    from ..audio import master
    from ..audio.io import as_frames

    data = as_frames(audio)
    if loop and data.shape[0]:
        edge = min(64, data.shape[0])
        peak_audio = np.concatenate([data[data.shape[0] - edge :], data, data[:edge]])
    else:
        peak_audio = data

    def finite(value: float) -> float | None:
        return float(value) if math.isfinite(value) else None

    peak = float(np.max(np.abs(data))) if data.size else 0.0
    return (
        finite(master.integrated_lufs(data)),
        finite(master.true_peak_dbtp(peak_audio)),
        20.0 * math.log10(peak) if peak > 0 else None,
        int(np.count_nonzero(np.abs(data) >= 1.0)),
    )
