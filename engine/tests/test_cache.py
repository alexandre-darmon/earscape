"""Asset cache: take files, meta.json and atomic writes (PRD 13.3, 17.3)."""

from __future__ import annotations

import json

import numpy as np
import pytest
import soundfile

from immerscore.audio.io import SR
from immerscore.cache import AssetCache, CacheError

KEY = "a3f9c2d17b0e4c55"


def test_take_round_trip_is_48k_float32(tmp_path):
    cache = AssetCache(tmp_path)
    audio = np.linspace(-0.5, 0.5, SR, dtype=np.float32)
    path = cache.write_take("line", KEY, 1, audio)
    assert path == tmp_path / ".cache" / "immerscore" / "line" / KEY / "take-1.wav"
    info = soundfile.info(str(path))
    assert (info.samplerate, info.subtype, info.channels) == (SR, "FLOAT", 1)
    back = cache.read_take("line", KEY, 1)
    assert back.dtype == np.float32 and back.shape == (SR, 1)
    assert np.array_equal(back[:, 0], audio)
    assert cache.take_seconds("line", KEY, 1) == pytest.approx(1.0)


def test_takes_are_listed_in_order_and_temporary_files_are_ignored(tmp_path):
    cache = AssetCache(tmp_path)
    for take in (2, 10, 1):
        cache.write_take("sfx", KEY, take, np.zeros((10, 2), dtype=np.float32))
    folder = cache.asset_dir("sfx", KEY)
    (folder / ".take-3.wav.tmp-123").write_bytes(b"half written")
    (folder / "take-x.wav").write_bytes(b"")
    assert cache.takes("sfx", KEY) == [1, 2, 10]
    assert cache.has_take("sfx", KEY, 2) and not cache.has_take("sfx", KEY, 3)
    assert cache.takes("sfx", "0000000000000000") == []
    assert cache.find(KEY) == "sfx" and cache.find("ffffffffffffffff") is None


def test_meta_round_trip_and_damaged_meta(tmp_path):
    cache = AssetCache(tmp_path)
    assert cache.read_meta("line", KEY) == {"schema": "earscape.asset/1", "takes": {}}
    meta = {"key": KEY, "takes": {"1": {"seed": 7, "transcript": "Il pleut."}}}
    path = cache.write_meta("line", KEY, meta)
    assert json.loads(path.read_text(encoding="utf-8"))["takes"]["1"]["transcript"] == "Il pleut."
    assert cache.read_meta("line", KEY)["takes"]["1"]["seed"] == 7
    path.write_text("{not json", encoding="utf-8")
    assert cache.read_meta("line", KEY)["takes"] == {}


def test_an_interrupted_write_leaves_no_take(tmp_path, monkeypatch):
    cache = AssetCache(tmp_path)

    def broken_write(file, data, samplerate, **kwargs):
        with open(file, "wb") as handle:
            handle.write(b"RIFF partial")
        raise KeyboardInterrupt

    monkeypatch.setattr(soundfile, "write", broken_write)
    with pytest.raises(KeyboardInterrupt):
        cache.write_take("line", KEY, 1, np.zeros(10, dtype=np.float32))
    assert cache.takes("line", KEY) == []
    assert list(cache.asset_dir("line", KEY).iterdir()) == []


def test_invalid_names_are_refused(tmp_path):
    cache = AssetCache(tmp_path)
    with pytest.raises(CacheError):
        cache.asset_dir("line", "../../etc")
    with pytest.raises(CacheError):
        cache.asset_dir("Line", KEY)
