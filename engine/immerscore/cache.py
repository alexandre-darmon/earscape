"""Asset cache: `.cache/immerscore/<kind>/<key>/take-<n>.wav` and `meta.json` (PRD 13.3).

Takes are 48 kHz, 32-bit float WAV files. `meta.json` holds the request, the engine and model, and per
take: seed, engine, model, license, duration, compute seconds, transcript and scores. Every write goes
to a temporary file in the same folder, then is renamed, so an interrupted render never leaves a half
file under a final name: a re-run sees which takes exist and continues where it stopped.

Usage:

    cache = AssetCache(root)                       # root = repository root (holds engines.yaml)
    cache.takes("line", key)                       # [1, 2]: take numbers on disk
    audio = cache.read_take("line", key, 1)        # float32, (frames, channels), 48 kHz
    path = cache.take_path("line", key, 1)
    meta = cache.read_meta("line", key)            # {"takes": {"1": {...}}, "auto_take": 1, "flagged": false, ...}

The cache is never committed (`.cache/` is ignored by git).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from . import paths

META_FILE = "meta.json"
META_SCHEMA = "earscape.asset/1"
_TAKE = re.compile(r"^take-(\d+)\.wav$")
_SAFE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class CacheError(RuntimeError):
    pass


class AssetCache:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.dir = paths.cache_dir(self.root)

    def asset_dir(self, kind: str, key: str) -> Path:
        if not _SAFE.match(kind) or not _SAFE.match(key):
            raise CacheError(f"invalid cache kind or key: {kind}/{key}")
        return self.dir / kind / key

    def take_path(self, kind: str, key: str, take: int) -> Path:
        return self.asset_dir(kind, key) / f"take-{int(take)}.wav"

    def takes(self, kind: str, key: str) -> list[int]:
        """Take numbers whose file exists, in order."""
        folder = self.asset_dir(kind, key)
        if not folder.is_dir():
            return []
        numbers = [int(match.group(1)) for path in folder.iterdir() if (match := _TAKE.match(path.name))]
        return sorted(number for number in numbers if number >= 1)

    def has_take(self, kind: str, key: str, take: int) -> bool:
        return self.take_path(kind, key, take).is_file()

    def read_take(self, kind: str, key: str, take: int) -> Any:
        import soundfile

        audio, _ = soundfile.read(str(self.take_path(kind, key, take)), dtype="float32", always_2d=True)
        return audio

    def take_seconds(self, kind: str, key: str, take: int) -> float:
        import soundfile

        info = soundfile.info(str(self.take_path(kind, key, take)))
        return info.frames / info.samplerate if info.samplerate else 0.0

    def write_take(self, kind: str, key: str, take: int, audio: Any) -> Path:
        """Write a take atomically (48 kHz float32 WAV). Returns its path."""
        path = self.take_path(kind, key, take)
        write_wav(path, audio)
        return path

    def read_meta(self, kind: str, key: str) -> dict[str, Any]:
        """meta.json of an asset, or an empty one. A damaged file counts as empty (it is rewritten)."""
        path = self.asset_dir(kind, key) / META_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict):
            data = {}
        data.setdefault("schema", META_SCHEMA)
        if not isinstance(data.get("takes"), dict):
            data["takes"] = {}
        return data

    def write_meta(self, kind: str, key: str, meta: dict[str, Any]) -> Path:
        path = self.asset_dir(kind, key) / META_FILE
        write_text(path, json.dumps(meta, ensure_ascii=False, indent=2, sort_keys=False) + "\n")
        return path

    def find(self, key: str) -> str | None:
        """The kind under which an asset key is cached, or None."""
        if not _SAFE.match(key) or not self.dir.is_dir():
            return None
        for folder in sorted(self.dir.iterdir()):
            if folder.is_dir() and (folder / key).is_dir():
                return folder.name
        return None


def _temp_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp-{os.getpid()}")


def write_wav(path: Path, audio: Any) -> None:
    """Write 48 kHz float32 WAV through a temporary file and a rename."""
    import soundfile

    from .audio.io import SR, as_frames

    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _temp_path(path)
    try:
        soundfile.write(str(temp), as_frames(audio), SR, subtype="FLOAT", format="WAV")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def write_text(path: Path, text: str) -> None:
    """Write a text file through a temporary file and a rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = _temp_path(path)
    try:
        temp.write_text(text, encoding="utf-8")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
