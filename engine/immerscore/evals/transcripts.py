"""Transcripts of whole mastered segments, for the mix intelligibility eval (PRD 16.1), with a cache.

Usage (render and `eval --audio` do this):

    transcriber = SegmentTranscriber(registry, root, lang="fr")
    try:
        text = transcriber.transcribe(segment, reference="Il pleut depuis trois jours sur Vaulx.")
    finally:
        transcriber.close()                 # unloads the model if one was loaded
    transcriber.stats                       # engine, model, transcribed, cached, compute_seconds

The engine is the `stt_eval` engine of engines.yaml (the fake engine when it is forced: it returns the
reference, so CI measures a CER of 0). `reference` is the script; real engines never read it.

Cache: `.cache/immerscore/transcripts/<key>.json`. The key is the SHA-256 of the audio content (the bytes
of the segment's encoded file in dist/, or its samples when it has no file), of the engine and model id,
and of the language. render and `eval --audio` key the same published file the same way, so a re-run of
either never transcribes a segment again. render transcribes the mixed samples it has just encoded into
that file; `eval --audio` the decoded file: the same sound, to within the AAC coding.

The model is loaded only when a transcript is missing, behind the RAM guard of PRD 13.4.3 (at least 20%
of RAM free before and after the load), one model at a time. When no engine can transcribe, or the
model fails to load, or the RAM guard trips, `transcribe` raises EvalSkipped with the reason, and the
row is reported as skipped.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from time import perf_counter
from typing import Any

from .. import paths

TRANSCRIPT_SCHEMA = "earscape.transcript/1"
FOLDER = "transcripts"

RamProbe = Callable[[], tuple[int, int]]  # (total bytes, available bytes)


def system_ram() -> tuple[int, int]:
    import psutil

    memory = psutil.virtual_memory()
    return int(memory.total), int(memory.available)


def check_free_ram(engine_id: str, stage: str, probe: RamProbe | None = None) -> None:
    """Raise EvalSkipped when less than 20% of RAM is free around an eval model's load (owner rule)."""
    from ..generate import MIN_FREE_RAM
    from .report import EvalSkipped

    total, available = (probe or system_ram)()
    share = available / total if total else 1.0
    if share < MIN_FREE_RAM:
        raise EvalSkipped(
            f"RAM guard: only {share:.0%} of RAM is free {stage} engine '{engine_id}' (the rule is at least "
            f"{MIN_FREE_RAM:.0%}); close other apps and run the command again"
        )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def samples_sha256(audio: Any) -> str:
    import numpy as np

    from ..audio.io import as_frames

    data = np.ascontiguousarray(as_frames(audio), dtype="<f4")
    digest = hashlib.sha256(str(data.shape).encode("ascii"))
    digest.update(data.tobytes())
    return digest.hexdigest()


class SegmentTranscriber:
    """Transcribes mastered segments with the `stt_eval` engine, through the transcript cache."""

    def __init__(self, registry: Any, root: Path, lang: str = "fr", ram_probe: RamProbe | None = None):
        from ..engines.base import EngineError

        self.folder = paths.cache_dir(Path(root)) / FOLDER
        self.lang = lang or "fr"
        self.ram_probe = ram_probe
        self.engine: Any = None
        self.reason = ""
        self.loaded = False
        self.stats: dict[str, Any] = {
            "engine": None,
            "model": None,
            "transcribed": 0,
            "cached": 0,
            "compute_seconds": 0.0,
        }
        try:
            engine = registry.select("stt")
        except EngineError as exc:
            self.reason = f"no transcription engine: {exc}"
            return
        if not hasattr(engine, "transcribe"):
            self.reason = f"engine '{engine.id}' cannot transcribe"
            return
        self.engine = engine
        self.stt_id = f"{engine.id}:{getattr(engine, 'model', None)}"
        self.stats.update(engine=engine.id, model=getattr(engine, "model", None))

    def key(self, audio_hash: str) -> str:
        """Cache key of a transcript: audio content, engine and model, language."""
        text = json.dumps({"audio": audio_hash, "stt": self.stt_id, "lang": self.lang}, sort_keys=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]

    def audio_hash(self, segment: Any) -> str:
        path = getattr(segment, "path", None)
        if path is not None and Path(path).is_file():
            return file_sha256(Path(path))
        return samples_sha256(segment.audio)

    def transcribe(self, segment: Any, reference: str) -> str:
        """The words heard in a segment (`report.SegmentAudio`). Raises EvalSkipped when nothing can transcribe."""
        from .report import EvalSkipped

        if self.engine is None:
            raise EvalSkipped(self.reason)
        audio_hash = self.audio_hash(segment)
        path = self.folder / f"{self.key(audio_hash)}.json"
        cached = _read_transcript(path)
        if cached is not None:
            self.stats["cached"] += 1
            return cached
        self._load()
        started = perf_counter()
        text = str(self.engine.transcribe(segment.audio, self.lang, reference=reference)).strip()
        seconds = perf_counter() - started
        self.stats["transcribed"] += 1
        self.stats["compute_seconds"] = round(self.stats["compute_seconds"] + seconds, 3)
        _write_transcript(
            path,
            {
                "schema": TRANSCRIPT_SCHEMA,
                "audio_sha256": audio_hash,
                "stt": self.stt_id,
                "lang": self.lang,
                "segment": f"{segment.node} ({segment.variant})",
                "text": text,
                "compute_seconds": round(seconds, 3),
            },
        )
        return text

    def _load(self) -> None:
        from .report import EvalSkipped

        if self.loaded:
            return
        guarded = getattr(self.engine, "loads_model", True)
        try:
            if guarded:
                check_free_ram(self.engine.id, "before loading", self.ram_probe)
            self.engine.load()
            self.loaded = True
            if guarded:
                check_free_ram(self.engine.id, "after loading", self.ram_probe)
        except EvalSkipped as exc:
            self._give_up(str(exc))
            raise
        except Exception as exc:  # noqa: BLE001 (a model library can raise anything)
            self._give_up(f"engine '{self.engine.id}' failed to load: {str(exc).strip() or type(exc).__name__}")
            raise EvalSkipped(self.reason) from exc

    def _give_up(self, reason: str) -> None:
        """Unload (also a half-loaded model), and refuse every later segment with the same reason."""
        engine, self.engine, self.loaded, self.reason = self.engine, None, False, reason
        try:
            engine.unload()
        except Exception:  # noqa: BLE001
            pass

    def close(self) -> None:
        """Unload the model if it was loaded. Safe to call twice."""
        if self.loaded and self.engine is not None:
            try:
                self.engine.unload()
            except Exception:  # noqa: BLE001
                pass
        self.loaded = False


def _read_transcript(path: Path) -> str | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != TRANSCRIPT_SCHEMA or not isinstance(data.get("text"), str):
        return None
    return data["text"]


def _write_transcript(path: Path, data: dict[str, Any]) -> None:
    from ..cache import write_text

    write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
