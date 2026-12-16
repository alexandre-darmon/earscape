"""Engine interface, registry and fake engine (PRD 13.4)."""

from __future__ import annotations

import numpy as np
import pytest

from immerscore.audio.io import SR
from immerscore.engines.base import Engine, EngineError, EngineRegistry, Request, forced_engine, load_config
from immerscore.engines.fake import FakeEngine

from .conftest import REPO

TEXT = "Il pleut depuis trois jours sur Vaulx. Ce soir, la Lorne ne chante plus."


def generate(kind, seed=7, **fields):
    return FakeEngine(kind).generate(Request(kind=kind, **fields), seed)


@pytest.mark.parametrize(
    "kind, fields, channels",
    [
        ("tts", {"text": TEXT}, 1),
        ("sfx", {"prompt": "porte"}, 1),
        ("sfx", {"prompt": "pluie", "params": {"cue": "AMBIENCE"}}, 2),
        ("music", {"prompt": "violoncelle"}, 2),
        ("sing", {"prompt": "berceuse"}, 1),
    ],
)
def test_fake_audio_format(kind, fields, channels):
    audio = generate(kind, **fields)
    assert audio.dtype == np.float32
    assert audio.ndim == 2 and audio.shape[1] == channels
    assert np.all(np.isfinite(audio))
    assert 0.0 < np.max(np.abs(audio)) <= 1.0


@pytest.mark.parametrize("kind", ["tts", "sfx", "music", "sing"])
def test_fake_is_deterministic(kind):
    first = generate(kind, seed=1172, text=TEXT, duration=2.0)
    again = generate(kind, seed=1172, text=TEXT, duration=2.0)
    other = generate(kind, seed=1173, text=TEXT, duration=2.0)
    assert np.array_equal(first, again)
    assert not np.array_equal(first, other)


def test_fake_speech_lasts_about_14_characters_per_second():
    audio = generate("tts", text=TEXT)
    assert audio.shape[0] / SR == pytest.approx(len(TEXT) / 14.0, abs=1 / SR)


@pytest.mark.parametrize("kind", ["tts", "sfx", "music", "sing"])
def test_fake_honours_the_requested_duration(kind):
    assert generate(kind, text="x", duration=3.5).shape[0] == int(3.5 * SR)


def test_fake_default_durations():
    assert generate("sfx").shape[0] == 2 * SR
    assert generate("sfx", params={"cue": "AMBIENCE"}).shape[0] == 30 * SR
    assert generate("sing").shape[0] == 8 * SR
    assert generate("tts", text="").shape[0] == int(0.3 * SR)


def test_fake_implements_the_engine_protocol():
    engine = FakeEngine("tts")
    assert isinstance(engine, Engine)
    assert engine.available() == (True, "built in")
    engine.load()
    engine.unload()
    with pytest.raises(EngineError):
        FakeEngine("translate")


def test_registry_reads_the_order_of_engines_yaml():
    registry = EngineRegistry(load_config(REPO))
    assert registry.order("tts") == ["voxtral", "fake"]
    assert registry.order("sfx")[-1] == "fake"
    assert registry.order("translate") == ["ollama"]
    assert registry.order("stt") == ["mlx-whisper"]
    # Without mlx-audio (CI, Linux), voxtral is not available, so the first available engine is fake.
    assert registry.select("tts").id == "fake"
    reasons = {engine.id: engine.available()[1] for engine in registry.candidates("sfx")}
    assert reasons["stableaudio3"].startswith("mlx_audio not installed (uv sync --project engine --extra stableaudio3")
    assert reasons["woosh"].startswith("no adapter yet")


def test_registry_named_and_forced_engines():
    registry = EngineRegistry({"tts": ["voxtral", "fake"]})
    with pytest.raises(EngineError, match="voxtral: .*not installed"):
        registry.select("tts", "voxtral")
    forced = EngineRegistry({"tts": ["voxtral"]}, forced="fake")
    assert forced.select("tts", "voxtral").id == "fake"
    with pytest.raises(EngineError):
        EngineRegistry({"tts": ["voxtral"]}).select("tts")
    with pytest.raises(EngineError):
        EngineRegistry({}).order("video")


def test_forced_engine_from_option_or_environment():
    assert forced_engine(None, {}) is None
    assert forced_engine("fake", {}) == "fake"
    assert forced_engine(None, {"IMMERSCORE_ENGINE": "fake"}) == "fake"
    with pytest.raises(EngineError):
        forced_engine(None, {"IMMERSCORE_ENGINE": "voxtral"})
