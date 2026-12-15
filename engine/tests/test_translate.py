"""Cue translation: the `ollama` engine (HTTP mocked, no network) and English prompts at plan time (PRD 13.4)."""

from __future__ import annotations

import urllib.error

import pytest

import immerscore.engines.translate_ollama as ollama
import immerscore.plan as plan_module
from immerscore.engines.base import EngineError, EngineRegistry, UnavailableEngine
from immerscore.engines.translate_ollama import OllamaTranslateEngine, clean_translation
from immerscore.generate import generate_assets
from immerscore.lock import Lock, lock_path
from immerscore.plan import PlanError, plan_story
from immerscore.score.parser import load_story

from .generation_helpers import MINI_SCORE, DummyEngine, DummyStt, TestRegistry, write_story

# The door has no en=: its sound engine needs English, so the plan translates it. The rain keeps its en=.
SCORE = MINI_SCORE.replace(' | en="door slam"', "")


class FakeOllama:
    """Answers Ollama's API like a local server with the models given; records every request."""

    def __init__(self, models=("qwen2.5:7b",), answers=None, down=False):
        self.models = list(models)
        self.answers = dict(answers or {})
        self.down = down
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method, url, payload, timeout):
        self.calls.append((method, url, payload))
        if self.down:
            raise urllib.error.URLError(ConnectionRefusedError(61, "Connection refused"))
        if url.endswith("/api/tags"):
            return {"models": [{"name": name, "model": name} for name in self.models]}
        if payload and "prompt" not in payload:
            return {"done": True}  # keep_alive: 0 unloads the model
        text = payload["prompt"].split("French: ", 1)[1].split("\nEnglish:")[0]
        return {"response": self.answers.get(text, f'English: "{text} (en)"\n')}

    def translations(self):
        return [payload for method, url, payload in self.calls if payload and "prompt" in payload]

    def unloads(self):
        return [payload for method, url, payload in self.calls if payload and payload.get("keep_alive") == 0]


@pytest.fixture
def server(monkeypatch):
    fake = FakeOllama()
    monkeypatch.setattr(ollama, "request_json", fake)
    monkeypatch.setattr(plan_module, "free_ram_share", lambda: 0.9)
    plan_module.clear_translations()
    yield fake
    plan_module.clear_translations()


def test_unavailable_with_a_clear_reason(monkeypatch):
    assert "translate.model is TODO" in OllamaTranslateEngine("translate", {"model": "TODO"}).available()[1]
    assert "TODO" in OllamaTranslateEngine("translate", {}).available()[1]
    monkeypatch.setattr(ollama, "request_json", FakeOllama(down=True))
    ok, reason = OllamaTranslateEngine("translate", {"model": "qwen2.5:7b"}).available()
    assert not ok and "Ollama does not answer at http://localhost:11434" in reason and "ollama serve" in reason
    monkeypatch.setattr(ollama, "request_json", FakeOllama(models=["mistral:7b"]))
    ok, reason = OllamaTranslateEngine("translate", {"model": "qwen2.5:7b"}).available()
    assert not ok and "ollama pull qwen2.5:7b" in reason
    monkeypatch.setattr(ollama, "request_json", FakeOllama(models=["llama3:latest"]))
    assert OllamaTranslateEngine("translate", {"model": "llama3", "url": "http://mac.local:11434/"}).available()[0]
    with pytest.raises(EngineError):
        OllamaTranslateEngine("sfx", {})


def test_registry_gives_the_translate_settings():
    registry = EngineRegistry({"translate": {"engine": "ollama", "model": "qwen2.5:7b", "url": "http://h:1"}})
    engine = registry.create("ollama", "translate")
    assert (engine.model, engine.url) == ("qwen2.5:7b", "http://h:1")
    assert isinstance(registry.create("ollama", "sfx"), UnavailableEngine)


def test_translate_request_and_answer(server):
    engine = OllamaTranslateEngine("translate", {"model": "qwen2.5:7b"})
    assert engine.translate("Une porte  qui claque", "fr") == "Une porte qui claque (en)"
    method, url, payload = server.calls[-1]
    assert (method, url) == ("POST", "http://localhost:11434/api/generate")
    assert payload["model"] == "qwen2.5:7b" and payload["stream"] is False
    assert payload["options"]["temperature"] == 0
    assert "French description of a sound" in payload["prompt"] and "French: Une porte qui claque" in payload["prompt"]
    engine.unload()
    assert server.unloads() == [{"model": "qwen2.5:7b", "keep_alive": 0}]


def test_clean_translation():
    assert clean_translation('\n  English: "heavy rain on slate roofs"\nThis is a translation.') == (
        "heavy rain on slate roofs"
    )
    assert clean_translation("«  a   door slams »") == "a door slams"
    assert clean_translation("   ") == ""


def test_translation_errors(monkeypatch):
    engine = OllamaTranslateEngine("translate", {"model": "m"})
    monkeypatch.setattr(ollama, "request_json", lambda *args: {"response": "  "})
    with pytest.raises(EngineError, match="empty translation"):
        engine.translate("pluie")
    monkeypatch.setattr(ollama, "request_json", lambda *args: {"error": "model 'm' not found"})
    with pytest.raises(EngineError, match="not found"):
        engine.translate("pluie")
    monkeypatch.setattr(ollama, "request_json", FakeOllama(down=True))
    with pytest.raises(EngineError, match="failed"):
        engine.translate("pluie")
    engine.unload()  # never raises


def setup(tmp_path, model="qwen2.5:7b", sound=None, score=SCORE):
    """The mini story with a sound engine that needs English prompts and Ollama as the translate engine."""
    folder = (
        write_story(tmp_path, score) if not (tmp_path / "stories" / "mini").exists() else tmp_path / "stories" / "mini"
    )
    config = {
        "tts": ["dummy"],
        "sfx": ["sound", "fake"],
        "stt_eval": {"engine": "dummystt"},
        "translate": {"engine": "ollama", "model": model},
    }
    engines = {
        "dummy": DummyEngine("dummy", "tts"),
        "sound": sound or DummyEngine("sound", "sfx"),
        "dummystt": DummyStt(),
    }
    registry = TestRegistry(config, engines)
    registry.root = tmp_path
    story, _ = load_story(folder)
    return folder, story, registry


def test_plan_translates_cues_whose_engine_needs_english(tmp_path, server):
    folder, story, registry = setup(tmp_path)
    plan = plan_story(story, tmp_path, registry)
    door, rain = plan.asset("rich", "intro:cue:2"), plan.asset("rich", "intro:cue:1")
    assert door.request.prompt_en == "porte qui claque (en)" and door.key_fields["prompt_en"] == "porte qui claque (en)"
    assert door.translation == {"from": "porte qui claque", "by": "ollama:qwen2.5:7b"}
    assert rain.request.prompt_en == "light rain" and rain.translation is None  # en= wins
    assert len(server.translations()) == 1 and len(server.unloads()) == 1  # unloaded at the end of the plan
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, ram_probe=lambda: (100, 90))
    assert report.ok and report.fallbacks == []
    entry = lock.entry(door.key)
    assert entry["prompt_en"] == "porte qui claque (en)"
    assert (entry["translated_from"], entry["translated_by"]) == ("porte qui claque", "ollama:qwen2.5:7b")
    assert "translated_from" not in lock.entry(rain.key)
    lock.save()

    # A new process: the lock gives the same English prompt, so the key is the same and nothing is asked,
    # even when Ollama is stopped.
    plan_module.clear_translations()
    server.answers["porte qui claque"] = "a different answer"
    server.down = True
    before = len(server.calls)
    again = plan_story(story, tmp_path, setup(tmp_path)[2])
    assert again.asset("rich", "intro:cue:2").key == door.key and len(server.calls) == before
    assert not [item for item in again.warnings if "English prompt" in item]
    server.down = False

    # Another translation model translates again.
    server.models.append("mistral:7b")
    other = plan_story(story, tmp_path, setup(tmp_path, model="mistral:7b")[2])
    assert other.asset("rich", "intro:cue:2").request.prompt_en == "a different answer"
    assert len(server.translations()) == 2


def test_a_render_plans_twice_but_translates_once(tmp_path, server):
    _, story, registry = setup(tmp_path)
    first = plan_story(story, tmp_path, registry)
    second = plan_story(story, tmp_path, registry, nodes=["intro"])
    assert first.asset("rich", "intro:cue:2").key == second.asset("rich", "intro:cue:2").key
    assert len(server.translations()) == 1


def test_no_translation_for_fake_library_or_forced_engines(tmp_path, server):
    folder, story, _ = setup(tmp_path)
    forced = EngineRegistry.from_root(tmp_path, "fake")
    assert plan_story(story, tmp_path, forced).asset("rich", "intro:cue:2").request.prompt_en is None
    quiet = DummyEngine("sound", "sfx", needs_prompt_en=False)
    _, _, registry = setup(tmp_path, sound=quiet)
    assert plan_story(story, tmp_path, registry).asset("rich", "intro:cue:2").request.prompt_en is None
    offline = DummyEngine("sound", "sfx", available=(False, "not installed"))
    _, _, registry = setup(tmp_path, sound=offline)
    plan_story(story, tmp_path, registry)
    assert server.calls == []


def test_without_translation_the_plan_warns_and_generation_falls_back(tmp_path, server):
    folder, story, registry = setup(tmp_path, model="TODO")
    plan = plan_story(story, tmp_path, registry)
    door = plan.asset("rich", "intro:cue:2")
    assert door.request.prompt_en is None and door.translation is None
    warning = [item for item in plan.warnings if "no English prompt" in item]
    assert warning and "intro:cue:2" in warning[0] and "translate.model is TODO" in warning[0]
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, ram_probe=lambda: (100, 90))
    fallback = [item for item in report.fallbacks if item["ref"] == "intro:cue:2"]
    assert fallback and fallback[0]["to"] == "fake" and "set translate.model in engines.yaml" in fallback[0]["reason"]
    assert server.calls == []


def test_ollama_down_or_failing(tmp_path, server):
    server.down = True
    _, story, registry = setup(tmp_path)
    plan = plan_story(story, tmp_path, registry)
    assert plan.asset("rich", "intro:cue:2").request.prompt_en is None
    assert any("Ollama does not answer" in item for item in plan.warnings)
    server.down = False
    server.answers["porte qui claque"] = ""
    plan = plan_story(story, tmp_path, setup(tmp_path)[2])
    assert any("intro:cue:2: translation failed" in item for item in plan.warnings)


def test_ram_guard_around_the_translation_model(tmp_path, server, monkeypatch):
    _, story, registry = setup(tmp_path)
    monkeypatch.setattr(plan_module, "free_ram_share", lambda: 0.1)
    with pytest.raises(PlanError, match=r"RAM guard: only 10% of RAM is free before using the translation model"):
        plan_story(story, tmp_path, registry)
    assert server.translations() == []
    shares = iter([0.5, 0.1])
    monkeypatch.setattr(plan_module, "free_ram_share", lambda: next(shares))
    with pytest.raises(PlanError, match="after loading the translation model .ollama:qwen2.5:7b."):
        plan_story(story, tmp_path, setup(tmp_path)[2])
    assert len(server.unloads()) == 1  # unloaded before stopping


def test_an_owner_pick_keeps_the_translation_so_the_key_does_not_change(tmp_path, server):
    """`immerscore pick` rewrites the lock entry: it must keep where its English prompt came from, or the next
    plan translates again, gets another key, and the owner's pick is lost."""
    from immerscore.cache import AssetCache
    from immerscore.lock import pick_take

    folder, story, registry = setup(tmp_path)
    door = plan_story(story, tmp_path, registry).asset("rich", "intro:cue:2")
    lock = Lock.load(lock_path(tmp_path, folder, "mini"))
    plan = plan_story(story, tmp_path, registry)
    assert generate_assets(plan, root=tmp_path, registry=registry, lock=lock, ram_probe=lambda: (100, 90)).ok
    lock.save()
    lock = Lock.load(lock.path)
    entry = pick_take(lock, AssetCache(tmp_path), door.key, 1)
    lock.save()
    assert entry["chosen_by"] == "owner" and entry["prompt_en"] == "porte qui claque (en)"
    assert (entry.get("translated_from"), entry.get("translated_by")) == ("porte qui claque", "ollama:qwen2.5:7b")

    plan_module.clear_translations()
    server.answers["porte qui claque"] = "a different answer"
    again = plan_story(story, tmp_path, setup(tmp_path)[2])
    assert again.asset("rich", "intro:cue:2").key == door.key
    assert Lock.load(lock.path).owner_take(door.key) == 1


def test_a_failed_translation_still_unloads_the_model(tmp_path, server):
    """Ollama may have loaded the model before the request failed (a timeout): it must not stay in memory while
    the sound model loads (one model at a time, PRD 13.4.3)."""
    server.answers["porte qui claque"] = ""
    _, story, registry = setup(tmp_path)
    plan = plan_story(story, tmp_path, registry)
    assert any("intro:cue:2: translation failed" in item for item in plan.warnings)
    assert len(server.unloads()) == 1
