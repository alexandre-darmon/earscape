"""`immerscore render`: parse, plan, generate, mix, encode, evaluate, export (PRD 13.1).

Usage (the command line does this):

    from immerscore.render import RenderOptions, render_story
    result = render_story(Path("stories/ep00-la-crue"), RenderOptions(forced="fake"), say=print)
    result.exit_code                  # 0, or 1 with --strict when a blocking eval fails

Stages, each timed in `render-report.json`:

1. parse: read and validate the story (`immerscore check`); any error stops the render.
2. plan: every asset of the requested variants (all nodes, so the review page and the licenses see
   the whole story) and, with `--only NODE`, the assets of that node and of the scene before it.
3. generate: missing takes, scores, automatic picks; the lock is saved (and pruned with `--prune`,
   against a plan of both variants).
4. mix: segments, rich loops and talk clips (`immerscore.mix`).
5. encode: AAC segments and clips, FLAC loops, content-hashed names (`export/encode.py`); the takes
   and casting candidates of the review page under `review/`.
6. eval: the audio evals of `evals/report.py`, written to eval-report.json and eval-report.md. Whole
   segments are transcribed for mix intelligibility (`evals/transcripts.py`, cached by audio content),
   and the talk clip targets are kept in the cache for `immerscore eval --audio` (`evals/last_render.py`).
7. export: manifest.json (validated by the schema before it is written), review.html, then
   render-report.json. Encoded files of the story that the new manifest no longer uses are removed.

`--only NODE` mixes that node (and the scene before a choice or talk node, whose dialogue sets the
level of its clips) and updates their entries in the existing manifest; the other nodes keep their
files. Without an existing manifest, nothing is written to manifest.json: render the whole story once.

Outputs go to `<root>/dist/<story id>/`. With the forced fake engine the lock is in `.cache/`, so a
fake render never changes a file of the story folder.
"""

from __future__ import annotations

import json
import os
import platform
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

from . import paths

STAGES = ("parse", "plan", "generate", "mix", "encode", "eval", "export")
REPORT_SCHEMA = "earscape.render-report/1"
REPORT_FILE = "render-report.json"

Say = Callable[[str], None]


class RenderError(RuntimeError):
    """The render stopped. The message says why and what to do."""


@dataclass
class RenderOptions:
    variants: tuple[str, ...] = ("plain", "rich")
    only: str | None = None
    takes: int = 2
    cue_takes: int = 1
    no_generate: bool = False
    prune: bool = False
    strict: bool = False
    forced: str | None = None  # "fake" with --engine fake or IMMERSCORE_ENGINE=fake


@dataclass
class RenderResult:
    out: Path
    manifest: Path | None
    review: Path
    eval_report: Any  # evals.report.EvalReport
    report: dict[str, Any]
    exit_code: int
    written: list[Path] = field(default_factory=list)


def variants_of(choice: str) -> tuple[str, ...]:
    """`--variant plain|rich|both` as a tuple of variants."""
    return ("plain", "rich") if choice == "both" else (choice,)


def display_path(path: Path) -> str:
    """A path relative to the working directory when possible, so printed paths stay short."""
    try:
        return str(Path(path).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# Observability --------------------------------------------------------------------------------------------------


class _Meter:
    """Stage timings and peak memory of this process."""

    def __init__(self) -> None:
        self.seconds: dict[str, float] = {}
        self.peak_mb = 0.0
        self.started = perf_counter()

    def sample(self) -> None:
        import psutil

        self.peak_mb = max(self.peak_mb, psutil.Process().memory_info().rss / 1e6)
        try:
            import resource

            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            # Linux reports kilobytes, macOS bytes.
            self.peak_mb = max(self.peak_mb, peak / 1e6 if sys.platform == "darwin" else peak / 1e3)
        except (ImportError, OSError, ValueError):
            pass

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        started = perf_counter()
        try:
            yield
        finally:
            self.seconds[name] = round(perf_counter() - started, 3)
            self.sample()

    @property
    def total(self) -> float:
        return round(perf_counter() - self.started, 3)


# The render -----------------------------------------------------------------------------------------------------


def render_story(folder: Path, options: RenderOptions, say: Say = print) -> RenderResult:
    """Render a story folder. Raises RenderError when a stage cannot finish."""
    from .cache import AssetCache
    from .engines.base import EngineError, EngineRegistry, load_config
    from .export.encode import EncodeError, Encoder
    from .generate import GenerationError, generate_assets
    from .lock import Lock, LockError, lock_path
    from .mix import MixError, mix_story, nodes_to_mix
    from .plan import VARIANTS, PlanError, plan_story

    meter = _Meter()
    folder = Path(folder)
    story_arg = display_path(folder)
    warnings: list[str] = []
    fallbacks: list[dict[str, Any]] = []

    with meter.stage("parse"):
        story, root, check_warnings = _parse(folder)
    say(f"render: {story.front.id} {story.front.version}: check passed, {check_warnings} warnings")
    out = root / "dist" / story.front.id
    cache = AssetCache(root)
    rendered_at = _now()

    with meter.stage("plan"):
        try:
            registry = EngineRegistry.from_root(root, options.forced)
            full_plan = plan_story(story, root, registry, options.variants)
            mixed_nodes: list[str] | None = None
            work_plan = full_plan
            if options.only:
                if options.only not in story.nodes:
                    raise PlanError(f"unknown node '{options.only}' (nodes: {', '.join(story.nodes)})")
                mixed_nodes = nodes_to_mix(story, [options.only])
                work_plan = plan_story(story, root, registry, options.variants, nodes=mixed_nodes)
            lock = Lock.load(lock_path(root, folder, story.front.id, options.forced))
        except (PlanError, EngineError, LockError) as exc:
            raise RenderError(f"plan: {exc}") from exc
        try:
            encoder = Encoder.find()  # before any long work: a missing ffmpeg stops the render now
        except EncodeError as exc:
            raise RenderError(f"encode: {exc}") from exc
    lines = sum(1 for asset in work_plan.assets.values() if asset.kind == "line")
    scope = f", only {', '.join(mixed_nodes)}" if mixed_nodes else ""
    say(
        f"plan: {len(work_plan.assets)} assets ({lines} spoken, {len(work_plan.assets) - lines} cues) "
        f"for {' and '.join(work_plan.variants)}{scope}"
    )

    with meter.stage("generate"):
        try:
            generation = generate_assets(
                work_plan,
                root=root,
                registry=registry,
                lock=lock,
                takes=options.takes,
                cue_takes=options.cue_takes,
                no_generate=options.no_generate,
                progress=say,
                save_lock=False,
            )
        except (GenerationError, EngineError) as exc:
            raise RenderError(f"generate: {exc}") from exc
        pruned: list[str] = []
        if options.prune:
            try:
                every = plan_story(story, root, registry, VARIANTS)
            except (PlanError, EngineError) as exc:
                raise RenderError(f"--prune: cannot plan both variants: {exc}") from exc
            pruned = lock.prune(every.keys())
        generation.lock_written = lock.save()
    for line in generation.summary_lines():
        say(line)
    if pruned:
        say(f"generate: --prune removed {len(pruned)} lock entries: {', '.join(pruned)}")
    if generation.lock_written:
        say(f"wrote {display_path(lock.path)}")
    warnings += generation.warnings
    fallbacks += [{"stage": "generate", **item} for item in generation.fallbacks]
    if not generation.ok:
        failed = "; ".join(f"{item['ref']} ({item['key']}): {item['reason']}" for item in generation.failed[:5])
        raise RenderError(f"generate: {len(generation.failed)} assets have no take: {failed}")

    with meter.stage("mix"):
        from .audio import spatial

        try:
            spatializer = spatial.spatializer_from_config(load_config(root), root, warnings.append)
            mixed = mix_story(
                story,
                work_plan,
                lock,
                root,
                cache=cache,
                spatializer=spatializer,
                variants=options.variants,
                nodes=[options.only] if options.only else None,
                progress=say,
            )
        except (MixError, EngineError) as exc:
            raise RenderError(f"mix: {exc}") from exc

    with meter.stage("encode"):
        encoded, review_media = _encode(story, full_plan, mixed, cache, out, root, encoder, say)
    if encoder.codec != "aac_at":
        fallbacks.append(
            {"stage": "encode", "from": "aac_at", "to": encoder.codec, "reason": "aac_at is not in this ffmpeg"}
        )
    new_files = sum(1 for item in encoded if not item.reused)
    counts = {kind: sum(1 for item in encoded if item.kind == kind) for kind in ("segment", "loop", "clip")}
    say(
        f"encode: {counts['segment']} segments, {counts['loop']} loops, {counts['clip']} clips "
        f"({new_files} new, {len(encoded) - new_files} unchanged) with {encoder.codec}; "
        f"{len(review_media['takes'])} takes for the review page"
    )

    with meter.stage("eval"):
        from .evals.last_render import render_inputs, save_clip_targets
        from .evals.report import EvalContext, run_audio_evals
        from .evals.transcripts import SegmentTranscriber

        clip_targets = {key: clip.target_lufs for key, clip in mixed.clips.items()}
        transcriber = SegmentTranscriber(registry, root, work_plan.lang)
        context = EvalContext(
            story=story,
            plan=work_plan,
            lock=lock,
            cache=cache,
            files=encoded,
            clip_targets=clip_targets,
            mix=mixed,
            mixer=mixed.mixer,
            folder=out,
            transcriber=transcriber,
            engines=registry,
        )
        try:
            evals = run_audio_evals(
                context,
                story_id=story.front.id,
                version=story.front.version,
                title=story.front.title,
                rendered_at=rendered_at,
                variants=list(work_plan.variants),
                only=options.only,
            )
        finally:
            transcriber.close()  # the transcription model, if one was loaded, leaves memory before export
        inputs = render_inputs(root, folder, lock.path)  # what these files are mixed from (`eval --audio`)
        save_clip_targets(root, story.front.id, out, encoded, clip_targets, inputs)  # read by `eval --audio`
        written = evals.write(out)
    for line in evals.lines():
        say(line)

    with meter.stage("export"):
        manifest_path, review_path, removed, more = _export(
            story=story,
            folder=folder,
            root=root,
            out=out,
            registry=registry,
            full_plan=full_plan,
            lock=lock,
            cache=cache,
            mixed=mixed,
            encoded=encoded,
            review_media=review_media,
            evals=evals,
            options=options,
            story_arg=story_arg,
            rendered_at=rendered_at,
            warnings=warnings,
        )
        written = [*more, *written]
    for warning in warnings:
        say(f"render: warning: {warning}")

    report = _render_report(
        story=story,
        options=options,
        rendered_at=rendered_at,
        meter=meter,
        generation=generation,
        mixed=mixed,
        encoded=encoded,
        encoder=encoder,
        review_media=review_media,
        evals=evals,
        out=out,
        warnings=warnings,
        fallbacks=fallbacks,
        removed=removed,
        pruned=pruned,
    )
    from .cache import write_text

    report_path = out / REPORT_FILE
    write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    written.append(report_path)
    for path in written:
        say(f"wrote {display_path(path)}")
    if removed:
        say(f"render: removed {len(removed)} files of earlier renders from {display_path(out)}")
    published = report["sizes"]["published_mb"]
    say(
        f"render: done in {report['total_seconds']:.1f} s; blocking evals: {evals.verdict()}; "
        f"{published:.1f} MB to publish; review: {display_path(review_path)}"
    )
    exit_code = 1 if options.strict and not evals.passed else 0
    if exit_code:
        say(f"render: --strict: {evals.strict_reason()}")
    return RenderResult(out, manifest_path, review_path, evals, report, exit_code, written)


# Stages -----------------------------------------------------------------------------------------------------


def _parse(folder: Path) -> tuple[Any, Path, int]:
    """Validate the story. Returns (story, repository root, number of warnings). Raises RenderError."""
    from .engines.base import EngineError, EngineRegistry
    from .score.validate import DEFAULT_TTS_ENGINES, check_story

    if not folder.is_dir():
        raise RenderError(f"story folder not found: {folder}")
    root = paths.find_root(folder)
    if root is None:
        raise RenderError(f"engines.yaml not found in {folder} or its parents")
    try:
        listed = EngineRegistry.from_root(root).order("tts")
    except (EngineError, OSError, ValueError):
        listed = []
    result = check_story(folder, list(dict.fromkeys([*listed, *DEFAULT_TTS_ENGINES])))
    if result.errors:
        lines = [finding.format() for finding in result.errors]
        raise RenderError(
            "\n".join([*lines, f"render stopped: the story has {len(lines)} errors (immerscore check {folder})"])
        )
    if not result.story.front.id:
        raise RenderError("the story has no id in its front matter")
    return result.story, root, len(result.warnings)


def _encode(story: Any, full_plan: Any, mixed: Any, cache: Any, out: Path, root: Path, encoder: Any, say: Say):
    """Encode segments, loops and clips into `out`, and the review takes and casting candidates."""
    from .export.encode import EncodeError, Output, ReviewAudio, encode_outputs, encode_review_audio
    from .export.review import REVIEW_DIR

    try:
        outputs = [Output.segment(node, variant, scene.audio) for (node, variant), scene in mixed.scenes.items()]
        outputs += [Output.loop(node, loop.audio) for node, loop in mixed.loops.items()]
        outputs += [Output.clip(clip.node, ref, variant, clip.audio) for (variant, ref), clip in mixed.clips.items()]
        index_path = paths.cache_dir(root) / "encoded" / f"{story.front.id}.json"
        encoded = encode_outputs(outputs, out, encoder, index_path, progress=say)

        takes: list[ReviewAudio] = []
        take_keys: list[tuple[str, int]] = []
        for asset in full_plan.assets.values():
            for take in cache.takes(asset.kind, asset.key):
                takes.append(
                    ReviewAudio(cache.take_path(asset.kind, asset.key, take), f"{asset.key}.take-{take}", asset.kind)
                )
                take_keys.append((asset.key, take))
        casting, casting_items = _casting_sources(root, story.front.id)
        names = encode_review_audio([*takes, *casting_items], out / REVIEW_DIR, encoder)
    except EncodeError as exc:
        raise RenderError(f"encode: {exc}") from exc
    take_files = {key: f"{REVIEW_DIR}/{names[item.source]}" for key, item in zip(take_keys, takes, strict=True)}
    _link_casting(casting, names)
    return encoded, {"takes": take_files, "casting": casting}


def _link_casting(casting: list[dict[str, Any]], names: dict[Path, str]) -> None:
    """Replace the WAV path of each casting candidate by its encoded file under review/."""
    from .export.review import REVIEW_DIR

    for group in casting:
        for candidate in group["candidates"]:
            source = candidate.pop("source")
            candidate["src"] = f"{REVIEW_DIR}/{names[source]}" if source in names else None


def update_review_casting(folder: Path, story: Any, root: Path) -> Path:
    """Write the casting candidates into `dist/<story id>/review.html` (`immerscore cast`, PRD 13.2).

    The other sections of an existing page are kept as the last render wrote them. Without a page, a
    page with only the casting section is written: a render stops while a voice is still TODO, so the
    owner must be able to hear the candidates before any render. Raises RenderError without ffmpeg.
    """
    from .export.encode import EncodeError, Encoder, encode_review_audio
    from .export.review import REVIEW_DIR, REVIEW_FILE, empty_review_data, read_review_data, write_review

    out = Path(root) / "dist" / story.front.id
    path = out / REVIEW_FILE
    data = read_review_data(path) or empty_review_data(story, display_path(folder))
    try:
        casting, items = _casting_sources(Path(root), story.front.id)
        names = encode_review_audio(items, out / REVIEW_DIR, Encoder.find())
    except EncodeError as exc:
        raise RenderError(f"review.html not updated: {exc}") from exc
    _link_casting(casting, names)
    data["casting"] = casting
    return write_review(path, data)


def _casting_sources(root: Path, story_id: str) -> tuple[list[dict[str, Any]], list[Any]]:
    """Casting candidates of `immerscore cast` (`.cache/immerscore/casting/<story id>/<NAME>/casting.json`)."""
    from .export.encode import ReviewAudio

    folder = paths.cache_dir(root) / "casting" / story_id
    groups: list[dict[str, Any]] = []
    items: list[Any] = []
    if not folder.is_dir():
        return groups, items
    for index_path in sorted(folder.glob("*/casting.json")):
        try:
            data = json.loads(index_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        name = str(data.get("name") or index_path.parent.name)
        candidates = []
        for item in data.get("candidates") or []:
            wav = index_path.parent / str(item.get("file") or "")
            if not item.get("file") or not wav.is_file():
                continue
            stem = Path(str(item["file"])).stem
            items.append(ReviewAudio(wav, f"casting/{index_path.parent.name}/{stem}", "line"))
            candidates.append({"voice": item.get("voice"), "duration": item.get("duration"), "source": wav})
        groups.append(
            {
                "name": name,
                "engine": data.get("engine"),
                "text": data.get("text"),
                "style": data.get("style"),
                "candidates": candidates,
            }
        )
    return groups, items


def _export(
    *,
    story: Any,
    folder: Path,
    root: Path,
    out: Path,
    registry: Any,
    full_plan: Any,
    lock: Any,
    cache: Any,
    mixed: Any,
    encoded: list[Any],
    review_media: dict[str, Any],
    evals: Any,
    options: RenderOptions,
    story_arg: str,
    rendered_at: str,
    warnings: list[str],
) -> tuple[Path | None, Path, list[str], list[Path]]:
    """Write manifest.json and review.html, remove files of earlier renders. Returns what it wrote."""
    from .export.encode import remove_unlisted
    from .export.manifest import (
        MANIFEST_FILE,
        AudioIndex,
        ManifestError,
        build_manifest,
        complete_variants,
        licenses_from_lock,
        read_manifest,
        referenced_files,
        write_manifest,
    )
    from .export.review import REVIEW_DIR, REVIEW_FILE, review_data, review_files, write_review
    from .plan import plan_story

    index = AudioIndex()
    for item in encoded:
        if item.kind == "segment":
            index.segments[(item.node, item.variant)] = item.src
        elif item.kind == "loop":
            index.loops[item.node] = item.src
        else:
            index.clips[(item.ref, item.variant)] = item.src
    for (node, variant), scene in mixed.scenes.items():
        index.captions[(node, variant)] = scene.captions

    manifest_path: Path | None = out / MANIFEST_FILE
    write = True
    if options.only:
        old = read_manifest(manifest_path)
        if old is None or (old.get("story") or {}).get("id") != story.front.id:
            warnings.append(
                f"--only {options.only}: no manifest.json of this story in {display_path(out)} yet, so none was "
                "written; render the whole story once"
            )
            write = False
        else:
            merged = AudioIndex.from_manifest(old)
            merged.update(index)
            index = merged

    written: list[Path] = []
    removed: list[str] = []
    manifest: dict[str, Any] | None = None
    if write:
        variants = complete_variants(story, index)
        if not variants:
            raise RenderError("export: no variant has audio for every scene and clip; render the whole story")
        plan = full_plan if list(full_plan.variants) == variants else plan_story(story, root, registry, variants)
        licenses = licenses_from_lock(plan, lock, folder, cache)
        manifest = build_manifest(story, index, licenses, rendered_at, variants)
        try:
            write_manifest(manifest, manifest_path, root)
        except ManifestError as exc:
            raise RenderError(f"export: {exc}") from exc
        written.append(manifest_path)
    else:
        manifest_path = None

    media = _media(story, index)
    data = review_data(
        story=story,
        plan=full_plan,
        lock=lock,
        cache=cache,
        story_arg=story_arg,
        rendered_at=rendered_at,
        variants=list(manifest["variants"]) if manifest else list(full_plan.variants),
        media=media,
        take_files=review_media["takes"],
        casting=review_media["casting"],
        evals=evals.to_dict(),
        forced=options.forced,
    )
    review_path = write_review(out / REVIEW_FILE, data)
    written.append(review_path)
    if manifest is not None:
        removed += remove_unlisted(out, referenced_files(manifest))
    removed += [
        f"{REVIEW_DIR}/{name}" for name in remove_unlisted(out / REVIEW_DIR, review_files(data), recursive=True)
    ]
    return manifest_path, review_path, removed, written


def _media(story: Any, index: Any) -> list[dict[str, Any]]:
    """Segments, loops and clips for the review page, in story order."""
    from .mix import clip_refs
    from .score.model import Scene

    media: list[dict[str, Any]] = []
    for node in story.nodes.values():
        if isinstance(node, Scene):
            for variant in ("plain", "rich"):
                ref = index.segments.get((node.id, variant))
                if ref:
                    media.append({"kind": "segment", "node": node.id, "variant": variant, "ref": None, **ref})
            if node.id in index.loops:
                media.append({"kind": "loop", "node": node.id, "variant": "rich", "ref": None, **index.loops[node.id]})
            continue
        for ref, who, text in clip_refs(story, node.id):
            for variant in ("plain", "rich"):
                audio = index.clips.get((ref, variant))
                if audio:
                    media.append(
                        {
                            "kind": "clip",
                            "node": node.id,
                            "variant": variant,
                            "ref": ref,
                            "who": who,
                            "text": text,
                            **audio,
                        }
                    )
    return media


def _folder_bytes(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else 0


def _render_report(
    *,
    story: Any,
    options: RenderOptions,
    rendered_at: str,
    meter: _Meter,
    generation: Any,
    mixed: Any,
    encoded: list[Any],
    encoder: Any,
    review_media: dict[str, Any],
    evals: Any,
    out: Path,
    warnings: list[str],
    fallbacks: list[dict[str, Any]],
    removed: list[str],
    pruned: list[str],
) -> dict[str, Any]:
    """render-report.json: the observability of the production harness (PRD 13.7)."""
    from .export.manifest import MANIFEST_FILE, read_manifest, referenced_files

    meter.sample()
    manifest = read_manifest(out / MANIFEST_FILE)
    published = referenced_files(manifest) if manifest else set()
    published_bytes = sum((out / name).stat().st_size for name in published if (out / name).is_file())
    if manifest:
        published_bytes += (out / MANIFEST_FILE).stat().st_size
    first = manifest["nodes"].get(manifest["start"], {}).get("audio", {}) if manifest else {}
    first_sizes = {
        variant: (out / ref["src"]).stat().st_size for variant, ref in first.items() if (out / ref["src"]).is_file()
    }
    generated = generation.to_dict()
    return {
        "schema": REPORT_SCHEMA,
        "story": {"id": story.front.id, "title": story.front.title, "version": story.front.version},
        "rendered_at": rendered_at,
        "command": {
            "variants": list(options.variants),
            "only": options.only,
            "takes": options.takes,
            "cue_takes": options.cue_takes,
            "no_generate": options.no_generate,
            "prune": options.prune,
            "strict": options.strict,
            "engine": options.forced,
        },
        "machine": {"platform": platform.platform(), "python": platform.python_version(), "cpus": os.cpu_count()},
        "stages": {name: meter.seconds.get(name, 0.0) for name in STAGES},
        "total_seconds": meter.total,
        "engines": generated["engines"],
        "takes_generated": generated["takes_generated"],
        "stt": generated["stt"],
        "peak_ram_mb": round(max(meter.peak_mb, generation.peak_ram_mb), 1),
        "min_free_ram": generated["min_free_ram"],
        "lock_written": generation.lock_written,
        "pruned": pruned,
        "flagged": generated["flagged"],
        "mix": mixed.report(),
        "encode": {
            "encoder": encoder.codec,
            "files": [item.to_dict() for item in encoded],
            "new": sum(1 for item in encoded if not item.reused),
            "reused": sum(1 for item in encoded if item.reused),
            "limited_again": [item.name for item in encoded if item.ceiling_dbtp is not None],
            "review_takes": len(review_media["takes"]),
        },
        "sizes": {
            "published_mb": round(published_bytes / 1e6, 2),
            "first_segment_mb": {variant: round(size / 1e6, 2) for variant, size in first_sizes.items()},
            "dist_mb": round(_folder_bytes(out) / 1e6, 2),
        },
        "eval": evals.summary(),
        "warnings": warnings,
        "fallbacks": fallbacks,
        "removed": removed,
    }
