"""Helpers for the generation tests (plan, cache, lock, generate, pick, cast).

Every test works in a copy under pytest's tmp_path: a repository root with engines.yaml and a story
folder, so the cache (`.cache/immerscore/`) never lands in the real repository.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import numpy as np

from immerscore.audio.io import SR
from immerscore.engines.base import EngineError, EngineRegistry, Request
from immerscore.engines.fake import FakeEngine
from immerscore.lock import Lock, lock_path
from immerscore.plan import Plan, plan_story
from immerscore.score.parser import load_story

from .conftest import REFERENCE_STORY, REPO

MINI_SCORE = """---
id: mini
title: "Mini"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: []
proper_nouns: [Vaulx]
---

## scene intro

[AMBIENCE pluie fine | en="light rain"]
[SFX porte qui claque | en="door slam"]

Il pleut sur Vaulx.

BASTIEN (dur): Rentre chez toi.

-> END
"""

MINI_CAST = """NARRATOR:
  display: "Narrateur"
  engine: dummy
  voice: v1
  spatial: head
BASTIEN:
  display: "Bastien"
  engine: dummy
  voice: v2
  style: "voix grave"
"""


def copy_reference(tmp_path: Path) -> Path:
    """A repository root with engines.yaml and a copy of the reference story. Returns the story folder."""
    shutil.copy(REPO / "engines.yaml", tmp_path / "engines.yaml")
    folder = tmp_path / "stories" / "ep00-la-crue"
    shutil.copytree(REFERENCE_STORY, folder)
    return folder


def write_story(tmp_path: Path, score: str = MINI_SCORE, cast: str = MINI_CAST, name: str = "mini") -> Path:
    """A repository root with engines.yaml and a small story. Returns the story folder."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    if not (tmp_path / "engines.yaml").exists():
        shutil.copy(REPO / "engines.yaml", tmp_path / "engines.yaml")
    folder = tmp_path / "stories" / name
    (folder / "assets").mkdir(parents=True, exist_ok=True)
    (folder / "story.score.md").write_text(score, encoding="utf-8")
    (folder / "cast.yaml").write_text(cast, encoding="utf-8")
    return folder


def fake_plan(folder: Path, **options: Any) -> tuple[Plan, EngineRegistry, Lock]:
    """Plan a story with the forced fake engine. Returns the plan, the registry and the cache lock."""
    story, _ = load_story(folder)
    root = folder.parents[1]
    registry = EngineRegistry.from_root(root, "fake")
    plan = plan_story(story, root, registry, **options)
    return plan, registry, Lock.load(lock_path(root, folder, story.front.id, "fake"))


class DummyEngine:
    """A configurable engine for tests: counts calls, can fail, can need a loaded model."""

    version = "1"
    license = "test-license"

    def __init__(self, engine_id: str, kind: str, **behaviour: Any):
        self.id = engine_id
        self.kind = kind
        self.model = f"{engine_id}-model"
        self.loads_model = behaviour.pop("loads_model", True)
        self.behaviour = behaviour
        self.calls: list[tuple[Request, int]] = []
        self.loaded = 0
        self.unloaded = 0
        if "needs_prompt_en" in behaviour:
            self.needs_prompt_en = behaviour.pop("needs_prompt_en")

    def available(self) -> tuple[bool, str]:
        return self.behaviour.get("available", (True, "test engine"))

    def load(self) -> None:
        self.loaded += 1
        if self.behaviour.get("fail_load"):
            raise RuntimeError("cannot load the test model")

    def unload(self) -> None:
        self.unloaded += 1

    def voices(self, lang: str) -> list[str]:
        return ["v1", "v2"]

    def generate(self, request: Request, seed: int) -> np.ndarray:
        self.calls.append((request, seed))
        interrupt_at = self.behaviour.get("interrupt_at")
        if interrupt_at and len(self.calls) == interrupt_at:
            raise KeyboardInterrupt
        if self.behaviour.get("fail"):
            raise RuntimeError("model crashed")
        durations = self.behaviour.get("durations")
        seconds = durations.pop(0) if durations else self.behaviour.get("seconds")
        if seconds is None:
            seconds = request.duration or max(0.3, len((request.text or "").strip()) / 14.0)
        rng = np.random.default_rng(seed)
        return (0.1 * rng.standard_normal(int(seconds * SR))).astype(np.float32)[:, None]


class DummyStt:
    """Transcribes takes from a list of answers (one per call; None or no answer left: the script)."""

    version = "1"
    license = "test-license"
    loads_model = False

    def __init__(self, answers: list[str] | None = None):
        self.id = "dummystt"
        self.kind = "stt"
        self.model = "dummystt-model"
        self.answers = list(answers or [])
        self.calls = 0

    def available(self) -> tuple[bool, str]:
        return True, "test"

    def load(self) -> None:
        return None

    def unload(self) -> None:
        return None

    def transcribe(self, audio: Any, lang: str, reference: str | None = None) -> str:
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else None
        return reference or "" if answer is None else answer


class TestRegistry(EngineRegistry):
    """A registry that serves test engines by id, and real ones otherwise."""

    __test__ = False  # not a pytest test class

    def __init__(self, config: dict[str, Any], engines: dict[str, Any], forced: str | None = None):
        super().__init__(config, forced)
        self.engines = engines

    def create(self, engine_id: str, kind: str):
        if engine_id in self.engines:
            return self.engines[engine_id]
        if engine_id == "fake":
            try:
                return FakeEngine(kind)
            except EngineError:
                pass
        return super().create(engine_id, kind)
