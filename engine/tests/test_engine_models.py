"""Model engines (Voxtral, Chatterbox, mlx-whisper) with the model libraries mocked.

CI never installs mlx, mlx-audio or mlx-whisper. These tests put small stand-ins in sys.modules and
check what the engines send to them: voice, chunks, seed, language, sample rates.
"""

from __future__ import annotations

import subprocess
import sys
import types
from dataclasses import dataclass

import numpy as np
import pytest

from immerscore.audio.io import SR
from immerscore.engines.base import EngineError, EngineRegistry, Request
from immerscore.engines.common import CHUNK_GAP, load_local_first, split_text
from immerscore.engines.stt_mlx_whisper import MlxWhisperEngine
from immerscore.engines.tts_chatterbox import ChatterboxEngine
from immerscore.engines.tts_voxtral import VoxtralEngine

from .conftest import REPO

LONG = (
    "Il pleut depuis trois jours sur Vaulx, et la rivière monte encore. "
    "Au bout de la rue, le chemin se sépare, et personne ne sait quel côté prendre. "
) * 4


@dataclass
class Result:
    audio: np.ndarray
    sample_rate: int = 24_000


class FakeTtsModel:
    """Stands for an mlx-audio model: 100 samples at 24 kHz per character."""

    sample_rate = 24_000

    def __init__(self, record):
        self.record = record

    def generate(self, text, voice=None, **kwargs):
        self.record.append(("generate", text, voice, kwargs))
        yield Result(np.full(len(text) * 100, 0.1, dtype=np.float32))


class StyledTtsModel(FakeTtsModel):
    def generate(self, text, voice=None, instruct=None, **kwargs):
        self.record.append(("generate", text, voice, {"instruct": instruct, **kwargs}))
        yield Result(np.full(len(text) * 100, 0.1, dtype=np.float32))


class CloningModel(FakeTtsModel):
    def prepare_conditionals(self, path, rate):
        self.record.append(("prepare", path, rate))
        return f"conds:{path}"


@pytest.fixture
def mlx(monkeypatch):
    """Stand-ins for mlx.core, mlx_audio and mistral_common. Returns the list of recorded calls."""
    record: list = []
    core = types.ModuleType("mlx.core")
    core.random = types.SimpleNamespace(seed=lambda value: record.append(("seed", value)))
    core.clear_cache = lambda: record.append(("clear_cache",))
    package = types.ModuleType("mlx")
    package.core = core
    utils = types.ModuleType("mlx_audio.tts.utils")
    utils.model_class = FakeTtsModel
    utils.load_model = lambda model_id: (record.append(("load", model_id)), utils.model_class(record))[1]
    for name, module in {
        "mlx": package,
        "mlx.core": core,
        "mlx_audio": types.ModuleType("mlx_audio"),
        "mlx_audio.tts": types.ModuleType("mlx_audio.tts"),
        "mlx_audio.tts.utils": utils,
        "mistral_common": types.ModuleType("mistral_common"),
    }.items():
        monkeypatch.setitem(sys.modules, name, module)
    record_holder = types.SimpleNamespace(calls=record, utils=utils)
    return record_holder


def test_importing_immerscore_needs_no_model_library():
    code = (
        "import sys, immerscore.cli, immerscore.plan, immerscore.generate, immerscore.engines.tts_voxtral, "
        "immerscore.engines.tts_chatterbox, immerscore.engines.stt_mlx_whisper, immerscore.engines.stableaudio3; "
        "print(sorted(m for m in ('mlx', 'mlx_audio', 'mlx_whisper', 'mistral_common') if m in sys.modules))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_unavailable_without_the_extras():
    ok, reason = VoxtralEngine().available()
    assert not ok and "uv sync --project engine --extra voxtral" in reason
    assert "--extra chatterbox" in ChatterboxEngine().available()[1]
    assert "--extra whisper" in MlxWhisperEngine("stt", {"model": "m"}).available()[1]
    with pytest.raises(EngineError):
        VoxtralEngine("sfx")


def test_split_text_mirrors_book2audio():
    chunks = split_text(LONG)
    assert len(chunks) > 1 and all(len(chunk) <= 350 for chunk in chunks)
    assert " ".join(chunks) == LONG.strip()
    assert all(chunk.endswith(".") for chunk in chunks)
    assert split_text("M. Dupont arrive. Il pleut.", 20) == ["M. Dupont arrive.", "Il pleut."]
    no_stop = "mot " * 120
    assert all(len(chunk) <= 350 for chunk in split_text(no_stop))
    sentence = "Le pont tremble, " * 30 + "et tu cours."
    assert all(len(chunk) <= 350 and not chunk.startswith(",") for chunk in split_text(sentence))


def test_voxtral_generates_in_chunks_with_seed_and_voice(mlx):
    engine = VoxtralEngine()
    assert engine.available() == (True, "mlx-audio installed")
    assert engine.voices("fr") == ["fr_female", "fr_male"] and engine.voices("fr-FR") == ["fr_female", "fr_male"]
    engine.load()
    request = Request(kind="tts", text=LONG, voice="fr_male", style="voix grave; dur")
    audio = engine.generate(request, seed=1172)
    calls = mlx.calls
    assert calls[0] == ("load", "mlx-community/Voxtral-4B-TTS-2603-mlx-4bit")
    assert calls[1] == ("seed", 1172)
    generated = [call for call in calls if call[0] == "generate"]
    assert len(generated) == len(split_text(LONG)) and all(call[2] == "fr_male" for call in generated)
    assert all(call[3] == {} for call in generated)  # no style input: the style is not sent
    chars = sum(len(call[1]) for call in generated)
    gaps = (len(generated) - 1) * int(CHUNK_GAP * 24_000)
    assert audio.dtype == np.float32 and audio.shape == ((chars * 100 + gaps) * 2, 1)  # 24 kHz -> 48 kHz
    engine.unload()
    assert ("clear_cache",) in calls


def test_voxtral_sends_the_style_when_the_model_takes_one(mlx):
    mlx.utils.model_class = StyledTtsModel
    engine = VoxtralEngine()
    engine.load()
    engine.generate(Request(kind="tts", text="Bonjour.", voice="fr_female", style="chaleureux"), seed=1)
    assert mlx.calls[-1][3] == {"instruct": "chaleureux"}


def test_voxtral_refuses_a_todo_voice_or_no_load(mlx):
    engine = VoxtralEngine()
    with pytest.raises(EngineError, match="load\\(\\) was not called"):
        engine.generate(Request(kind="tts", text="Bonjour.", voice="fr_female"), seed=1)
    engine.load()
    with pytest.raises(EngineError, match="needs a voice id"):
        engine.generate(Request(kind="tts", text="Bonjour.", voice="TODO"), seed=1)


def test_chatterbox_clones_a_reference_once(mlx, tmp_path):
    mlx.utils.model_class = CloningModel
    reference = tmp_path / "bastien.wav"
    reference.write_bytes(b"RIFF")
    engine = ChatterboxEngine()
    assert engine.voices("fr") == [] and engine.needs_reference
    engine.load()
    request = Request(kind="tts", text="Je sais pourquoi tu viens.", reference=str(reference), lang="fr")
    engine.generate(request, seed=1)
    engine.generate(request, seed=2)
    prepares = [call for call in mlx.calls if call[0] == "prepare"]
    assert prepares == [("prepare", str(reference), 24_000)]
    generated = [call for call in mlx.calls if call[0] == "generate"]
    assert generated[0][3] == {"lang_code": "fr", "verbose": False, "conds": f"conds:{reference}"}
    assert [call[1] for call in mlx.calls if call[0] == "seed"] == [1, 2]
    with pytest.raises(EngineError, match="reference recording"):
        engine.generate(Request(kind="tts", text="Non.", lang="fr"), seed=1)


def test_whisper_transcribes_16k_mono_in_the_story_language(monkeypatch):
    calls = []

    def transcribe(audio, **kwargs):
        calls.append((audio, kwargs))
        return {"text": "  Il pleut sur Vaulx.  "}

    holder = types.SimpleNamespace(model="loaded", model_path="path")
    whisper = types.ModuleType("mlx_whisper")
    whisper.transcribe = transcribe
    inner = types.ModuleType("mlx_whisper.transcribe")
    inner.ModelHolder = holder
    monkeypatch.setitem(sys.modules, "mlx_whisper", whisper)
    monkeypatch.setitem(sys.modules, "mlx_whisper.transcribe", inner)
    registry = EngineRegistry({"stt_eval": {"engine": "mlx-whisper", "model": "mlx-community/whisper-large-v3-turbo"}})
    engine = registry.select("stt")
    assert engine.model == "mlx-community/whisper-large-v3-turbo"
    engine.load()
    stereo = np.zeros((SR, 2), dtype=np.float32)
    assert engine.transcribe(stereo, "fr-FR", reference="ignored") == "Il pleut sur Vaulx."
    audio, kwargs = calls[0]
    assert audio.shape == (16_000,) and audio.dtype == np.float32
    assert kwargs["language"] == "fr" and kwargs["path_or_hf_repo"] == "mlx-community/whisper-large-v3-turbo"
    engine.unload()
    assert holder.model is None
    assert MlxWhisperEngine("stt", {"model": "TODO"}).available() == (
        False,
        "no model set: give stt_eval.model in engines.yaml",
    )


def test_load_local_first_goes_offline_when_a_copy_exists(monkeypatch, tmp_path):
    constants = types.ModuleType("huggingface_hub.constants")
    constants.HF_HUB_OFFLINE = False
    monkeypatch.setitem(sys.modules, "huggingface_hub", types.ModuleType("huggingface_hub"))
    monkeypatch.setitem(sys.modules, "huggingface_hub.constants", constants)
    monkeypatch.setenv("HF_HUB_CACHE", str(tmp_path))
    seen = []

    def load(model_id):
        seen.append(constants.HF_HUB_OFFLINE)
        return "model"

    assert load_local_first("org/model", load) == "model" and seen == [False]  # first use: download
    snapshot = tmp_path / "models--org--model" / "snapshots" / "abc"
    snapshot.mkdir(parents=True)
    (snapshot / "config.json").write_text("{}")
    assert load_local_first("org/model", load) == "model" and seen[-1] is True
    assert constants.HF_HUB_OFFLINE is False


def test_registry_creates_every_engine_of_engines_yaml():
    import yaml

    config = yaml.safe_load((REPO / "engines.yaml").read_text(encoding="utf-8"))
    registry = EngineRegistry(config)
    assert registry.create("voxtral", "tts").model == "mlx-community/Voxtral-4B-TTS-2603-mlx-4bit"
    assert registry.create("chatterbox", "tts").license == "MIT"
    assert registry.create("mlx-whisper", "stt").model == "mlx-community/whisper-large-v3-turbo"
    assert registry.create("stableaudio3", "music").model == "mlx-community/stable-audio-3-small-music"
    assert "--extra stableaudio3" in registry.create("stableaudio3", "sfx").available()[1]
    for engine_id in ("woosh", "soulx"):
        ok, reason = registry.create(engine_id, "sfx").available()
        assert not ok and reason.startswith("no adapter yet")
    assert registry.create("voxtral", "sfx").available()[0] is False
