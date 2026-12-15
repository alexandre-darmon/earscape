"""The `library` engine: index, keyword score, length, and its license and source in the lock (PRD 13.4.2)."""

from __future__ import annotations

import numpy as np
import pytest
import soundfile

from immerscore.audio.io import SR
from immerscore.cache import AssetCache
from immerscore.engines.base import EngineRegistry, Request, UnavailableEngine
from immerscore.engines.library import LibraryEngine, best_match, parse_keywords, words
from immerscore.export.manifest import licenses_from_lock
from immerscore.generate import generate_assets
from immerscore.lock import Lock, lock_path
from immerscore.plan import plan_story
from immerscore.score.parser import load_story

from .generation_helpers import MINI_SCORE, DummyEngine, DummyStt, TestRegistry, write_story

INDEX = """file,keywords,license,source
rain/heavy.wav,"pluie; pluie forte; toit; rain",CC0-1.0,https://freesound.org/s/1/
rain/light.wav,pluie; bruine,CC0-1.0,own recording
door.wav,porte; claque; door,CC-BY-4.0,Jane Doe (freesound.org/s/2/)
river.flac,rivière; eau; river,CC0-1.0,own recording
"""


def make_library(folder, index: str = INDEX):
    """A library folder with short generated sounds (44.1 kHz, so the engine resamples them) and an index."""
    rng = np.random.default_rng(7)
    files = {"rain/heavy.wav": (2.0, 2), "rain/light.wav": (2.0, 1), "door.wav": (0.6, 1), "river.flac": (3.0, 1)}
    for name, (seconds, channels) in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        audio = 0.2 * rng.standard_normal((int(seconds * 44_100), channels))
        soundfile.write(str(path), audio, 44_100)
    (folder / "index.csv").write_text(index, encoding="utf-8")
    return folder


def library(tmp_path, index: str = INDEX, kind: str = "sfx") -> LibraryEngine:
    make_library(tmp_path / "lib", index)
    engine = EngineRegistry({"library": {"path": "lib"}}, root=tmp_path).create("library", kind)
    assert isinstance(engine, LibraryEngine), engine.available()
    return engine


def test_normalized_words_and_keywords():
    assert words("Pluie battante sur des toits d'ardoise") == [
        "pluie",
        "battante",
        "sur",
        "des",
        "toit",
        "d",
        "ardoise",
    ]
    assert words("Rivière, ÉCLUSES !") == ["riviere", "ecluse"] == words("riviere ecluse")
    assert words("Les eaux") == ["les", "eau"]
    assert parse_keywords("pluie; pluie forte, toit;;") == (("pluie",), ("pluie", "forte"), ("toit",))


def test_index_is_read_from_the_path_of_engines_yaml(tmp_path):
    engine = library(tmp_path)
    ok, reason = engine.available()
    assert ok and "4 sounds" in reason
    assert engine.model.startswith("index-") and len(engine.model) == len("index-") + 12
    assert engine.needs_prompt_en is False and engine.loads_model is False


def test_score_prefers_more_and_longer_keywords_then_specific_files_then_names(tmp_path):
    engine = library(tmp_path)
    assert engine.match(Request(kind="sfx", prompt="Pluie battante sur des toits d'ardoise")).sound.file == (
        "rain/heavy.wav"
    )
    found = engine.match(Request(kind="sfx", prompt="une pluie forte"))
    assert (found.sound.file, found.score) == ("rain/heavy.wav", 3)  # "pluie" 1 + "pluie forte" 2
    # "pluie" alone: both rain files score 1; light.wav has 2 keywords (1 of 2 matched) against 4: more specific.
    assert engine.match(Request(kind="sfx", prompt="pluie")).sound.file == "rain/light.wav"
    sounds = list(engine.sounds)
    tie = [sounds[1], sounds[0]]
    assert (
        best_match(tie, "toit pluie bruine porte").sound.file
        == best_match(sounds, "toit pluie bruine porte").sound.file
    )


def test_english_prompt_first_then_the_description(tmp_path):
    engine = library(tmp_path)
    assert engine.match(Request(kind="sfx", prompt="Une porte claque", prompt_en="a door slams")).text == "a door slams"
    found = engine.match(Request(kind="sfx", prompt="La rivière gronde", prompt_en="roaring flood"))
    assert (found.sound.file, found.text) == ("river.flac", "La rivière gronde")


def test_nothing_matches_is_an_error_that_names_the_cue(tmp_path):
    engine = library(tmp_path)
    with pytest.raises(Exception, match='no sound of the library matches "un violoncelle grave"'):
        engine.generate(Request(kind="music", prompt="un violoncelle grave"), 1)


def test_lengths_loop_and_cut(tmp_path):
    engine = library(tmp_path)
    bed = engine.generate(
        Request(kind="sfx", prompt="pluie forte", duration=30.0, params={"cue": "AMBIENCE", "loop": True}), 1
    )
    assert bed.shape == (30 * SR, 2) and bed.dtype == np.float32
    short = engine.generate(Request(kind="sfx", prompt="rivière", duration=1.0, params={"loop": True}), 1)
    assert short.shape == (SR, 1)
    natural = engine.generate(Request(kind="sfx", prompt="porte"), 1)
    assert natural.shape[0] == pytest.approx(0.6 * SR, abs=2)
    longer_dur = engine.generate(Request(kind="sfx", prompt="porte", duration=4.0), 1)
    assert longer_dur.shape[0] == natural.shape[0]  # a one-shot keeps its natural length
    cut = engine.generate(Request(kind="sfx", prompt="rivière", duration=1.5), 1)
    assert cut.shape[0] == int(1.5 * SR) and abs(float(cut[-1, 0])) < 1e-3  # cut with a fade
    again = engine.generate(Request(kind="sfx", prompt="rivière", duration=1.5), 999)
    assert np.array_equal(cut, again)  # the seed does not change the choice
    assert engine.take_details(Request(kind="sfx", prompt="porte")) == {
        "file": "door.wav",
        "license": "CC-BY-4.0",
        "source": "Jane Doe (freesound.org/s/2/)",
    }


@pytest.mark.parametrize(
    "index, reason",
    [
        ("file,keywords,license\nrain/heavy.wav,pluie,CC0-1.0\n", "missing: source"),
        ("file,keywords,license,source\nmissing.wav,pluie,CC0-1.0,x\n", "index.csv:2: file not found: missing.wav"),
        ("file,keywords,license,source\n../outside.wav,pluie,CC0-1.0,x\n", "must be a path inside the library"),
        ("file,keywords,license,source\ndoor.wav,porte,,x\n", "index.csv:2: empty license"),
        ("file,keywords,license,source\ndoor.wav,;,CC0-1.0,x\n", "index.csv:2: no keyword"),
        ("file,keywords,license,source\n", "lists no sound"),
    ],
)
def test_a_broken_index_makes_the_engine_unavailable_with_the_reason(tmp_path, index, reason):
    make_library(tmp_path / "lib", index)
    (tmp_path / "outside.wav").write_bytes(b"")
    engine = EngineRegistry({"library": {"path": "lib"}}, root=tmp_path).create("library", "sfx")
    ok, why = engine.available()
    assert isinstance(engine, UnavailableEngine) and not ok and reason in why


def test_unset_path_and_other_kinds(tmp_path):
    registry = EngineRegistry({"library": {"path": None}}, root=tmp_path)
    assert "library.path is not set" in registry.create("library", "sfx").available()[1]
    assert (
        "not found"
        in EngineRegistry({"library": {"path": "nope"}}, root=tmp_path).create("library", "sfx").available()[1]
    )
    make_library(tmp_path / "lib")
    assert (
        "not 'sing'"
        in EngineRegistry({"library": {"path": "lib"}}, root=tmp_path).create("library", "sing").available()[1]
    )


def _generate(plan, registry, lock, root):
    return generate_assets(plan, root=root, registry=registry, lock=lock, ram_probe=lambda: (100, 90))


def test_library_is_the_fallback_of_a_failed_sound_model(tmp_path):
    folder = write_story(tmp_path)
    make_library(tmp_path / "lib")
    config = {
        "tts": ["dummy"],
        "sfx": ["sound", "library", "fake"],
        "stt_eval": {"engine": "dummystt"},
        "library": {"path": str(tmp_path / "lib")},
    }
    engines = {
        "dummy": DummyEngine("dummy", "tts"),
        "sound": DummyEngine("sound", "sfx", fail=True),
        "dummystt": DummyStt(),
    }
    registry = TestRegistry(config, engines)
    story, _ = load_story(folder)
    plan = plan_story(story, tmp_path, registry)
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    report = _generate(plan, registry, lock, tmp_path)
    assert report.ok
    assert {(item["ref"], item["to"]) for item in report.fallbacks} == {
        ("intro:cue:1", "library"),
        ("intro:cue:2", "library"),
    }
    door = plan.asset("rich", "intro:cue:2")  # [SFX porte qui claque | en="door slam"]
    info = AssetCache(tmp_path).read_meta("sfx", door.key)["takes"]["1"]
    assert (info["engine"], info["file"], info["license"]) == ("library", "door.wav", "CC-BY-4.0")
    assert info["library_source"] == "Jane Doe (freesound.org/s/2/)" and info["fallback_from"] == "sound"
    entry = lock.entry(door.key)
    assert (entry["engine"], entry["license"]) == ("library", "CC-BY-4.0")
    assert entry["source"] == "library:door.wav (Jane Doe (freesound.org/s/2/))"
    licenses = {item["asset"]: item for item in licenses_from_lock(plan, lock, folder, AssetCache(tmp_path))}
    assert licenses[door.key]["source"] == "library:door.wav" and licenses[door.key]["license"] == "CC-BY-4.0"
    rain = plan.asset("rich", "intro:cue:1")  # [AMBIENCE pluie fine | en="light rain"]: "pluie" matches
    assert lock.entry(rain.key)["source"].startswith("library:rain/")


def test_library_planned_first_when_no_sound_model_is_installed(tmp_path):
    folder = write_story(tmp_path, MINI_SCORE.replace(' | en="door slam"', ""))
    make_library(tmp_path / "lib")
    config = {
        "tts": ["dummy"],
        "sfx": ["woosh", "stableaudio3", "library", "fake"],
        "stt_eval": {"engine": "dummystt"},
        "library": {"path": "lib"},
        "translate": {"engine": "ollama", "model": "TODO"},
    }

    def make_registry():
        registry = TestRegistry(config, {"dummy": DummyEngine("dummy", "tts"), "dummystt": DummyStt()})
        registry.root = tmp_path  # library.path is relative to the repository root
        return registry

    registry = make_registry()
    story, _ = load_story(folder)
    plan = plan_story(story, tmp_path, registry)
    door = plan.asset("rich", "intro:cue:2")
    assert (door.engine, door.source, door.fallbacks) == ("library", "library", ["fake"])
    assert door.model.startswith("index-") and door.request.prompt_en is None and door.translation is None
    assert not [warning for warning in plan.warnings if "English prompt" in warning]  # the library needs none
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    report = _generate(plan, registry, lock, tmp_path)
    assert report.ok and report.fallbacks == []
    assert lock.entry(door.key)["source"] == "library:door.wav (Jane Doe (freesound.org/s/2/))"
    (tmp_path / "lib" / "index.csv").write_text(INDEX + "extra.wav,porte,CC0-1.0,x\n", encoding="utf-8")
    soundfile.write(str(tmp_path / "lib" / "extra.wav"), np.zeros(4410), 44_100)
    again = plan_story(story, tmp_path, make_registry())
    assert again.asset("rich", "intro:cue:2").key != door.key  # an edited index chooses again


def test_an_owner_pick_keeps_the_library_file_and_its_source(tmp_path):
    """`immerscore pick` must record where the picked take comes from, as render does (PRD 17.7)."""
    from immerscore.lock import pick_take

    folder = write_story(tmp_path)
    make_library(tmp_path / "lib")
    config = {
        "tts": ["dummy"],
        "sfx": ["sound", "library", "fake"],
        "stt_eval": {"engine": "dummystt"},
        "library": {"path": str(tmp_path / "lib")},
    }
    engines = {
        "dummy": DummyEngine("dummy", "tts"),
        "sound": DummyEngine("sound", "sfx", fail=True),
        "dummystt": DummyStt(),
    }
    registry = TestRegistry(config, engines)
    story, _ = load_story(folder)
    plan = plan_story(story, tmp_path, registry)
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    assert _generate(plan, registry, lock, tmp_path).ok
    door = plan.asset("rich", "intro:cue:2")
    auto = dict(lock.entry(door.key))
    picked = pick_take(lock, AssetCache(tmp_path), door.key, 1)
    assert picked["chosen_by"] == "owner"
    assert (picked["engine"], picked["license"], picked["source"]) == (
        "library",
        "CC-BY-4.0",
        "library:door.wav (Jane Doe (freesound.org/s/2/))",
    )
    assert picked["source"] == auto["source"]
