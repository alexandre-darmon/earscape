"""Generation: takes, cache, RAM guard, fallbacks, scoring, automatic pick and lock (PRD 13.1, 13.3, 13.4.3)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from immerscore.audio.io import SR
from immerscore.cache import AssetCache
from immerscore.generate import (
    GenerationError,
    MissingAssetsError,
    RamGuardError,
    chosen_take,
    chosen_take_path,
    derive_seed,
    generate_assets,
)
from immerscore.lock import Lock, lock_path
from immerscore.plan import plan_story
from immerscore.score.parser import load_story

from .generation_helpers import (
    MINI_SCORE,
    DummyEngine,
    DummyStt,
    TestRegistry,
    fake_plan,
    write_story,
)

CONFIG = {
    "tts": ["dummy", "fake"],
    "sfx": ["fake"],
    "music": ["fake"],
    "sing": ["fake"],
    "stt_eval": {"engine": "dummystt"},
}


def dummy_setup(tmp_path, score=MINI_SCORE, config=None, **behaviour):
    """The mini story planned with a test TTS engine `dummy` and a test transcriber."""
    folder = write_story(tmp_path, score)
    engines = {"dummy": DummyEngine("dummy", "tts", **behaviour), "dummystt": DummyStt()}
    registry = TestRegistry(config or CONFIG, engines)
    story, _ = load_story(folder)
    plan = plan_story(story, tmp_path, registry)
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    return plan, registry, lock, engines


def run(plan, registry, lock, root, **options):
    options.setdefault("ram_probe", lambda: (100, 90))
    return generate_assets(plan, root=root, registry=registry, lock=lock, **options)


def test_fake_render_of_the_reference_story(reference_render, reference_copy):
    """The generate stage of the shared reference render (conftest.py), then a second generation on a copy."""
    folder, root = reference_render.folder, reference_render.root
    plan, registry, lock = fake_plan(folder)
    report = reference_render.result.report  # render-report.json; a render stops when an asset has no take
    assert report["lock_written"]
    lines = plan.lines()
    cues = [asset for asset in plan.assets.values() if asset.kind != "line"]
    assert report["takes_generated"] == 2 * len(lines) + len(cues)
    assert report["engines"]["fake"]["generated"] == len(plan.assets)
    assert report["stt"] == {
        "engine": "fake",
        "model": "fake",
        "transcribed": 2 * len(lines),
        "cached": 0,
        "compute_seconds": report["stt"]["compute_seconds"],
    }
    assert report["flagged"] == [] and [item for item in report["fallbacks"] if item["stage"] == "generate"] == []
    elapsed = report["stages"]["generate"]
    assert elapsed < 30, f"fake generation of the reference story took {elapsed:.1f} s"
    # The fake lock goes to the cache, never to the committed story lock.
    assert lock.path == root / ".cache" / "immerscore" / "locks" / "ep00-la-crue.lock.json"
    assert not (folder / "score.lock.json").exists()
    data = json.loads(lock.path.read_text(encoding="utf-8"))
    assert set(data["assets"]) == plan.keys()
    narration = data["assets"][plan.asset("plain", "intro:1").key]
    assert narration["ref"] == "intro:1" and narration["chosen_by"] == "auto" and narration["engine"] == "fake"
    assert narration["scores"]["cer"] == 0.0 and 0.9 < narration["scores"]["duration_ratio"] < 1.1
    rain = data["assets"][plan.asset("rich", "intro:cue:1").key]
    assert (rain["kind"], rain["scores"], rain["prompt_en"], rain["license"], rain["source"]) == (
        "ambience",
        None,
        "heavy rain on slate roofs, wind in the trees, night",
        "CC0-1.0",
        "generated",
    )
    # A second run generates nothing, transcribes nothing and leaves the lock as it is.
    plan, registry, lock = fake_plan(reference_copy / "stories" / "ep00-la-crue")
    again = generate_assets(plan, root=reference_copy, registry=registry, lock=lock)
    assert again.ok and again.takes_generated == 0 and again.engines["fake"].cached == len(plan.assets)
    assert again.stt["transcribed"] == 0 and again.stt["cached"] == 2 * len(lines)
    assert again.lock_written is False


def test_meta_json_holds_request_takes_and_scores(tmp_path):
    plan, registry, lock = fake_plan(write_story(tmp_path))
    generate_assets(plan, root=tmp_path, registry=registry, lock=lock)
    asset = plan.asset("rich", "intro:2")
    cache = AssetCache(tmp_path)
    assert cache.takes("line", asset.key) == [1, 2]
    meta = cache.read_meta("line", asset.key)
    assert meta["request"]["text"] == "Rentre chez toi." and meta["request"]["style"] == "voix grave; dur"
    assert (meta["engine"], meta["model"], meta["auto_take"], meta["flagged"]) == ("fake", "fake", 1, False)
    take = meta["takes"]["2"]
    assert take["seed"] == derive_seed(asset.key, 2) and take["engine"] == "fake"
    assert take["transcript"] == "Rentre chez toi." and take["stt"] == "fake:fake"
    assert take["scores"]["cer"] == 0.0 and take["rejected"] == []
    assert take["seconds"] == pytest.approx(len("Rentre chez toi.") / 14, abs=1e-3)
    assert meta["compute_seconds"] >= 0
    cue = plan.asset("rich", "intro:cue:1")
    assert cache.takes("ambience", cue.key) == [1]
    assert cache.read_take("ambience", cue.key, 1).shape == (30 * SR, 2)


def test_seeds_and_cue_takes(tmp_path):
    assert derive_seed("a3f9c2d17b0e4c55", 1) == derive_seed("a3f9c2d17b0e4c55", 1)
    assert derive_seed("a3f9c2d17b0e4c55", 1) != derive_seed("a3f9c2d17b0e4c55", 2)
    assert 0 <= derive_seed("ffffffffffffffff", 9) < 2**31
    score = MINI_SCORE.replace('en="door slam"]', 'en="door slam", seed=42]')
    plan, registry, lock = fake_plan(write_story(tmp_path, score))
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, cue_takes=2, takes=1)
    door = plan.asset("rich", "intro:cue:2")
    meta = AssetCache(tmp_path).read_meta("sfx", door.key)
    assert [meta["takes"][take]["seed"] for take in ("1", "2")] == [42, 43]
    assert report.takes_generated == len(plan.lines()) + 2 * 2
    with pytest.raises(GenerationError, match="at least 1"):
        generate_assets(plan, root=tmp_path, registry=registry, lock=lock, takes=0)


def test_no_generate_fails_when_takes_are_missing(tmp_path):
    plan, registry, lock = fake_plan(write_story(tmp_path))
    with pytest.raises(MissingAssetsError, match="--no-generate: 5 assets are missing takes: intro:cue:1"):
        generate_assets(plan, root=tmp_path, registry=registry, lock=lock, no_generate=True)
    generate_assets(plan, root=tmp_path, registry=registry, lock=lock)
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, no_generate=True)
    assert report.takes_generated == 0


def test_owner_pick_is_kept_and_its_take_generated(tmp_path):
    plan, registry, lock = fake_plan(write_story(tmp_path))
    key = plan.asset("rich", "intro:2").key
    lock.set_owner(key, {"kind": "line", "ref": "intro:2", "engine": "fake", "take": 3, "seed": 1})
    generate_assets(plan, root=tmp_path, registry=registry, lock=lock, takes=2)
    cache = AssetCache(tmp_path)
    assert cache.takes("line", key) == [1, 2, 3]
    entry = Lock.load(lock.path).entry(key)
    assert (entry["chosen_by"], entry["take"], entry["seed"]) == ("owner", 3, 1)
    assert chosen_take(plan.assets[key], lock, cache) == 3
    assert chosen_take_path(plan.assets[key], lock, cache) == cache.take_path("line", key, 3)


def test_ram_guard_before_loading(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path)
    with pytest.raises(RamGuardError, match="only 10% of RAM is free before loading engine 'dummy'"):
        run(plan, registry, lock, tmp_path, ram_probe=lambda: (100, 10))
    assert engines["dummy"].loaded == 0


def test_ram_guard_after_loading_unloads(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path)
    dummy = engines["dummy"]

    def probe():
        return (100, 15) if dummy.loaded else (100, 60)

    with pytest.raises(RamGuardError, match="after loading engine 'dummy'"):
        run(plan, registry, lock, tmp_path, ram_probe=probe)
    assert dummy.loaded == 1 and dummy.unloaded == 1 and dummy.calls == []


def test_engines_without_a_model_skip_the_ram_guard(tmp_path):
    plan, registry, lock = fake_plan(write_story(tmp_path))
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, ram_probe=lambda: (100, 5))
    assert report.ok and report.min_free_ram == pytest.approx(0.05)


def test_failed_generation_falls_back_to_the_next_engine(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path, fail=True)
    report = run(plan, registry, lock, tmp_path)
    assert report.ok
    assert {(item["ref"], item["from"], item["to"]) for item in report.fallbacks} == {
        ("intro:1", "dummy", "fake"),
        ("intro:2", "dummy", "fake"),
    }
    assert all(item["reason"] == "model crashed" for item in report.fallbacks)
    assert report.engines["dummy"].failed == 3
    asset = plan.asset("rich", "intro:2")
    meta = AssetCache(tmp_path).read_meta("line", asset.key)
    assert meta["engine"] == "dummy" and meta["takes"]["1"]["engine"] == "fake"
    assert meta["takes"]["1"]["fallback_from"] == "dummy" and meta["takes"]["1"]["license"] == "CC0-1.0"
    entry = lock.entry(asset.key)
    assert (entry["engine"], entry["model"], entry["license"]) == ("fake", "fake", "CC0-1.0")
    assert engines["dummy"].unloaded == 1


def test_failure_without_fallback_is_reported(tmp_path):
    config = {**CONFIG, "tts": ["dummy"]}
    plan, registry, lock, _ = dummy_setup(tmp_path, config=config, fail=True)
    report = run(plan, registry, lock, tmp_path)
    assert not report.ok
    assert {item["ref"] for item in report.failed} == {"intro:1", "intro:2"}
    assert plan.asset("rich", "intro:2").key not in lock.assets
    assert plan.asset("rich", "intro:cue:1").key in lock.assets


def test_load_failure_falls_back(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path, fail_load=True)
    report = run(plan, registry, lock, tmp_path)
    assert report.ok and report.fallbacks[0]["reason"] == "load failed: cannot load the test model"
    assert engines["dummy"].unloaded == 1


def test_unavailable_planned_engine_stops_before_any_work(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path, available=(False, "not installed here"))
    with pytest.raises(GenerationError, match="engine 'dummy' is unavailable: not installed here.*--engine fake"):
        run(plan, registry, lock, tmp_path)
    assert engines["dummy"].loaded == 0 and AssetCache(tmp_path).find(plan.asset("rich", "intro:cue:1").key) is None


def test_sound_engines_need_an_english_prompt(tmp_path):
    score = MINI_SCORE.replace('[SFX porte qui claque | en="door slam"]', "[SFX porte qui claque]")
    folder = write_story(tmp_path, score)
    sound = DummyEngine("sound", "sfx")
    registry = TestRegistry(
        {**CONFIG, "sfx": ["sound", "fake"]},
        {"dummy": DummyEngine("dummy", "tts"), "sound": sound, "dummystt": DummyStt()},
    )
    plan = plan_story(load_story(folder)[0], tmp_path, registry)
    report = run(plan, registry, Lock.load(lock_path(tmp_path, folder, "mini")), tmp_path)
    door = [item for item in report.fallbacks if item["ref"] == "intro:cue:2"]
    assert door and door[0]["to"] == "fake"
    assert 'needs an English prompt: add en="..." to the cue on line 15 of story.score.md' in door[0]["reason"]
    assert len(sound.calls) == 1  # the rain has en=, so the sound engine made it


def test_one_shot_sfx_is_cut_at_10_seconds(tmp_path):
    score = MINI_SCORE.replace('[AMBIENCE pluie fine | en="light rain"]\n', "")
    folder = write_story(tmp_path, score)
    long = DummyEngine("long", "sfx", seconds=12.0, needs_prompt_en=False, loads_model=False)
    registry = TestRegistry(
        {**CONFIG, "sfx": ["long"]}, {"dummy": DummyEngine("dummy", "tts"), "long": long, "dummystt": DummyStt()}
    )
    plan = plan_story(load_story(folder)[0], tmp_path, registry)
    run(plan, registry, Lock.load(lock_path(tmp_path, folder, "mini")), tmp_path)
    audio = AssetCache(tmp_path).read_take("sfx", plan.asset("rich", "intro:cue:1").key, 1)
    assert audio.shape[0] == 10 * SR and abs(float(audio[-1, 0])) < 1e-6


def test_interrupted_run_resumes_where_it_stopped(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path, interrupt_at=3)
    with pytest.raises(KeyboardInterrupt):
        run(plan, registry, lock, tmp_path)
    assert engines["dummy"].unloaded == 1
    plan, registry, lock, engines = dummy_setup(tmp_path)
    report = run(plan, registry, lock, tmp_path)
    assert len(engines["dummy"].calls) == 4  # 3 line assets x 2 takes, 2 were done before the interruption
    assert report.engines["dummy"].generated == 2 and report.engines["fake"].cached == 2


def test_automatic_pick_prefers_the_lowest_cer(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path)
    engines["dummystt"].answers = ["Il neige sur Paris.", None]  # narration: take 1 is wrong, take 2 is right
    report = run(plan, registry, lock, tmp_path)
    narration = plan.asset("plain", "intro:1")
    entry = lock.entry(narration.key)
    assert entry["take"] == 2 and entry["scores"]["cer"] == 0.0
    meta = AssetCache(tmp_path).read_meta("line", narration.key)
    assert meta["takes"]["1"]["rejected"] and meta["takes"]["1"]["scores"]["cer"] > 0.08
    assert report.flagged == [] and report.stt["transcribed"] == 6
    # Transcripts are cached: a second run transcribes nothing.
    plan, registry, lock, engines = dummy_setup(tmp_path)
    again = run(plan, registry, lock, tmp_path)
    assert engines["dummystt"].calls == 0 and again.stt["cached"] == 6


def test_every_take_failing_flags_the_asset(tmp_path):
    plan, registry, lock, engines = dummy_setup(tmp_path)
    engines["dummystt"].answers = ["Il neige sur Paris.", "Il pleut fort."]
    report = run(plan, registry, lock, tmp_path)
    narration = plan.asset("plain", "intro:1")
    assert [item["ref"] for item in report.flagged] == ["intro:1"]
    assert report.flagged[0]["reasons"][0].startswith("take 1: CER")
    assert lock.entry(narration.key)["take"] == 2  # "il pleut fort" is closer to "il pleut sur"
    assert AssetCache(tmp_path).read_meta("line", narration.key)["flagged"] is True


def test_duration_ratio_rejects_a_take(tmp_path):
    # Narration "Il pleut sur Vaulx." lasts 19 / 14 s; take 1 lasts 4 s (ratio 2.9), take 2 is natural.
    plan, registry, lock, engines = dummy_setup(tmp_path, durations=[4.0, None])
    run(plan, registry, lock, tmp_path)
    narration = plan.asset("plain", "intro:1")
    assert lock.entry(narration.key)["take"] == 2
    meta = AssetCache(tmp_path).read_meta("line", narration.key)
    assert meta["takes"]["1"]["rejected"] == ["duration ratio 2.95 outside 0.6..1.7"]


def test_without_a_transcriber_cer_is_not_measured(tmp_path):
    config = {**CONFIG, "stt_eval": {"engine": "mlx-whisper", "model": "TODO"}}
    plan, registry, lock, _ = dummy_setup(tmp_path, config=config)
    report = run(plan, registry, lock, tmp_path)
    assert any(warning.startswith("CER not measured") for warning in report.warnings)
    entry = lock.entry(plan.asset("plain", "intro:1").key)
    assert entry["scores"]["cer"] is None and entry["scores"]["duration_ratio"] == pytest.approx(1.0, abs=0.01)


def test_report_shape_and_progress(tmp_path):
    messages: list[str] = []
    plan, registry, lock = fake_plan(write_story(tmp_path))
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, progress=messages.append)
    data = report.to_dict()
    assert set(data) == {
        "engines", "takes_generated", "fallbacks", "failed", "flagged", "warnings", "stt", "peak_ram_mb",
        "min_free_ram", "seconds", "lock_written",
    }  # fmt: skip
    fake = data["engines"]["fake"]
    assert fake["generated"] == 5 and fake["takes"] == 8 and fake["audio_per_compute"] > 1
    assert data["peak_ram_mb"] > 0
    assert any(message.startswith("fake: intro:2 take 1") for message in messages)
    assert report.summary_lines()[0].startswith("generate: fake: 5 generated, 0 cached, 0 failed, 8 takes")
    assert np.isfinite(report.seconds)


def test_a_cast_member_on_the_file_engine_falls_back_to_the_next_tts_engine(tmp_path):
    """PRD 21 Q13: the file engine refuses spoken lines; generation falls back and reports it."""
    cast = MINI_CAST_FILE
    folder = write_story(tmp_path, MINI_SCORE, cast)
    engines = {"dummy": DummyEngine("dummy", "tts"), "dummystt": DummyStt()}
    registry = TestRegistry(CONFIG, engines)
    plan = plan_story(load_story(folder)[0], tmp_path, registry)
    line = plan.asset("rich", "intro:2")
    assert (line.engine, line.fallbacks) == ("file", ["dummy", "fake"])
    report = run(plan, registry, Lock.load(lock_path(tmp_path, folder, "mini")), tmp_path)
    assert report.ok, report.failed
    moved = [item for item in report.fallbacks if item["ref"] == "intro:2"]
    assert [(item["from"], item["to"]) for item in moved] == [("file", "dummy")]
    assert "the file engine needs a cue with file=" in moved[0]["reason"]


def test_a_file_cue_that_cannot_be_read_does_not_fall_back(tmp_path):
    """The owner chose that file: a placeholder or a generated sound in its place would hide the problem."""
    score = MINI_SCORE.replace('[SFX porte qui claque | en="door slam"]', "[SFX porte | file=door.wav]")
    folder = write_story(tmp_path, score)
    (folder / "assets" / "door.wav").write_bytes(b"not audio")
    plan, registry, lock, _ = dummy_setup(tmp_path, score=score)
    door = plan.asset("rich", "intro:cue:2")
    assert (door.engine, door.fallbacks) == ("file", [])
    report = run(plan, registry, lock, tmp_path)
    assert [item["ref"] for item in report.failed] == ["intro:cue:2"]


MINI_CAST_FILE = """NARRATOR:
  display: "Narrateur"
  engine: dummy
  voice: v1
  spatial: head
BASTIEN:
  display: "Bastien"
  engine: file
  voice: v2
"""
