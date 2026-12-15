"""Generate: make every missing take, score spoken lines, pick a take and write the lock.

PRD 13.1 step 3, 13.3, 13.4.3 and the CER and duration rows of 16.1. Usage (the render command):

    from immerscore.generate import generate_assets, chosen_take_path
    report = generate_assets(plan, root=root, registry=registry, lock=lock, takes=2, cue_takes=1)
    if not report.ok: ...                       # some assets have no take at all: stop the render
    report.to_dict()                            # "generation" part of render-report.json
    path = chosen_take_path(asset, lock, AssetCache(root))   # the WAV the mix uses for an asset

How it works:

1. For each planned asset, the takes to have are 1..N (N = `takes` for spoken lines, `cue_takes`
   for cues), plus the take the owner pinned in the lock. Takes already in the cache are kept.
   With `no_generate=True`, a missing take raises MissingAssetsError.
2. Missing takes are grouped by engine and kind (an engine may load one model per kind). Per group:
   RAM guard (free RAM under 20% of the total before or after `load()`: unload and stop with
   RamGuardError naming the engine), load, generate every missing take, unload. Only one model is in
   memory at a time. A planned engine that is not available stops the run with a message (install it,
   or use `--engine fake`).
3. Seeds: derived from the asset key and the take number, so a take is reproducible. A cue's `seed=`
   is used for take 1, and take n uses seed + n - 1.
4. A failed generation (exception, empty or invalid audio, or a missing English prompt for a real
   sound engine) moves the remaining takes of that asset to the next engine of its kind's list
   (`PlannedAsset.fallbacks`). Each fallback is reported. The take is stored under the planned key;
   `meta.json` and the lock record the engine that made it. Delete the asset's cache folder to retry
   the first engine.
5. Spoken lines are transcribed with the `stt_eval` engine (fake when forced; when it is not
   available, CER is not measured and a warning says so). Transcripts are cached in `meta.json`, so a
   re-run never transcribes again. Scores per take: CER (16.1) and duration ratio (seconds divided by
   characters / 14). A take above 8% CER or outside 0.6..1.7 is rejected. Automatic pick: lowest CER
   among the takes that pass, then duration ratio closest to 1. When every take fails, the best one is
   still chosen and the asset is flagged (report, `meta.json` and review page).
6. The lock gets one `chosen_by: auto` entry per asset; owner entries are never changed.

`cast_voices()` generates the casting candidates of `immerscore cast` into
`.cache/immerscore/casting/<story id>/<NAME>/` with an index `casting.json`.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from time import perf_counter
from typing import Any

from . import paths
from .cache import META_SCHEMA, AssetCache, write_text, write_wav
from .engines.base import Engine, EngineError, EngineRegistry, Request, request_to_dict
from .evals.intelligibility import duration_ratio, line_cer, take_problems
from .lock import Lock, lock_source
from .plan import Plan, PlannedAsset, asset_key, file_hash, key_fields
from .score.model import Story

DEFAULT_TAKES = 2
DEFAULT_CUE_TAKES = 1
MIN_FREE_RAM = 0.20  # owner rule (PRD 17.3)
TRIM_FADE_SECONDS = 0.05
SOUND_KINDS = ("sfx", "music", "sing")

Progress = Callable[[str], None]
RamProbe = Callable[[], tuple[int, int]]  # (total bytes, available bytes)


class GenerationError(RuntimeError):
    """Generation cannot continue. The message says what to do."""


class RamGuardError(GenerationError):
    """Free RAM fell under 20% around an engine's load (owner rule)."""


class MissingAssetsError(GenerationError):
    """`--no-generate` and some takes are not in the cache."""


class CastError(GenerationError):
    """`immerscore cast` cannot run."""


def system_ram() -> tuple[int, int]:
    import psutil

    memory = psutil.virtual_memory()
    return int(memory.total), int(memory.available)


def derive_seed(key: str, take: int) -> int:
    """A seed from the asset key and the take number, from 0 to 2**31 - 1."""
    return int(hashlib.sha256(f"{key}:{take}".encode()).hexdigest()[:8], 16) & 0x7FFFFFFF


def take_seed(asset: PlannedAsset, take: int) -> int:
    if asset.seed is not None:
        return int(asset.seed) + take - 1
    return derive_seed(asset.key, take)


# Report ---------------------------------------------------------------------------------------------------------


@dataclass
class EngineStats:
    generated: int = 0  # assets that got at least one new take from this engine
    cached: int = 0  # assets planned on this engine whose takes were all in the cache
    failed: int = 0  # assets whose generation failed on this engine
    takes: int = 0  # takes generated
    audio_seconds: float = 0.0
    compute_seconds: float = 0.0
    load_seconds: float = 0.0

    @property
    def audio_per_compute(self) -> float | None:
        """Seconds of audio per second of compute (higher is faster)."""
        return self.audio_seconds / self.compute_seconds if self.compute_seconds > 0 else None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for name in ("audio_seconds", "compute_seconds", "load_seconds"):
            data[name] = round(data[name], 3)
        speed = self.audio_per_compute
        data["audio_per_compute"] = round(speed, 2) if speed is not None else None
        return data


@dataclass
class GenerationReport:
    engines: dict[str, EngineStats] = field(default_factory=dict)
    takes_generated: int = 0
    fallbacks: list[dict[str, Any]] = field(default_factory=list)  # key, ref, from, to, reason
    failed: list[dict[str, Any]] = field(default_factory=list)  # assets left without any take
    flagged: list[dict[str, Any]] = field(default_factory=list)  # lines whose every take fails a check
    warnings: list[str] = field(default_factory=list)
    stt: dict[str, Any] = field(default_factory=dict)
    peak_ram_mb: float = 0.0  # resident memory of this process
    min_free_ram: float | None = None  # lowest share of free system RAM seen
    seconds: float = 0.0
    lock_written: bool = False

    @property
    def ok(self) -> bool:
        return not self.failed

    def engine(self, engine_id: str) -> EngineStats:
        return self.engines.setdefault(engine_id, EngineStats())

    def to_dict(self) -> dict[str, Any]:
        return {
            "engines": {name: stats.to_dict() for name, stats in sorted(self.engines.items())},
            "takes_generated": self.takes_generated,
            "fallbacks": self.fallbacks,
            "failed": self.failed,
            "flagged": self.flagged,
            "warnings": self.warnings,
            "stt": self.stt,
            "peak_ram_mb": round(self.peak_ram_mb, 1),
            "min_free_ram": round(self.min_free_ram, 3) if self.min_free_ram is not None else None,
            "seconds": round(self.seconds, 3),
            "lock_written": self.lock_written,
        }

    def summary_lines(self) -> list[str]:
        lines = []
        for name, stats in sorted(self.engines.items()):
            speed = stats.audio_per_compute
            speed_text = f", {speed:.1f} s of audio per second of compute" if speed is not None else ""
            lines.append(
                f"generate: {name}: {stats.generated} generated, {stats.cached} cached, {stats.failed} failed, "
                f"{stats.takes} takes{speed_text}"
            )
        if self.stt:
            lines.append(
                f"generate: transcription with {self.stt.get('engine')}: {self.stt.get('transcribed', 0)} takes, "
                f"{self.stt.get('cached', 0)} cached"
            )
        for item in self.fallbacks:
            lines.append(
                f"generate: fallback {item['ref']} ({item['key']}): {item['from']} -> {item['to']}: {item['reason']}"
            )
        for item in self.flagged:
            lines.append(f"generate: flagged {item['ref']} ({item['key']}): {'; '.join(item['reasons'])}")
        for item in self.failed:
            lines.append(f"generate: failed {item['ref']} ({item['key']}): {item['reason']}")
        lines += [f"generate: warning: {warning}" for warning in self.warnings]
        lines.append(
            f"generate: {self.takes_generated} takes generated in {self.seconds:.1f} s, "
            f"peak RAM {self.peak_ram_mb:.0f} MB"
        )
        return lines


# Generation -----------------------------------------------------------------------------------------------------


def generate_assets(
    plan: Plan,
    *,
    root: Path,
    registry: EngineRegistry,
    lock: Lock,
    takes: int = DEFAULT_TAKES,
    cue_takes: int = DEFAULT_CUE_TAKES,
    no_generate: bool = False,
    progress: Progress | None = None,
    ram_probe: RamProbe | None = None,
    save_lock: bool = True,
) -> GenerationReport:
    """Generate what is missing, score and pick takes, update (and save) the lock. See the module docstring."""
    if takes < 1 or cue_takes < 1:
        raise GenerationError("--takes and --cue-takes must be at least 1")
    run = _Run(plan, Path(root), registry, lock, takes, cue_takes, progress, ram_probe or system_ram)
    start = perf_counter()
    run.sample_ram()
    jobs = run.missing_takes()
    if no_generate and jobs:
        refs = [f"{plan.assets[key].ref} ({key})" for key in list(jobs)[:10]]
        more = f" and {len(jobs) - 10} more" if len(jobs) > 10 else ""
        raise MissingAssetsError(f"--no-generate: {len(jobs)} assets are missing takes: {', '.join(refs)}{more}")
    run.check_planned_engines(jobs)
    run.generate(jobs)
    run.transcribe_lines()
    run.choose_takes()
    if save_lock:
        run.report.lock_written = lock.save()
    run.report.seconds = perf_counter() - start
    return run.report


def chosen_take(asset: PlannedAsset, lock: Lock, cache: AssetCache) -> int | None:
    """The take the mix uses: the owner's pick, else the automatic pick, else the first take in the cache."""
    takes = cache.takes(asset.kind, asset.key)
    if not takes:
        return None
    owner = lock.owner_take(asset.key)
    if owner in takes:
        return owner
    entry = lock.entry(asset.key) or {}
    if entry.get("take") in takes:
        return int(entry["take"])
    meta_take = cache.read_meta(asset.kind, asset.key).get("auto_take")
    return meta_take if meta_take in takes else takes[0]


def chosen_take_path(asset: PlannedAsset, lock: Lock, cache: AssetCache) -> Path | None:
    take = chosen_take(asset, lock, cache)
    return cache.take_path(asset.kind, asset.key, take) if take else None


class _Run:
    def __init__(
        self,
        plan: Plan,
        root: Path,
        registry: EngineRegistry,
        lock: Lock,
        takes: int,
        cue_takes: int,
        progress: Progress | None,
        ram_probe: RamProbe,
    ):
        self.plan = plan
        self.registry = registry
        self.lock = lock
        self.takes = takes
        self.cue_takes = cue_takes
        self.progress = progress or (lambda message: None)
        self.ram_probe = ram_probe
        self.cache = AssetCache(root)
        self.report = GenerationReport()
        self.report.warnings.extend(plan.warnings)

    # Memory ---------------------------------------------------------------------------------------------------

    def sample_ram(self) -> None:
        import psutil

        rss = psutil.Process().memory_info().rss / 1e6
        self.report.peak_ram_mb = max(self.report.peak_ram_mb, rss)
        total, available = self.ram_probe()
        if total:
            share = available / total
            low = self.report.min_free_ram
            self.report.min_free_ram = share if low is None else min(low, share)

    def ram_guard(self, engine_id: str, stage: str) -> None:
        total, available = self.ram_probe()
        share = available / total if total else 1.0
        low = self.report.min_free_ram
        self.report.min_free_ram = share if low is None else min(low, share)
        if share < MIN_FREE_RAM:
            raise RamGuardError(
                f"RAM guard: only {share:.0%} of RAM is free {stage} engine '{engine_id}' (the rule is at least "
                f"{MIN_FREE_RAM:.0%}). Close other apps and run the command again: finished takes stay in the cache."
            )

    # Planning the work ----------------------------------------------------------------------------------------

    def missing_takes(self) -> dict[str, list[int]]:
        jobs: dict[str, list[int]] = {}
        for asset in self.plan.assets.values():
            count = self.takes if asset.kind == "line" else self.cue_takes
            wanted = set(range(1, count + 1))
            owner = self.lock.owner_take(asset.key)
            if owner:
                wanted.add(owner)
            missing = sorted(wanted - set(self.cache.takes(asset.kind, asset.key)))
            if missing:
                jobs[asset.key] = missing
            else:
                self.report.engine(asset.engine).cached += 1
        return jobs

    def check_planned_engines(self, jobs: dict[str, list[int]]) -> None:
        """Stop before any work when an engine the plan names is not installed here."""
        needed: dict[str, list[PlannedAsset]] = {}
        for key in jobs:
            asset = self.plan.assets[key]
            needed.setdefault(asset.engine, []).append(asset)
        for engine_id, assets in needed.items():
            ok, reason = self.registry.create(engine_id, assets[0].engine_kind).available()
            if not ok:
                raise GenerationError(
                    f"engine '{engine_id}' is unavailable: {reason}. {len(assets)} assets need it "
                    f"(first: {assets[0].ref}). Install it, or render with --engine fake for placeholder audio."
                )

    # Generating -----------------------------------------------------------------------------------------------

    def generate(self, jobs: dict[str, list[int]]) -> None:
        pending = {key: (self.plan.assets[key].engine, missing) for key, missing in jobs.items()}
        while pending:
            # One group per engine and kind: an engine that serves two kinds (stableaudio3: sfx and music)
            # loads a different model for each, so each kind gets its own load, generate, unload.
            groups: dict[tuple[str, str], list[str]] = {}
            for key, (engine_id, _) in pending.items():
                groups.setdefault((engine_id, self.plan.assets[key].engine_kind), []).append(key)
            following: dict[str, tuple[str, list[int]]] = {}
            for (engine_id, _kind), keys in groups.items():
                failures = self.run_engine(engine_id, keys, {key: pending[key][1] for key in keys})
                for key, (reason, remaining) in failures.items():
                    asset = self.plan.assets[key]
                    fallback = self.next_engine(asset, engine_id)
                    if fallback:
                        self.report.fallbacks.append(
                            {"key": key, "ref": asset.ref, "from": engine_id, "to": fallback, "reason": reason}
                        )
                        self.progress(f"{engine_id}: {asset.ref} failed ({reason}), trying {fallback}")
                        following[key] = (fallback, remaining)
                    elif self.cache.takes(asset.kind, key):
                        self.report.warnings.append(
                            f"{asset.ref} ({key}): takes {', '.join(map(str, remaining))} failed on every engine: "
                            f"{reason}"
                        )
                    else:
                        self.report.failed.append({"key": key, "ref": asset.ref, "engine": engine_id, "reason": reason})
            pending = following

    def next_engine(self, asset: PlannedAsset, current: str) -> str | None:
        chain = [asset.engine, *asset.fallbacks]
        start = chain.index(current) + 1 if current in chain else len(chain)
        for engine_id in chain[start:]:
            ok, _ = self.registry.create(engine_id, asset.engine_kind).available()
            if ok:
                return engine_id
        return None

    def run_engine(
        self, engine_id: str, keys: list[str], missing: dict[str, list[int]]
    ) -> dict[str, tuple[str, list[int]]]:
        """Load one engine, generate every missing take of its assets, unload. Returns the failures."""
        assets = [self.plan.assets[key] for key in keys]
        engine = self.registry.create(engine_id, assets[0].engine_kind)
        stats = self.report.engine(engine_id)
        ok, reason = engine.available()
        if not ok:
            stats.failed += len(assets)
            return {asset.key: (f"unavailable: {reason}", missing[asset.key]) for asset in assets}
        guarded = getattr(engine, "loads_model", True)
        if guarded:
            self.ram_guard(engine_id, "before loading")
        count = sum(len(missing[key]) for key in keys)
        self.progress(f"{engine_id}: loading, {count} takes to generate for {len(assets)} assets")
        started = perf_counter()
        try:
            engine.load()
        except Exception as exc:  # noqa: BLE001 (a model library can raise anything)
            self.unload(engine)
            stats.failed += len(assets)
            return {asset.key: (f"load failed: {_reason(exc)}", missing[asset.key]) for asset in assets}
        stats.load_seconds += perf_counter() - started
        failures: dict[str, tuple[str, list[int]]] = {}
        try:
            if guarded:
                self.ram_guard(engine_id, "after loading")
            self.sample_ram()
            for asset in assets:
                failure = self.generate_takes(engine, asset, missing[asset.key])
                if failure:
                    failures[asset.key] = failure
        finally:
            self.unload(engine)
            self.sample_ram()
        return failures

    def unload(self, engine: Engine) -> None:
        try:
            engine.unload()
        except Exception as exc:  # noqa: BLE001
            self.report.warnings.append(f"engine '{engine.id}' failed to unload: {_reason(exc)}")

    def generate_takes(self, engine: Engine, asset: PlannedAsset, takes: list[int]) -> tuple[str, list[int]] | None:
        from .audio.io import SR

        stats = self.report.engine(engine.id)
        meta = self.cache.read_meta(asset.kind, asset.key)
        _meta_header(meta, asset)
        made = 0
        failure: tuple[str, list[int]] | None = None
        for index, take in enumerate(takes):
            seed = take_seed(asset, take)
            started = perf_counter()
            try:
                _check_prompt(engine, asset)
                audio = _clean_audio(engine.generate(asset.request, seed), asset)
                details = _take_details(engine, asset)
            except Exception as exc:  # noqa: BLE001 (a model library can raise anything)
                failure = (_reason(exc), takes[index:])
                break
            compute = perf_counter() - started
            self.cache.write_take(asset.kind, asset.key, take, audio)
            seconds = audio.shape[0] / SR
            meta["takes"][str(take)] = {
                "seed": seed,
                "engine": engine.id,
                "engine_version": str(engine.version),
                "model": getattr(engine, "model", None),
                "license": details.get("license") or (asset.license if engine.id == asset.engine else engine.license),
                "seconds": round(seconds, 4),
                "channels": int(audio.shape[1]),
                "compute_seconds": round(compute, 4),
                "fallback_from": asset.engine if engine.id != asset.engine else None,
                **_detail_fields(details),
            }
            meta["compute_seconds"] = round(float(meta.get("compute_seconds") or 0.0) + compute, 4)
            self.cache.write_meta(asset.kind, asset.key, meta)
            made += 1
            stats.takes += 1
            stats.audio_seconds += seconds
            stats.compute_seconds += compute
            self.report.takes_generated += 1
            self.progress(f"{engine.id}: {asset.ref} take {take} ({seconds:.1f} s of audio in {compute:.2f} s)")
            self.sample_ram()
        if made:
            stats.generated += 1
        if failure:
            stats.failed += 1
        return failure

    # Scoring --------------------------------------------------------------------------------------------------

    def stt_engine(self) -> Any:
        try:
            engine = self.registry.select("stt")
        except EngineError as exc:
            self.report.warnings.append(f"CER not measured: {exc}")
            return None
        if not hasattr(engine, "transcribe"):
            self.report.warnings.append(f"CER not measured: engine '{engine.id}' cannot transcribe")
            return None
        return engine

    def transcribe_lines(self) -> None:
        lines = [asset for asset in self.plan.lines() if self.cache.takes(asset.kind, asset.key)]
        if not lines:
            return
        engine = self.stt_engine()
        if engine is None:
            return
        stt_id = f"{engine.id}:{getattr(engine, 'model', None)}"
        todo: list[tuple[PlannedAsset, list[int]]] = []
        cached = 0
        for asset in lines:
            meta = self.cache.read_meta(asset.kind, asset.key)
            takes = []
            for take in self.cache.takes(asset.kind, asset.key):
                info = meta["takes"].get(str(take), {})
                if info.get("stt") == stt_id and isinstance(info.get("transcript"), str):
                    cached += 1
                else:
                    takes.append(take)
            if takes:
                todo.append((asset, takes))
        stats = {"engine": engine.id, "model": getattr(engine, "model", None), "transcribed": 0, "cached": cached}
        stats["compute_seconds"] = 0.0
        self.report.stt = stats
        if not todo:
            return
        guarded = getattr(engine, "loads_model", True)
        if guarded:
            self.ram_guard(engine.id, "before loading")
        self.progress(f"{engine.id}: loading, {sum(len(takes) for _, takes in todo)} takes to transcribe")
        try:
            engine.load()
        except Exception as exc:  # noqa: BLE001 (a model library can raise anything)
            self.unload(engine)
            self.report.warnings.append(f"CER not measured: engine '{engine.id}' failed to load: {_reason(exc)}")
            return
        try:
            if guarded:
                self.ram_guard(engine.id, "after loading")
            for asset, takes in todo:
                meta = self.cache.read_meta(asset.kind, asset.key)
                for take in takes:
                    started = perf_counter()
                    try:
                        audio = self.cache.read_take(asset.kind, asset.key, take)
                        text = engine.transcribe(audio, self.plan.lang, reference=asset.text)
                    except Exception as exc:  # noqa: BLE001
                        self.report.warnings.append(f"{asset.ref} take {take}: transcription failed: {_reason(exc)}")
                        continue
                    stats["compute_seconds"] = round(stats["compute_seconds"] + perf_counter() - started, 3)
                    info = meta["takes"].setdefault(str(take), {})
                    info["transcript"] = str(text)
                    info["stt"] = stt_id
                    stats["transcribed"] += 1
                self.cache.write_meta(asset.kind, asset.key, meta)
                self.sample_ram()
        finally:
            self.unload(engine)

    def choose_takes(self) -> None:
        for asset in self.plan.assets.values():
            takes = self.cache.takes(asset.kind, asset.key)
            if not takes:
                continue
            meta = self.cache.read_meta(asset.kind, asset.key)
            before = json.dumps(meta, sort_keys=True)
            _meta_header(meta, asset)
            infos = {take: self.take_info(meta, asset, take) for take in takes}
            flagged = False
            reasons: list[str] = []
            if asset.kind == "line":
                best, flagged, reasons = self.score_line(asset, infos)
            else:
                best = takes[0]
            meta["auto_take"] = best  # the automatic pick; the lock may hold an owner pick
            meta["flagged"] = flagged
            meta["flag_reasons"] = reasons
            owner = self.lock.owner_take(asset.key)
            if owner is not None and owner not in takes:
                self.report.warnings.append(f"{asset.ref} ({asset.key}): the owner's take {owner} is not in the cache")
            if json.dumps(meta, sort_keys=True) != before:
                self.cache.write_meta(asset.kind, asset.key, meta)
            if flagged:
                self.report.flagged.append({"key": asset.key, "ref": asset.ref, "reasons": reasons})
            self.lock.set_auto(asset.key, _lock_entry(asset, best, infos[best]))

    def take_info(self, meta: dict[str, Any], asset: PlannedAsset, take: int) -> dict[str, Any]:
        """The meta of a take, rebuilt from the file when a run stopped between the WAV and meta.json."""
        info = meta["takes"].setdefault(str(take), {})
        if "seconds" not in info:
            info.update(
                {
                    "seed": take_seed(asset, take),
                    "engine": asset.engine,
                    "engine_version": asset.engine_version,
                    "model": asset.model,
                    "license": asset.license,
                    "seconds": round(self.cache.take_seconds(asset.kind, asset.key, take), 4),
                    "recovered": True,
                }
            )
        return info

    def score_line(self, asset: PlannedAsset, infos: dict[int, dict[str, Any]]) -> tuple[int, bool, list[str]]:
        script = asset.text or ""
        for info in infos.values():
            transcript = info.get("transcript")
            cer = (
                line_cer(script, transcript, self.plan.lang, self.plan.proper_nouns) if transcript is not None else None
            )
            ratio = duration_ratio(float(info["seconds"]), script)
            info["scores"] = {
                "cer": round(cer, 4) if cer is not None else None,
                "duration_ratio": round(ratio, 3) if ratio is not None else None,
            }
            info["rejected"] = take_problems(cer, ratio)
        passing = [take for take, info in infos.items() if not info["rejected"]]
        pool = passing or list(infos)

        def rank(take: int) -> tuple[float, float, int]:
            scores = infos[take]["scores"]
            cer = scores["cer"] if scores["cer"] is not None else 0.0
            ratio = scores["duration_ratio"]
            return (cer, abs(ratio - 1.0) if ratio is not None else 0.0, take)

        best = min(pool, key=rank)
        reasons: list[str] = []
        if not passing:
            for take, info in sorted(infos.items()):
                reasons.append(f"take {take}: {', '.join(info['rejected'])}")
        return best, not passing, reasons


def _meta_header(meta: dict[str, Any], asset: PlannedAsset) -> None:
    meta["schema"] = META_SCHEMA
    meta["key"] = asset.key
    meta["kind"] = asset.kind
    meta.setdefault("ref", asset.ref)
    meta["engine"] = asset.engine
    meta["engine_version"] = asset.engine_version
    meta["model"] = asset.model
    meta["license"] = asset.license
    meta["source"] = asset.source
    meta["request"] = request_to_dict(asset.request)
    meta["key_fields"] = asset.key_fields
    if asset.translation:
        meta["translation"] = dict(asset.translation)  # read by `immerscore pick` (lock.pick_take)
    meta.setdefault("compute_seconds", 0.0)


def _lock_entry(asset: PlannedAsset, take: int, info: dict[str, Any]) -> dict[str, Any]:
    engine = info.get("engine") or asset.engine
    entry = {
        "kind": asset.kind,
        "ref": asset.ref,
        "engine": engine,
        "model": info.get("model", asset.model),
        "seed": info.get("seed"),
        "take": take,
        "scores": info.get("scores") if asset.kind == "line" else None,
        "prompt_en": asset.request.prompt_en,
        "license": info.get("license") or asset.license,
        "source": lock_source(engine, info),
    }
    if asset.translation:
        # The plan reuses this English prompt for the same description and translation model (plan.py).
        entry["translated_from"] = asset.translation["from"]
        entry["translated_by"] = asset.translation["by"]
    return entry


def _take_details(engine: Engine, asset: PlannedAsset) -> dict[str, str]:
    """What an engine says about one take, when it can: the library gives its file, license and source."""
    describe = getattr(engine, "take_details", None)
    if not callable(describe):
        return {}
    details = describe(asset.request) or {}
    return {str(name): str(value) for name, value in details.items() if value}


def _detail_fields(details: dict[str, str]) -> dict[str, str]:
    """Fields of a take's meta.json from `_take_details`: `file` (read by the manifest) and `library_source`."""
    fields = {}
    if details.get("file"):
        fields["file"] = details["file"]
    if details.get("source"):
        fields["library_source"] = details["source"]
    return fields


def _check_prompt(engine: Engine, asset: PlannedAsset) -> None:
    """Sound and music models get English prompts (13.4.3). Fake, file and library engines do not need one."""
    needs = getattr(engine, "needs_prompt_en", asset.engine_kind in SOUND_KINDS)
    if needs and not asset.request.prompt_en:
        raise GenerationError(
            f"engine '{engine.id}' needs an English prompt: add en=\"...\" to the cue on line {asset.line} of "
            "story.score.md, or set translate.model in engines.yaml and start Ollama"
        )


def _clean_audio(audio: Any, asset: PlannedAsset) -> Any:
    """Check an engine's output and cut a one-shot SFX at its natural maximum (10 s)."""
    import numpy as np

    from .audio.io import SR, as_frames

    data = as_frames(audio)
    if data.shape[0] == 0:
        raise GenerationError("the engine returned no audio")
    if not np.all(np.isfinite(data)):
        raise GenerationError("the engine returned invalid samples (NaN or infinity)")
    if asset.max_seconds and data.shape[0] > int(asset.max_seconds * SR):
        data = data[: int(asset.max_seconds * SR)].copy()
        fade = min(data.shape[0], int(TRIM_FADE_SECONDS * SR))
        data[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
    return data


def _reason(exc: BaseException) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    return text or type(exc).__name__


# Casting --------------------------------------------------------------------------------------------------------

CASTING_SCHEMA = "earscape.casting/1"
DEFAULT_CAST_LINE = "Bonsoir. Il pleut depuis trois jours, et la rivière monte encore."
REFERENCE_EXTENSIONS = (".wav", ".flac", ".ogg", ".mp3", ".aif", ".aiff")


@dataclass
class CastCandidate:
    voice: str
    engine: str
    text: str
    file: str  # file name, relative to the casting folder
    duration: float
    key: str
    seed: int
    cached: bool = False


@dataclass
class CastingResult:
    name: str
    engine: str
    model: str | None
    text: str
    style: str | None
    folder: Path
    index: Path
    candidates: list[CastCandidate]


def casting_dir(root: Path, story_id: str, name: str) -> Path:
    return paths.cache_dir(root) / "casting" / story_id / name


def first_line_of(story: Story, name: str) -> str | None:
    """The first line a cast member says: scenes first, then talk clips, then choice reprompts."""
    from .score.model import Choice, Scene, SpokenLine, Talk

    for node in story.nodes.values():
        if isinstance(node, Scene):
            for item in node.items:
                if isinstance(item, SpokenLine) and item.who == name and item.text.strip():
                    return item.text.strip()
    for node in story.nodes.values():
        if isinstance(node, Talk) and node.character == name:
            for clip in [*node.replies.values(), node.thinking, node.not_understood, node.idle]:
                if clip is not None and clip.text.strip():
                    return clip.text.strip()
        if isinstance(node, Choice) and node.reprompt and (node.reprompt.who or "NARRATOR") == name:
            return node.reprompt.text.strip()
    return None


def cast_voices(
    story: Story,
    root: Path,
    registry: EngineRegistry,
    name: str,
    candidates: int = 4,
    line: str | None = None,
    progress: Progress | None = None,
    ram_probe: RamProbe | None = None,
) -> CastingResult:
    """Say the same line in up to `candidates` voices of the character's engine (`immerscore cast`)."""
    progress = progress or (lambda message: None)
    member = story.cast.get(name)
    if member is None:
        known = ", ".join(sorted(story.cast)) or "none"
        raise CastError(f"'{name}' is not in cast.yaml (cast names: {known})")
    if candidates < 1:
        raise CastError("--candidates must be at least 1")
    engine = registry.candidates("tts", member.engine)[0]
    ok, reason = engine.available()
    if not ok:
        raise CastError(f"engine '{engine.id}' is unavailable: {reason} (use --engine fake to try the command)")
    text = (line or first_line_of(story, name) or DEFAULT_CAST_LINE).strip()
    lang = story.front.lang or "fr"
    voices = _cast_voice_list(engine, story, lang)[:candidates]
    if not voices:
        where = "recordings in assets/voices/" if getattr(engine, "needs_reference", False) else f"voices for '{lang}'"
        raise CastError(f"engine '{engine.id}' has no {where}")
    folder = casting_dir(Path(root), story.front.id, name)
    index_path = folder / "casting.json"
    previous = _read_index(index_path)
    planned: list[tuple[str, Request, str, int]] = []
    for voice, reference in voices:
        request = Request(
            kind="tts",
            text=text,
            voice=None if reference else voice,
            reference=reference,
            style=member.style,
            lang=lang,
        )
        fields = key_fields(
            "line",
            engine,
            text=text,
            voice=request.voice,
            reference=file_hash(Path(reference)) if reference else None,
            style=member.style,
            lang=lang,
        )
        key = asset_key(fields)
        planned.append((voice, request, key, derive_seed(key, 1)))
    results: list[CastCandidate] = []
    todo = []
    for voice, request, key, seed in planned:
        file_name = f"{_safe_name(voice)}.wav"
        old = previous.get(voice)
        if old and old.get("key") == key and (folder / file_name).is_file():
            results.append(
                CastCandidate(
                    voice, engine.id, text, file_name, float(old.get("duration", 0.0)), key, seed, cached=True
                )
            )
        else:
            todo.append((voice, request, key, seed, file_name))
    if todo:
        _cast_generate(engine, todo, folder, results, text, progress, ram_probe or system_ram)
    order = [voice for voice, *_ in planned]
    results.sort(key=lambda item: order.index(item.voice))
    index = {
        "schema": CASTING_SCHEMA,
        "story": story.front.id,
        "name": name,
        "engine": engine.id,
        "model": getattr(engine, "model", None),
        "text": text,
        "style": member.style,
        "candidates": [
            {
                "voice": item.voice,
                "engine": item.engine,
                "text": item.text,
                "file": item.file,
                "duration": round(item.duration, 3),
                "key": item.key,
                "seed": item.seed,
            }
            for item in results
        ],
    }
    write_text(index_path, json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    return CastingResult(
        name, engine.id, getattr(engine, "model", None), text, member.style, folder, index_path, results
    )


def _cast_voice_list(engine: Engine, story: Story, lang: str) -> list[tuple[str, str | None]]:
    """(voice label, reference path or None) for each candidate."""
    if getattr(engine, "needs_reference", False):
        folder = Path(story.folder or ".") / "assets" / "voices"
        files = sorted(path for path in folder.glob("*") if path.suffix.lower() in REFERENCE_EXTENSIONS)
        return [(path.stem, str(path.resolve())) for path in files]
    voices = engine.voices(lang) if hasattr(engine, "voices") else []
    return [(voice, None) for voice in voices]


def _cast_generate(
    engine: Engine,
    todo: list[tuple[str, Request, str, int, str]],
    folder: Path,
    results: list[CastCandidate],
    text: str,
    progress: Progress,
    ram_probe: RamProbe,
) -> None:
    from .audio.io import SR, as_frames

    def guard(stage: str) -> None:
        total, available = ram_probe()
        if total and available / total < MIN_FREE_RAM:
            raise RamGuardError(
                f"RAM guard: only {available / total:.0%} of RAM is free {stage} engine '{engine.id}' "
                f"(the rule is at least {MIN_FREE_RAM:.0%}). Close other apps and run the command again."
            )

    guarded = getattr(engine, "loads_model", True)
    if guarded:
        guard("before loading")
    progress(f"{engine.id}: loading, {len(todo)} candidate voices")
    try:
        engine.load()
    except Exception as exc:  # noqa: BLE001 (a model library can raise anything)
        engine.unload()
        raise CastError(f"engine '{engine.id}' failed to load: {_reason(exc)}") from exc
    try:
        if guarded:
            guard("after loading")
        for voice, request, key, seed, file_name in todo:
            try:
                audio = as_frames(engine.generate(request, seed))
            except Exception as exc:  # noqa: BLE001
                raise CastError(f"engine '{engine.id}' failed on voice {voice}: {_reason(exc)}") from exc
            if audio.shape[0] == 0:
                raise CastError(f"engine '{engine.id}' returned no audio for voice {voice}")
            write_wav(folder / file_name, audio)
            results.append(CastCandidate(voice, engine.id, text, file_name, audio.shape[0] / SR, key, seed))
            progress(f"{engine.id}: {voice} done")
    finally:
        engine.unload()


def _read_index(path: Path) -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(item["voice"]): item for item in data.get("candidates", []) if isinstance(item, dict)}
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        return {}


def _safe_name(voice: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", voice).strip("-.") or "voice"
