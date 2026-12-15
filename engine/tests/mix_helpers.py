"""Helpers for the timeline and mix tests: small partitions rendered with the fake engine.

Every story lives under pytest's tmp_path (a repository root with engines.yaml), so the cache never
lands in the real repository.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from immerscore.audio.io import SR
from immerscore.cache import AssetCache
from immerscore.generate import generate_assets
from immerscore.lock import Lock
from immerscore.mix import Mixer
from immerscore.plan import Plan
from immerscore.score.model import Story
from immerscore.score.parser import load_story

from .generation_helpers import fake_plan, write_story

CAST = """NARRATOR:
  display: "Narrateur"
  engine: fake
  voice: fake-1
  spatial: head
BASTIEN:
  display: "Bastien"
  engine: fake
  voice: fake-2
  pos: front-mid
  room: outdoor
JOUBERT:
  display: "La mère Joubert"
  engine: fake
  voice: fake-3
  pos: right-near
  room: room
  occluded: true
  vol: -3dB
"""

FRONT = """---
id: mini
title: "Mini"
lang: fr
version: 0.1.0
status: draft
start: s
flags: []
defaults:
  line_gap: 0.5s
  room: outdoor-rain
---
"""

CHOICE = """
## choice c

```yaml
prompt: "Où vas-tu ?"
reprompt: { text: "Alors, à gauche ou à droite ?" }
reprompt_after: 20s
options:
  - { label: "À gauche", to: left }
  - { label: "À droite", to: right }
```

## scene left

À gauche.

-> END

## scene right

À droite.

-> END
"""

TALK = """
## talk t

```yaml
character: BASTIEN
goal: "Convaincre Bastien."
hidden_need: "Il attend sa fille."
max_turns: 2
thinking: { text: "Hmm…" }
not_understood: { text: "Quoi ? Parle plus fort." }
intents:
  - id: ask
    description: "Le joueur pose une question."
    examples: ["Pourquoi ?", "Qu'est-ce qui se passe ?"]
    reply: r_ask
  - id: order
    description: "Le joueur donne un ordre."
    examples: ["Ouvre !", "Fais-le."]
    reply: r_order
  - id: help
    description: "Le joueur propose son aide."
    examples: ["Je t'aide.", "On y va ensemble."]
    reply: r_help
    outcome: success
replies:
  r_ask: { text: "Ma fille est sur le marais." }
  r_order: { text: "Non. Pas ce soir." }
  r_help: { text: "Alors allons-y." }
  r_off: { text: "Je n'ai pas le temps." }
off_topic_reply: r_off
end_rules:
  - { outcome: failure }
outcomes:
  success: win
  failure: lose
tap_options:
  - { label: "Demander", intent: ask }
  - { label: "Ordonner", intent: order }
  - { label: "Aider", intent: help }
debrief:
  success: "Bravo."
  failure: "Dommage."
```

## scene win

Gagné.

-> END

## scene lose

Perdu.

-> END
"""


def score(body: str, after: str = "END") -> str:
    """A partition whose start scene `s` holds `body`. `after` is END, "choice" or "talk"."""
    target = {"END": "END", "choice": "c", "talk": "t"}[after]
    rest = {"END": "", "choice": CHOICE, "talk": TALK}[after]
    return f"{FRONT}\n## scene s\n\n{body.strip()}\n\n-> {target}\n{rest}"


@dataclass
class Rendered:
    """A fixture story generated with the fake engine, and a mixer on it."""

    folder: Path
    story: Story
    plan: Plan
    lock: Lock
    cache: AssetCache
    mixer: Mixer

    def new_mixer(self, **options) -> Mixer:
        return Mixer(self.story, self.plan, self.lock, self.cache, **options)


def render(tmp_path: Path, body: str, after: str = "END", takes: int = 1, **mixer_options) -> Rendered:
    """Write the partition, plan and generate it with the fake engine, and build a mixer."""
    folder = write_story(tmp_path, score(body, after), CAST)
    story, findings = load_story(folder)
    errors = [finding.format() for finding in findings if finding.level == "error"]
    assert not errors, errors
    plan, registry, lock = fake_plan(folder)
    report = generate_assets(plan, root=tmp_path, registry=registry, lock=lock, takes=takes)
    assert report.ok
    cache = AssetCache(tmp_path)
    mixer = Mixer(story, plan, lock, cache, **mixer_options)
    return Rendered(folder, story, plan, lock, cache, mixer)


def energy(audio: np.ndarray, start_s: float = 0.0, end_s: float | None = None) -> np.ndarray:
    """Energy per channel between two times (seconds)."""
    start = int(round(start_s * SR))
    end = audio.shape[0] if end_s is None else int(round(end_s * SR))
    return (audio[start:end].astype(np.float64) ** 2).sum(axis=0)
