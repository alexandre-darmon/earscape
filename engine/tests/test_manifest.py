"""manifest.json: every field of spec/manifest.schema.json, validated before it is written (PRD 13.7)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from immerscore.export.manifest import (
    AudioIndex,
    ManifestError,
    build_manifest,
    clip_places,
    complete_variants,
    licenses_from_lock,
    read_manifest,
    referenced_files,
    validate_manifest,
    write_manifest,
)
from immerscore.score.model import Scene
from immerscore.score.parser import load_story

from .generation_helpers import fake_plan, write_story
from .mix_helpers import CAST

SCORE = """---
id: mini
title: "Mini"
lang: fr
version: 0.1.0
status: draft
start: s
flags: [seen, helped]
---

## scene s

[AMBIENCE pluie | en="rain"]

Il pleut.

@set seen
@unset helped
-> c

## choice c

```yaml
prompt: "Où vas-tu ?"
reprompt: { text: "Alors, à gauche ou à droite ?" }
reprompt_after: 20s
options:
  - { label: "À gauche", to: a, set: [helped] }
  - { label: "À droite", to: b, if: "seen" }
```

## scene a

À gauche.

-> t

## scene b

À droite.

-> END

## talk t

```yaml
character: BASTIEN
goal: "Convaincre Bastien."
hidden_need: "Il attend sa fille."
max_turns: 2
thinking: { text: "Hmm…" }
not_understood: { text: "Quoi ?" }
idle: { text: "Alors ?", after: 25s }
intents:
  - id: ask
    description: "Le joueur pose une question."
    examples: ["Pourquoi ?", "Qu'est-ce qui se passe ?"]
    reply: r_ask
    requires: "helped"
  - id: order
    description: "Le joueur donne un ordre."
    examples: ["Ouvre !", "Fais-le."]
    reply: r_order
    requires: "seen"
    else: ask
    critical: true
  - id: help
    description: "Le joueur propose son aide."
    examples: ["Je t'aide.", "On y va ensemble."]
    reply: r_help
    set: [helped]
    outcome: success
replies:
  r_ask: { text: "Ma fille est sur le marais." }
  r_order: { text: "Non." }
  r_help: { text: "Alors allons-y." }
  r_off: { text: "Je n'ai pas le temps." }
off_topic_reply: r_off
end_rules:
  - { if: "helped", outcome: success }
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


@pytest.fixture
def story(tmp_path):
    folder = write_story(tmp_path, SCORE, CAST)
    story, findings = load_story(folder)
    assert not [item for item in findings if item.level == "error"], findings
    return story


def full_index(story, variants=("plain", "rich")) -> AudioIndex:
    index = AudioIndex()
    for node in story.nodes.values():
        if isinstance(node, Scene):
            for variant in variants:
                index.segments[(node.id, variant)] = {"src": f"{node.id}.{variant}.aaaaaa.m4a", "duration": 2.5}
                index.captions[(node.id, variant)] = [{"t": 0.0, "d": 1.2, "who": "NARRATOR", "text": "Texte."}]
    for ref in clip_places(story):
        node, _, clip = ref.partition(":")
        for variant in variants:
            index.clips[(ref, variant)] = {
                "src": f"{node}.{clip.replace(':', '-')}.{variant}.bbbbbb.m4a",
                "duration": 1.0,
            }
    if "rich" in variants:
        for scene in ("s", "a"):
            index.loops[scene] = {"src": f"{scene}.loop.rich.cccccc.flac", "duration": 20.0}
    return index


LICENSES = [{"asset": "0123456789abcdef", "kind": "line", "source": "generated:fake", "license": "CC0-1.0"}]


def test_manifest_has_every_field_and_validates(story, tmp_path):
    manifest = build_manifest(story, full_index(story), LICENSES, "2026-12-20T10:00:00Z")
    validate_manifest(manifest)
    assert manifest["schema"] == "earscape.manifest/1"
    assert manifest["story"] == {
        "id": "mini",
        "title": "Mini",
        "lang": "fr",
        "version": "0.1.0",
        "rendered_at": "2026-12-20T10:00:00Z",
    }
    assert (manifest["start"], manifest["flags"], manifest["variants"]) == ("s", ["seen", "helped"], ["plain", "rich"])
    assert manifest["cast"] == {
        "NARRATOR": {"display": "Narrateur"},
        "BASTIEN": {"display": "Bastien"},
        "JOUBERT": {"display": "La mère Joubert"},
    }
    scene = manifest["nodes"]["s"]
    assert scene["audio"]["rich"] == {"src": "s.rich.aaaaaa.m4a", "duration": 2.5}
    assert scene["loop"] == {"rich": {"src": "s.loop.rich.cccccc.flac", "duration": 20.0}}
    assert scene["captions"]["plain"][0] == {"t": 0.0, "d": 1.2, "who": "NARRATOR", "text": "Texte."}
    assert (scene["set"], scene["unset"], scene["next"]) == (["seen"], ["helped"], [{"to": "c", "if": None}])
    assert "loop" not in manifest["nodes"]["b"], "a scene that ends the story has no loop"
    choice = manifest["nodes"]["c"]
    assert choice["bed"] == {"rich": {"src": "s.loop.rich.cccccc.flac", "duration": 20.0}}
    assert choice["reprompt"]["who"] == "NARRATOR" and choice["reprompt"]["after"] == 20.0
    assert set(choice["reprompt"]["audio"]) == {"plain", "rich"}
    assert choice["options"] == [
        {"label": "À gauche", "to": "a", "set": ["helped"], "unset": [], "if": None},
        {"label": "À droite", "to": "b", "set": [], "unset": [], "if": "seen"},
    ]
    talk = manifest["nodes"]["t"]
    assert talk["bed"] == {"rich": {"src": "a.loop.rich.cccccc.flac", "duration": 20.0}}
    intents = {item["id"]: item for item in talk["intents"]}
    assert intents["ask"]["else"] == "off_topic", "requires without else becomes off_topic"
    assert intents["order"]["else"] == "ask" and intents["order"]["critical"] is True
    assert intents["help"]["requires"] is None and intents["help"]["else"] is None
    assert intents["help"]["outcome"] == "success" and intents["help"]["set"] == ["helped"]
    assert talk["replies"]["r_ask"]["text"] == "Ma fille est sur le marais."
    assert set(talk["replies"]["r_ask"]["audio"]) == {"plain", "rich"}
    assert talk["thinking"]["text"] == "Hmm…" and talk["idle"]["after"] == 25.0
    assert talk["end_rules"] == [{"if": "helped", "outcome": "success"}, {"if": None, "outcome": "failure"}]
    assert talk["tap_options"][0] == {"label": "Demander", "intent": "ask", "if": None}
    assert talk["debrief"] == {"success": "Bravo.", "failure": "Dommage."}
    assert manifest["licenses"] == LICENSES
    path = write_manifest(manifest, tmp_path / "manifest.json")
    assert read_manifest(path) == manifest
    assert "s.loop.rich.cccccc.flac" in referenced_files(manifest)


def test_plain_only_manifest_has_no_loop_and_no_bed(story):
    manifest = build_manifest(story, full_index(story, ("plain",)), LICENSES, "2026-12-20T10:00:00Z")
    validate_manifest(manifest)
    assert manifest["variants"] == ["plain"]
    assert "loop" not in manifest["nodes"]["s"] and "bed" not in manifest["nodes"]["c"]
    assert set(manifest["nodes"]["t"]["thinking"]["audio"]) == {"plain"}


def test_variants_are_the_complete_ones(story):
    index = full_index(story)
    del index.clips[("t:idle", "rich")]
    assert complete_variants(story, index) == ["plain"]
    manifest = build_manifest(story, index, LICENSES, "2026-12-20T10:00:00Z")
    assert manifest["variants"] == ["plain"]
    validate_manifest(manifest)


def test_an_invalid_manifest_is_not_written(story, tmp_path):
    index = full_index(story)
    index.segments[("s", "plain")] = {"src": "s.plain.aaaaaa.m4a", "duration": 0}
    manifest = build_manifest(story, index, LICENSES, "2026-12-20T10:00:00Z")
    manifest["licenses"] = [{"asset": "short", "kind": "line", "source": "x", "license": "y"}]
    with pytest.raises(ManifestError) as error:
        write_manifest(manifest, tmp_path / "manifest.json")
    message = str(error.value)
    assert "nodes/s/audio/plain/duration" in message and "licenses/0/asset" in message
    assert not (tmp_path / "manifest.json").exists()


def test_index_round_trips_through_a_manifest(story):
    index = full_index(story)
    manifest = build_manifest(story, index, LICENSES, "2026-12-20T10:00:00Z")
    again = AudioIndex.from_manifest(json.loads(json.dumps(manifest)))
    assert again.segments == index.segments and again.clips == index.clips
    assert again.loops == index.loops and again.captions == index.captions
    newer = AudioIndex()
    newer.segments[("a", "rich")] = {"src": "a.rich.dddddd.m4a", "duration": 3.0}
    again.update(newer)
    assert build_manifest(story, again, LICENSES, "x")["nodes"]["a"]["audio"]["rich"]["src"] == "a.rich.dddddd.m4a"


def test_licenses_come_from_the_lock(tmp_path):
    folder = write_story(tmp_path, SCORE, CAST)
    plan, _, lock = fake_plan(folder)
    first = next(iter(plan.assets.values()))
    assert licenses_from_lock(plan, lock, folder) == [], "nothing generated yet"
    lock.set_auto(first.key, {"kind": first.kind, "engine": "fake", "take": 1, "license": "CC0-1.0"})
    assert licenses_from_lock(plan, lock, folder) == [
        {"asset": first.key, "kind": first.kind, "source": "generated:fake", "license": "CC0-1.0"}
    ]
    (folder / "assets" / "rain.wav").write_bytes(b"RIFF")
    asset = SimpleNamespace(
        key="aaaaaaaaaaaaaaaa",
        kind="ambience",
        engine="file",
        license="CC0-1.0",
        request=SimpleNamespace(params={"file": str(folder / "assets" / "rain.wav")}, reference=None),
    )
    library = SimpleNamespace(
        key="bbbbbbbbbbbbbbbb", kind="sfx", engine="library", license="CC0-1.0", request=SimpleNamespace(params={})
    )
    entries = {
        "aaaaaaaaaaaaaaaa": {"engine": "file", "kind": "ambience", "license": "CC-BY-4.0", "take": 1},
        "bbbbbbbbbbbbbbbb": {"engine": "library", "kind": "sfx", "license": "CC0-1.0", "take": 1},
    }
    fake_plan_ns = SimpleNamespace(assets={"a": asset, "b": library})
    fake_lock = SimpleNamespace(entry=entries.get)
    cache = SimpleNamespace(read_meta=lambda kind, key: {"takes": {"1": {"file": "rain/heavy.wav"}}})
    found = licenses_from_lock(fake_plan_ns, fake_lock, folder, cache)
    assert found[0]["source"] == "file:assets/rain.wav" and found[0]["license"] == "CC-BY-4.0"
    assert found[1]["source"] == "library:rain/heavy.wav"


def test_scene_changes_are_exported_as_their_net_effect(tmp_path):
    """The player applies `set` then `unset`; check applies the lines in file order. The last line wins."""
    score = SCORE.replace("@set seen\n@unset helped\n", "@unset seen\n@set seen\n@set helped\n@unset helped\n")
    folder = write_story(tmp_path, score, CAST)
    story, findings = load_story(folder)
    assert not [item for item in findings if item.level == "error"], findings
    manifest = build_manifest(story, full_index(story), LICENSES, "2026-12-20T10:00:00Z")
    validate_manifest(manifest)
    assert (manifest["nodes"]["s"]["set"], manifest["nodes"]["s"]["unset"]) == (["seen"], ["helped"])
