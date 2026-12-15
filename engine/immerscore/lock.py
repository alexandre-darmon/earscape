"""The lock `score.lock.json`: which take and settings each asset uses (PRD 13.3).

Schema `earscape.lock/1`:

    {"schema": "earscape.lock/1",
     "assets": {"<key>": {"kind": "line", "ref": "intro:3", "engine": "voxtral", "model": "...",
                          "seed": 1172, "take": 2, "chosen_by": "auto",
                          "scores": {"cer": 0.021, "duration_ratio": 1.04},
                          "prompt_en": null, "license": "CC-BY-NC-4.0", "source": "generated"}}}

Rules:
- Assets are sorted by key and fields keep the order above, so a re-render gives the same bytes and a
  small diff. The file is rewritten only when its content changes.
- The engine never changes an entry with `chosen_by: owner` (`immerscore pick` writes those).
- `prune(planned_keys)` removes entries whose key is no longer planned (`render --prune`). Give it the
  keys of a full plan (both variants, every node), or it removes entries that are still used.
- The committed lock is `stories/<id>/score.lock.json`. With the forced fake engine it is
  `.cache/immerscore/locks/<story id>.lock.json`, so a fake render never changes the committed file.

Usage: `lock = Lock.load(lock_path(root, folder, story_id, forced))`, then `lock.set_auto(key, entry)`,
`lock.owner_take(key)`, `lock.save()`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import paths
from .cache import AssetCache, write_text

LOCK_SCHEMA = "earscape.lock/1"
LOCK_FILE = "score.lock.json"
ENTRY_FIELDS = (
    "kind",
    "ref",
    "engine",
    "model",
    "seed",
    "take",
    "chosen_by",
    "scores",
    "prompt_en",
    "license",
    "source",
)
SCORE_FIELDS = ("cer", "duration_ratio")


class LockError(RuntimeError):
    pass


def lock_path(root: Path, story_folder: Path, story_id: str, forced: str | None = None) -> Path:
    """The committed lock in the story folder, or the cache lock when an engine is forced."""
    if forced:
        return paths.cache_dir(root) / "locks" / f"{story_id}.lock.json"
    return Path(story_folder) / LOCK_FILE


def normalize_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Fields in the order of 13.3, then any other field the file holds, sorted."""
    ordered = {name: entry.get(name) for name in ENTRY_FIELDS}
    scores = ordered.get("scores")
    if isinstance(scores, dict):
        ordered["scores"] = {name: scores.get(name) for name in SCORE_FIELDS} | {
            name: scores[name] for name in sorted(scores) if name not in SCORE_FIELDS
        }
    for name in sorted(entry):
        if name not in ordered:
            ordered[name] = entry[name]
    return ordered


class Lock:
    def __init__(self, path: Path, assets: dict[str, dict[str, Any]] | None = None):
        self.path = Path(path)
        self.assets: dict[str, dict[str, Any]] = dict(assets or {})
        self._saved: str | None = None

    @classmethod
    def load(cls, path: Path) -> Lock:
        """Read a lock file. A missing file is an empty lock."""
        path = Path(path)
        if not path.is_file():
            return cls(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise LockError(f"{path}: not valid JSON ({exc})") from exc
        if not isinstance(data, dict) or data.get("schema") != LOCK_SCHEMA or not isinstance(data.get("assets"), dict):
            raise LockError(f"{path}: not a lock file (schema must be {LOCK_SCHEMA})")
        lock = cls(path, {str(key): dict(value) for key, value in data["assets"].items() if isinstance(value, dict)})
        lock._saved = path.read_text(encoding="utf-8")
        return lock

    def entry(self, key: str) -> dict[str, Any] | None:
        return self.assets.get(key)

    def is_owner(self, key: str) -> bool:
        entry = self.assets.get(key)
        return bool(entry) and entry.get("chosen_by") == "owner"

    def owner_take(self, key: str) -> int | None:
        """The take pinned by the owner, or None."""
        if not self.is_owner(key):
            return None
        take = self.assets[key].get("take")
        return take if isinstance(take, int) and take >= 1 else None

    def set_auto(self, key: str, entry: dict[str, Any]) -> bool:
        """Write an automatic choice. Owner entries are never changed. Returns True when written."""
        if self.is_owner(key):
            return False
        self.assets[key] = normalize_entry({**entry, "chosen_by": "auto"})
        return True

    def set_owner(self, key: str, entry: dict[str, Any]) -> dict[str, Any]:
        """Pin a take for the owner (`immerscore pick`)."""
        self.assets[key] = normalize_entry({**entry, "chosen_by": "owner"})
        return self.assets[key]

    def prune(self, planned_keys: set[str]) -> list[str]:
        """Remove entries whose key is not planned. Returns the removed keys."""
        removed = sorted(key for key in self.assets if key not in planned_keys)
        for key in removed:
            del self.assets[key]
        return removed

    def to_json(self) -> str:
        assets = {key: normalize_entry(self.assets[key]) for key in sorted(self.assets)}
        return json.dumps({"schema": LOCK_SCHEMA, "assets": assets}, ensure_ascii=False, indent=2) + "\n"

    def save(self) -> bool:
        """Write the lock if its content changed. Returns True when the file was written."""
        text = self.to_json()
        if text == self._saved and self.path.is_file():
            return False
        write_text(self.path, text)
        self._saved = text
        return True


def pick_take(lock: Lock, cache: AssetCache, key: str, take: int) -> dict[str, Any]:
    """Pin `take` of asset `key` for the owner. The take must be in the cache. Raises LockError."""
    if not isinstance(take, int) or take < 1:
        raise LockError(f"invalid take {take}: takes are numbered from 1")
    kind = cache.find(key)
    if kind is None:
        if key in lock.assets:
            raise LockError(
                f"asset {key} is in the lock but not in the cache: run immerscore render, listen to its takes, "
                "then pick one"
            )
        raise LockError(f"unknown asset key {key}: copy it from review.html or the lock")
    takes = cache.takes(kind, key)
    if take not in takes:
        listed = ", ".join(str(number) for number in takes) or "none"
        raise LockError(f"asset {key} has no take {take} (takes in the cache: {listed})")
    meta = cache.read_meta(kind, key)
    info = meta["takes"].get(str(take), {})
    previous = lock.entry(key) or {}
    request = meta.get("request") or {}
    scores = info.get("scores")
    engine = info.get("engine") or meta.get("engine")
    entry = {
        "kind": previous.get("kind") or meta.get("kind") or kind,
        "ref": previous.get("ref") or meta.get("ref"),
        "engine": engine,
        "model": info.get("model", meta.get("model")),
        "seed": info.get("seed"),
        "take": take,
        "scores": scores if isinstance(scores, dict) else None,
        "prompt_en": request.get("prompt_en"),
        "license": info.get("license") or meta.get("license"),
        "source": lock_source(str(engine or ""), info),
    }
    # Where the English prompt came from: the plan reads it back to keep the same key (plan.py).
    translation = meta.get("translation") if isinstance(meta.get("translation"), dict) else {}
    for field, name in (("translated_from", "from"), ("translated_by", "by")):
        value = translation.get(name) or previous.get(field)
        if value:
            entry[field] = value
    return lock.set_owner(key, entry)


def lock_source(engine: str, info: dict[str, Any]) -> str:
    """The lock's `source` of a take: `generated`, `file`, or `library:<file> (<source of index.csv>)`.

    `info` is the take's entry in meta.json, where the library engine records its file and source.
    """
    if engine == "file":
        return "file"
    if engine == "library" and info.get("file"):
        origin = info.get("library_source")
        return f"library:{info['file']}" + (f" ({origin})" if origin else "")
    return "generated"
