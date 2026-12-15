"""The `file` engine: files of assets/ in any format soundfile reads, resampled to 48 kHz."""

from __future__ import annotations

import numpy as np
import pytest
import soundfile

from immerscore.audio.io import SR
from immerscore.engines.base import Engine, EngineError, EngineRegistry, Request
from immerscore.engines.file import FileEngine


def request(path) -> Request:
    return Request(kind="sfx", prompt="cloche", params={"file": str(path)})


def test_reads_and_resamples_a_flac_file(tmp_path):
    path = tmp_path / "bell.flac"
    t = np.arange(44_100) / 44_100
    stereo = np.stack([np.sin(2 * np.pi * 440 * t), 0.5 * np.sin(2 * np.pi * 440 * t)], axis=1) * 0.5
    soundfile.write(str(path), stereo, 44_100)
    audio = FileEngine("sfx").generate(request(path), seed=1)
    assert audio.dtype == np.float32 and audio.shape[1] == 2
    assert audio.shape[0] == pytest.approx(SR, abs=2)
    assert float(np.max(np.abs(audio[:, 0]))) == pytest.approx(0.5, abs=0.02)


def test_mono_stays_mono_and_extra_channels_are_dropped(tmp_path):
    mono = tmp_path / "hum.wav"
    soundfile.write(str(mono), np.zeros(SR // 2, dtype=np.float32), SR, subtype="FLOAT")
    assert FileEngine("sing").generate(request(mono), seed=1).shape == (SR // 2, 1)
    surround = tmp_path / "room.wav"
    soundfile.write(str(surround), np.ones((100, 4), dtype=np.float32) * [0.1, 0.2, 0.3, 0.4], SR, subtype="FLOAT")
    audio = FileEngine("sfx").generate(request(surround), seed=1)
    assert audio.shape == (100, 2) and audio[0, 1] == pytest.approx(0.2)


def test_errors_and_registry(tmp_path):
    engine = FileEngine("music")
    assert isinstance(engine, Engine)
    assert engine.available() == (True, "reads files from the story's assets/ folder")
    with pytest.raises(EngineError, match="needs a cue with file="):
        engine.generate(Request(kind="tts", text="Bonjour"), seed=1)
    with pytest.raises(EngineError, match="file not found"):
        engine.generate(request(tmp_path / "missing.wav"), seed=1)
    (tmp_path / "broken.wav").write_bytes(b"not audio")
    with pytest.raises(EngineError, match="cannot read broken.wav"):
        engine.generate(request(tmp_path / "broken.wav"), seed=1)
    assert EngineRegistry({}).create("file", "sfx").id == "file"
    assert EngineRegistry({}).create("file", "stt").available()[0] is False
