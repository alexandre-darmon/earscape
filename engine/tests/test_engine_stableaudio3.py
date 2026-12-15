"""The `stableaudio3` engine (Stable Audio 3 small through mlx-audio) with the model library mocked.

CI never installs mlx or mlx-audio. A stand-in for `mlx_audio.music` records what the engine sends:
the model id per kind, and the documented call `model.generate(text=, duration=, steps=, seed=)`.
"""

from __future__ import annotations

import sys
import types

import numpy as np
import pytest

from immerscore.audio.io import SR
from immerscore.engines.base import EngineError, EngineRegistry, Request
from immerscore.engines.stableaudio3 import ONE_SHOT_SECONDS, StableAudio3Engine
from immerscore.generate import generate_assets
from immerscore.lock import Lock, lock_path
from immerscore.plan import plan_story
from immerscore.score.parser import load_story

from .generation_helpers import MINI_SCORE, DummyEngine, DummyStt, TestRegistry, write_story

MODEL_RATE = 44_100
SFX_MODEL = "mlx-community/stable-audio-3-small-sfx"
MUSIC_MODEL = "mlx-community/stable-audio-3-small-music"


class FakeStableAudio:
    """Stands for mlx-audio's Stable Audio 3 model: stereo 44.1 kHz audio of the asked duration."""

    sample_rate = MODEL_RATE

    def __init__(self, model_id, record, shape):
        self.model_id = model_id
        self.record = record
        self.shape = shape  # function (frames, seed) -> (frames, 2) audio

    def generate(self, text, *, duration=30.0, steps=8, seed=0, cfg_scale=1.0, negative_prompt=None, lyrics=None):
        self.record.append(
            ("generate", self.model_id, {"text": text, "duration": duration, "steps": steps, "seed": seed})
        )
        frames = round(duration * MODEL_RATE)
        yield types.SimpleNamespace(audio=self.shape(frames, seed), sample_rate=MODEL_RATE)


def noise(frames, seed):
    return (0.3 * np.random.default_rng(seed).standard_normal((frames, 2))).astype(np.float32)


@pytest.fixture
def sa3(monkeypatch, tmp_path):
    """Stand-ins for mlx.core and mlx_audio.music. Returns a holder with the recorded calls."""
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path / "hf"))  # no local copy: load() gets the model id
    holder = types.SimpleNamespace(calls=[], shape=noise)
    core = types.ModuleType("mlx.core")
    core.clear_cache = lambda: holder.calls.append(("unload",))
    package = types.ModuleType("mlx")
    package.core = core
    music = types.ModuleType("mlx_audio.music")

    def load(model_id):
        holder.calls.append(("load", model_id))
        return FakeStableAudio(model_id, holder.calls, lambda frames, seed: holder.shape(frames, seed))

    music.load = load
    for name, module in {
        "mlx": package,
        "mlx.core": core,
        "mlx_audio": types.ModuleType("mlx_audio"),
        "mlx_audio.music": music,
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    return holder


def test_one_model_per_kind_and_no_singing():
    assert StableAudio3Engine("sfx").model == SFX_MODEL
    assert StableAudio3Engine("music").model == MUSIC_MODEL
    engine = StableAudio3Engine("sfx")
    assert engine.license == "Stability AI Community License" and engine.needs_prompt_en and engine.loads_model
    for kind in ("sing", "tts"):
        with pytest.raises(EngineError, match="makes sfx and music"):
            StableAudio3Engine(kind)
    ok, reason = EngineRegistry({}).create("stableaudio3", "sing").available()
    assert not ok and "makes sfx and music, not 'sing'" in reason


def test_unavailable_without_the_extra():
    ok, reason = StableAudio3Engine("music").available()
    assert (
        not ok
        and reason == "mlx_audio not installed (uv sync --project engine --extra stableaudio3, Apple Silicon only)"
    )


def test_generates_with_the_documented_call(sa3):
    engine = StableAudio3Engine("music")
    assert engine.available() == (True, "mlx-audio installed")
    engine.load()
    request = Request(kind="music", prompt="nappe de violoncelle", prompt_en="slow low cello drone", duration=30.0)
    audio = engine.generate(request, seed=1172)
    assert sa3.calls[0] == ("load", MUSIC_MODEL)
    assert sa3.calls[1] == (
        "generate",
        MUSIC_MODEL,
        {"text": "slow low cello drone", "duration": 30.0, "steps": 8, "seed": 1172},
    )
    assert audio.dtype == np.float32 and audio.shape == (30 * SR, 2)  # 44.1 kHz stereo -> 48 kHz stereo
    engine.unload()
    assert sa3.calls[-1] == ("unload",)
    with pytest.raises(EngineError, match="load\\(\\) was not called"):
        engine.generate(request, seed=1)


def test_one_shot_without_dur_is_generated_short_then_trimmed(sa3):
    def burst(frames, seed):
        audio = np.zeros((frames, 2), dtype=np.float32)
        audio[MODEL_RATE // 2 : MODEL_RATE * 3 // 2] = 0.5  # 1 s of sound between 0.5 s and 1.5 s
        return audio

    sa3.shape = burst
    engine = StableAudio3Engine("sfx")
    engine.load()
    audio = engine.generate(Request(kind="sfx", prompt="porte", prompt_en="door slam"), seed=3)
    assert sa3.calls[1][2]["duration"] == ONE_SHOT_SECONDS == 5.0
    assert abs(audio.shape[0] / SR - 1.06) < 0.01  # 1 s of sound plus 30 ms kept on each side
    with_dur = engine.generate(Request(kind="sfx", prompt_en="door slam", duration=4.0), seed=3)
    assert with_dur.shape[0] == 4 * SR  # a cue with dur= keeps the asked length, silence included
    sa3.shape = lambda frames, seed: np.zeros((frames, 2), dtype=np.float32)
    with pytest.raises(EngineError, match="returned silence"):
        engine.generate(Request(kind="sfx", prompt_en="door slam"), seed=3)


def test_refuses_what_the_model_cannot_do(sa3):
    engine = StableAudio3Engine("sfx")
    engine.load()
    with pytest.raises(EngineError, match="needs an English prompt"):
        engine.generate(Request(kind="sfx", prompt="porte qui claque"), seed=1)
    with pytest.raises(EngineError, match="at most 120 s of audio"):
        engine.generate(Request(kind="sfx", prompt_en="rain", duration=121.0), seed=1)
    with pytest.raises(EngineError, match="loaded the sfx model, not the music one"):
        engine.generate(Request(kind="music", prompt_en="cello", duration=10.0), seed=1)
    assert [call for call in sa3.calls if call[0] == "generate"] == []


def test_an_old_mlx_audio_without_music_models_fails_to_load(sa3, monkeypatch):
    monkeypatch.setitem(sys.modules, "mlx_audio.music", None)  # import raises ImportError
    engine = StableAudio3Engine("sfx")
    with pytest.raises(EngineError, match="mlx-audio 0.6.11 or later.*--extra stableaudio3"):
        engine.load()


def test_render_loads_the_sfx_and_music_models_one_after_the_other(sa3, tmp_path):
    """generate.py groups takes by engine and kind, so each kind gets its own model and the RAM guard."""
    score = MINI_SCORE.replace('[SFX porte qui claque | en="door slam"]', '[MUSIC violoncelle | en="cello drone"]')
    folder = write_story(tmp_path, score)
    config = {
        "tts": ["dummy"],
        "sfx": ["stableaudio3", "fake"],
        "music": ["stableaudio3", "fake"],
        "sing": ["fake"],
        "stt_eval": {"engine": "dummystt"},
    }
    registry = TestRegistry(config, {"dummy": DummyEngine("dummy", "tts"), "dummystt": DummyStt()})
    plan = plan_story(load_story(folder)[0], tmp_path, registry)
    rain, cello = plan.asset("rich", "intro:cue:1"), plan.asset("rich", "intro:cue:2")
    assert (rain.engine, rain.model, rain.fallbacks) == ("stableaudio3", SFX_MODEL, ["fake"])
    assert (cello.engine, cello.model) == ("stableaudio3", MUSIC_MODEL)
    probes = []

    def ram_probe():
        probes.append(sa3.calls[-1][0] if sa3.calls else None)
        return 100, 90

    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, ram_probe=ram_probe)
    assert report.ok and report.fallbacks == []
    events = [(call[0], call[1] if len(call) > 1 else None) for call in sa3.calls]
    assert events == [
        ("load", SFX_MODEL),
        ("generate", SFX_MODEL),
        ("unload", None),
        ("load", MUSIC_MODEL),
        ("generate", MUSIC_MODEL),
        ("unload", None),
    ]
    entry = lock.entry(cello.key)
    assert (entry["engine"], entry["model"], entry["license"]) == (
        "stableaudio3",
        MUSIC_MODEL,
        "Stability AI Community License",
    )
    assert lock.entry(rain.key)["model"] == SFX_MODEL
    assert probes.count("load") >= 2  # free RAM was measured right after each model load (RAM guard)
