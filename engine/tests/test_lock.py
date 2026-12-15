"""The lock score.lock.json (PRD 13.3): schema, stable order, owner entries, prune."""

from __future__ import annotations

import json

import pytest

from immerscore.lock import ENTRY_FIELDS, LOCK_SCHEMA, Lock, LockError, lock_path

ENTRY = {
    "kind": "line",
    "ref": "intro:3",
    "engine": "voxtral",
    "model": "m",
    "seed": 1172,
    "take": 2,
    "scores": {"duration_ratio": 1.04, "cer": 0.021},
    "prompt_en": None,
    "license": "CC-BY-NC-4.0",
    "source": "generated",
}


def test_lock_path_follows_the_forced_engine(tmp_path):
    folder = tmp_path / "stories" / "ep00-la-crue"
    assert lock_path(tmp_path, folder, "ep00-la-crue") == folder / "score.lock.json"
    assert lock_path(tmp_path, folder, "ep00-la-crue", "fake") == (
        tmp_path / ".cache" / "immerscore" / "locks" / "ep00-la-crue.lock.json"
    )


def test_stable_order_and_no_rewrite_when_unchanged(tmp_path):
    path = tmp_path / "score.lock.json"
    lock = Lock(path)
    lock.set_auto("ffff000000000000", {**ENTRY, "ref": "b:1"})
    lock.set_auto("0000ffff00000000", ENTRY)
    assert lock.save() is True
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == LOCK_SCHEMA
    assert list(data["assets"]) == ["0000ffff00000000", "ffff000000000000"]
    assert list(data["assets"]["0000ffff00000000"]) == list(ENTRY_FIELDS)
    assert list(data["assets"]["0000ffff00000000"]["scores"]) == ["cer", "duration_ratio"]
    assert data["assets"]["0000ffff00000000"]["chosen_by"] == "auto"
    text = path.read_text(encoding="utf-8")
    again = Lock.load(path)
    assert again.save() is False
    again.set_auto("ffff000000000000", {**ENTRY, "ref": "b:1"})
    assert again.save() is False
    assert path.read_text(encoding="utf-8") == text and text.endswith("}\n")


def test_owner_entries_are_never_changed_by_the_engine(tmp_path):
    lock = Lock(tmp_path / "score.lock.json")
    lock.set_owner("a3f9c2d17b0e4c55", {**ENTRY, "take": 3})
    assert lock.is_owner("a3f9c2d17b0e4c55") and lock.owner_take("a3f9c2d17b0e4c55") == 3
    assert lock.set_auto("a3f9c2d17b0e4c55", {**ENTRY, "take": 1}) is False
    assert lock.entry("a3f9c2d17b0e4c55")["take"] == 3
    assert lock.entry("a3f9c2d17b0e4c55")["chosen_by"] == "owner"
    assert lock.owner_take("0000000000000000") is None


def test_prune_removes_unplanned_keys(tmp_path):
    lock = Lock(tmp_path / "score.lock.json")
    for key in ("1111111111111111", "2222222222222222", "3333333333333333"):
        lock.set_auto(key, ENTRY)
    lock.set_owner("3333333333333333", ENTRY)
    assert lock.prune({"2222222222222222"}) == ["1111111111111111", "3333333333333333"]
    assert list(lock.assets) == ["2222222222222222"]


def test_unknown_fields_are_kept_after_the_known_ones(tmp_path):
    path = tmp_path / "score.lock.json"
    path.write_text(
        json.dumps(
            {"schema": LOCK_SCHEMA, "assets": {"a3f9c2d17b0e4c55": {"note": "x", **ENTRY, "chosen_by": "owner"}}}
        ),
        encoding="utf-8",
    )
    lock = Lock.load(path)
    lock.save()
    entry = json.loads(path.read_text(encoding="utf-8"))["assets"]["a3f9c2d17b0e4c55"]
    assert list(entry) == [*ENTRY_FIELDS, "note"]


def test_missing_and_invalid_files(tmp_path):
    assert Lock.load(tmp_path / "none.json").assets == {}
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    with pytest.raises(LockError, match="not valid JSON"):
        Lock.load(bad)
    bad.write_text('{"schema": "other", "assets": {}}', encoding="utf-8")
    with pytest.raises(LockError, match="earscape.lock/1"):
        Lock.load(bad)
