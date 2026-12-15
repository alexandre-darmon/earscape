"""Plan: assets, places, variants, engines and keys (PRD 13.1 step 2, 13.3, 13.6)."""

from __future__ import annotations

import re

import pytest

from immerscore.engines.base import EngineRegistry
from immerscore.plan import (
    CONTINUOUS_SECONDS,
    PlanError,
    asset_key,
    key_fields,
    plain_prefix,
    plan_story,
    read_asset_licenses,
)
from immerscore.score.model import CastMember
from immerscore.score.parser import load_story

from .generation_helpers import MINI_CAST, MINI_SCORE, copy_reference, fake_plan, write_story

REAL_CAST = MINI_CAST.replace("engine: dummy", "engine: voxtral")


@pytest.fixture
def reference(tmp_path):
    return fake_plan(copy_reference(tmp_path))[0]


def test_every_place_of_the_reference_story_has_an_asset(reference):
    plan = reference
    assert all(re.fullmatch(r"[0-9a-f]{16}", key) for key in plan.assets)
    kinds = {kind: sum(1 for a in plan.assets.values() if a.kind == kind) for kind in ("line", "ambience", "music")}
    assert kinds == {"line": 48, "ambience": 4, "music": 1}
    for variant in ("plain", "rich"):
        assert plan.asset(variant, "intro:1") is not None
        assert plan.asset(variant, "lock:3") is not None  # BASTIEN's line
        assert plan.asset(variant, "path:reprompt") is not None
        for clip in ("reply:r_order", "reply:r_off_topic", "thinking", "not_understood", "idle"):
            assert plan.asset(variant, f"bastien:{clip}") is not None
    for (variant, ref), key in plan.places.items():
        assert any(use.variant == variant and use.ref == ref for use in plan.assets[key].uses)


def test_narration_is_one_asset_for_both_variants(reference):
    plain, rich = reference.asset("plain", "intro:1"), reference.asset("rich", "intro:1")
    assert plain is rich
    assert plain.variants == ["plain", "rich"]
    assert plain.text.startswith("Il pleut depuis trois jours sur Vaulx.")
    assert plain.who == "NARRATOR"
    assert reference.asset("plain", "path:reprompt") is reference.asset("rich", "path:reprompt")


def test_plain_variant_reads_character_lines_with_a_prefix(reference):
    plain, rich = reference.asset("plain", "lock:3"), reference.asset("rich", "lock:3")
    assert plain is not rich
    assert plain.who == "NARRATOR" and rich.who == "BASTIEN"
    assert plain.text == "Bastien : Je sais pourquoi tu viens. La réponse est non. La vanne reste fermée."
    assert rich.text == "Je sais pourquoi tu viens. La réponse est non. La vanne reste fermée."
    assert rich.request.style.endswith("; dur, épuisé")
    assert rich.request.style.startswith("homme d'une cinquantaine")
    assert plain.request.style == "posé, chaleureux, proche; dur, épuisé"
    assert reference.asset("plain", "bastien:thinking").text == "Bastien : Hmm…"
    assert reference.asset("rich", "bastien:thinking").request.style.endswith("; souffle, hésite")
    assert rich.uses[0].text == rich.text and rich.uses[0].who == "BASTIEN"


def test_cues_are_planned_for_the_rich_variant_only(reference):
    cues = [asset for asset in reference.assets.values() if asset.kind != "line"]
    assert cues and all(asset.variants == ["rich"] for asset in cues)
    assert reference.asset("plain", "intro:cue:1") is None
    # STOP, PAUSE and MOVE are applied by the timeline: willows:cue:5 is [STOP lullaby].
    assert reference.asset("rich", "willows:cue:5") is None
    assert reference.asset("rich", "willows:cue:4").kind == "sing"


def test_restated_continuous_cues_share_one_key(reference):
    music = reference.asset("rich", "intro:cue:2")
    assert music.kind == "music" and music.request.duration == CONTINUOUS_SECONDS
    assert music.refs == ["intro:cue:2", "bridge:cue:2", "willows:cue:2", "lock:cue:2"]
    gate = reference.asset("rich", "lock:cue:3")
    assert gate.refs == ["lock:cue:3", "end-success:cue:2", "end-partial:cue:2", "end-failure:cue:2"]
    assert gate.request.params == {"cue": "SFX", "loop": True}


def test_durations_of_cues(reference):
    rain = reference.asset("rich", "intro:cue:1")
    assert rain.kind == "ambience" and rain.request.duration == 30.0 and rain.request.params["cue"] == "AMBIENCE"
    thunder = reference.asset("rich", "intro:cue:4")
    assert thunder.request.duration is None and thunder.max_seconds == 10.0
    door = reference.asset("rich", "intro:cue:5")
    assert door.request.duration == 4.0 and door.max_seconds is None
    lullaby = reference.asset("rich", "willows:cue:4")
    assert lullaby.request.duration == 10.0
    assert lullaby.request.prompt == "fredonne une berceuse lente, sans paroles"
    assert lullaby.request.params["who"] == "JOUBERT" and lullaby.who == "JOUBERT"
    assert lullaby.request.prompt_en == "old woman humming a slow lullaby, no words"


def test_sing_default_and_long_continuous_durations(tmp_path):
    score = MINI_SCORE.replace(
        '[SFX porte qui claque | en="door slam"]',
        "[SING BASTIEN fredonne | en=hum]\n[MUSIC drone | dur=90s, en=drone]\n[SFX river | loop, dur=20s, en=river]",
    )
    plan, _, _ = fake_plan(write_story(tmp_path, score))
    assert plan.asset("rich", "intro:cue:2").request.duration == 8.0
    assert plan.asset("rich", "intro:cue:3").request.duration == 60.0
    assert plan.asset("rich", "intro:cue:4").request.duration == 20.0


def test_key_ignores_mix_parameters_and_follows_generation_parameters(tmp_path):
    base_folder = write_story(tmp_path / "a")
    base, _, _ = fake_plan(base_folder)
    door = base.asset("rich", "intro:cue:2").key

    def key_with(cue: str) -> str:
        folder = write_story(
            tmp_path / f"b{abs(hash(cue))}", MINI_SCORE.replace('[SFX porte qui claque | en="door slam"]', cue)
        )
        return fake_plan(folder)[0].asset("rich", "intro:cue:2").key

    assert key_with('[SFX porte qui claque | en="door slam", pos=left-far, vol=-3dB, at=+1s, wait]') == door
    assert key_with('[SFX porte qui claque | en="door slam", room=hall, occluded, fade=1s]') == door
    assert key_with('[SFX porte qui claque | en="wooden door slam"]') != door
    assert key_with('[SFX porte qui claque | en="door slam", seed=7]') != door
    assert key_with('[SFX porte qui claque | en="door slam", dur=2s]') != door
    assert key_with('[SFX porte qui grince | en="door slam"]') != door


def test_a_looped_sfx_and_a_one_shot_of_the_same_length_are_two_assets(tmp_path):
    score = MINI_SCORE.replace(
        '[SFX porte qui claque | en="door slam"]', "[SFX eau | dur=5s, en=water]\n[SFX eau | dur=5s, loop, en=water]"
    )
    plan, _, _ = fake_plan(write_story(tmp_path, score))
    one_shot, looped = plan.asset("rich", "intro:cue:2"), plan.asset("rich", "intro:cue:3")
    assert one_shot.key != looped.key
    assert not one_shot.request.params.get("loop") and looped.request.params["loop"] is True
    assert "loop" not in one_shot.key_fields  # keys of other assets do not change


def test_the_same_tune_sung_by_two_characters_is_two_assets(tmp_path):
    score = MINI_SCORE.replace(
        '[SFX porte qui claque | en="door slam"]', "[SING BASTIEN fredonne | en=hum]\n[SING NARRATOR fredonne | en=hum]"
    )
    plan, _, _ = fake_plan(write_story(tmp_path, score))
    bastien, narrator = plan.asset("rich", "intro:cue:2"), plan.asset("rich", "intro:cue:3")
    assert bastien.key != narrator.key
    assert (bastien.who, narrator.who) == ("BASTIEN", "NARRATOR")
    restated = write_story(tmp_path / "again", score.replace("[SING NARRATOR fredonne | en=hum]", ""))
    assert fake_plan(restated)[0].asset("rich", "intro:cue:2").key == bastien.key


def test_key_of_a_line_follows_text_voice_and_style(tmp_path):
    plan, _, _ = fake_plan(write_story(tmp_path / "a"))
    line = plan.asset("rich", "intro:2")
    assert line.key_fields == {
        "kind": "line",
        "engine": "fake",
        "engine_version": "1",
        "model": "fake",
        "text": "Rentre chez toi.",
        "prompt": None,
        "prompt_en": None,
        "voice": "v2",
        "reference": None,
        "style": "voix grave; dur",
        "duration": None,
        "seed": None,
    }
    other, _, _ = fake_plan(write_story(tmp_path / "b", cast=MINI_CAST.replace("voice: v2", "voice: v3")))
    assert other.asset("rich", "intro:2").key != line.key
    assert other.asset("rich", "intro:1").key == plan.asset("rich", "intro:1").key


def test_asset_key_is_canonical():
    from immerscore.engines.fake import FakeEngine

    fields = key_fields("line", FakeEngine(), text="Bonjour", voice="fake-1")
    shuffled = dict(reversed(list(fields.items())))
    assert asset_key(fields) == asset_key(shuffled)
    assert len(asset_key(fields)) == 16
    assert asset_key({**fields, "text": "Bonjour."}) != asset_key(fields)


def test_plain_only_and_node_filter(tmp_path):
    folder = copy_reference(tmp_path)
    plain, _, _ = fake_plan(folder, variants=("plain",))
    assert plain.variants == ("plain",)
    assert all(asset.kind == "line" and asset.variants == ["plain"] for asset in plain.assets.values())
    lock_only, _, _ = fake_plan(folder, nodes={"lock"})
    assert {use.node for asset in lock_only.assets.values() for use in asset.uses} == {"lock"}
    with pytest.raises(PlanError, match="unknown node"):
        fake_plan(folder, nodes={"nowhere"})
    with pytest.raises(PlanError, match="unknown variant"):
        fake_plan(folder, variants=("loud",))


def test_another_plain_voice_and_a_custom_prefix(tmp_path):
    score = MINI_SCORE.replace(
        "proper_nouns: [Vaulx]", "proper_nouns: [Vaulx]\nvariants:\n  plain:\n    voice: BASTIEN"
    )
    score = score.replace("BASTIEN (dur): Rentre chez toi.", "BASTIEN (dur): Rentre chez toi.\n\nJOUBERT: Entre donc.")
    cast = (
        MINI_CAST
        + 'JOUBERT:\n  display: "La mère Joubert"\n  engine: dummy\n  voice: v3\n  plain_prefix: "{display} dit : "\n'
    )
    plan, _, _ = fake_plan(write_story(tmp_path, score, cast))
    assert plan.asset("plain", "intro:1").text == "Il pleut sur Vaulx."  # narration: no prefix
    assert plan.asset("plain", "intro:1").who == "BASTIEN"
    assert plan.asset("plain", "intro:2").text == "Rentre chez toi."  # the plain voice's own line
    assert plan.asset("plain", "intro:3").text == "La mère Joubert dit : Entre donc."
    assert plain_prefix(CastMember(name="X", line=1, display="Xavier")) == "Xavier : "


def test_engines_without_forcing(tmp_path):
    folder = write_story(tmp_path, cast=REAL_CAST)
    story, _ = load_story(folder)
    plan = plan_story(story, tmp_path, EngineRegistry.from_root(tmp_path))
    line = plan.asset("rich", "intro:1")
    assert (line.engine, line.model, line.license) == (
        "voxtral",
        "mlx-community/Voxtral-4B-TTS-2603-mlx-4bit",
        "CC-BY-NC-4.0",
    )
    assert line.fallbacks == ["fake"]
    rain = plan.asset("rich", "intro:cue:1")
    assert rain.engine == "fake" and rain.fallbacks == []  # woosh, stableaudio3 and library are not available here
    assert plan.forced is None


def test_todo_voice_stops_a_real_render_but_not_a_fake_one(tmp_path):
    folder = write_story(tmp_path, cast=REAL_CAST.replace("voice: v2", 'voice: "TODO"'))
    story, _ = load_story(folder)
    with pytest.raises(PlanError, match="cast BASTIEN: voice is still TODO; choose one with immerscore cast"):
        plan_story(story, tmp_path, EngineRegistry.from_root(tmp_path))
    assert fake_plan(folder)[0].asset("rich", "intro:2").request.voice == "TODO"


def test_cue_engine_and_file_parameters(tmp_path):
    score = MINI_SCORE.replace(
        '[SFX porte qui claque | en="door slam"]',
        '[SFX porte | engine=fake, en="door"]\n[SFX cloche | file=bell.wav]\n[MUSIC theme | file=theme.wav]',
    )
    folder = write_story(tmp_path, score, REAL_CAST)
    (folder / "assets" / "bell.wav").write_bytes(b"RIFF-one")
    (folder / "assets" / "theme.wav").write_bytes(b"RIFF-two")
    (folder / "assets" / "LICENSES.md").write_text(
        "| File | Source | License |\n| --- | --- | --- |\n| bell.wav | recorded by the owner | CC0-1.0 |\n",
        encoding="utf-8",
    )
    story, _ = load_story(folder)
    registry = EngineRegistry.from_root(tmp_path)
    plan = plan_story(story, tmp_path, registry)
    assert plan.asset("rich", "intro:cue:2").engine == "fake"
    bell = plan.asset("rich", "intro:cue:3")
    assert (bell.engine, bell.license, bell.source, bell.fallbacks) == ("file", "CC0-1.0", "file", [])
    assert bell.request.params["file"] == str((folder / "assets" / "bell.wav").resolve())
    assert bell.key_fields["reference"] is not None
    assert plan.asset("rich", "intro:cue:4").license == "unknown"
    assert any("theme.wav has no line in assets/LICENSES.md" in warning for warning in plan.warnings)
    (folder / "assets" / "bell.wav").write_bytes(b"RIFF-changed")
    assert plan_story(story, tmp_path, registry).asset("rich", "intro:cue:3").key != bell.key
    assert read_asset_licenses(folder) == {"bell.wav": "CC0-1.0"}


def test_forced_fake_replaces_every_engine(tmp_path):
    score = MINI_SCORE.replace('[SFX porte qui claque | en="door slam"]', "[SFX cloche | file=bell.wav, engine=woosh]")
    folder = write_story(tmp_path, score, REAL_CAST)
    (folder / "assets" / "bell.wav").write_bytes(b"RIFF")
    plan, _, _ = fake_plan(folder)
    assert {asset.engine for asset in plan.assets.values()} == {"fake"}
    assert all(asset.fallbacks == [] for asset in plan.assets.values())


def test_missing_reference_file_and_unknown_speaker(tmp_path):
    cast = MINI_CAST.replace("  voice: v2\n", "  voice: v2\n  reference: voices/b.wav\n")
    with pytest.raises(PlanError, match="file not found: assets/voices/b.wav"):
        fake_plan(write_story(tmp_path / "a", cast=cast))
    with pytest.raises(PlanError, match="'BASTIEN' \\(speaker\\) is not in cast.yaml"):
        fake_plan(write_story(tmp_path / "b", cast=MINI_CAST.split("BASTIEN:")[0]))


def test_reference_recording_is_hashed_into_the_key(tmp_path):
    cast = MINI_CAST.replace("  voice: v2\n", "  voice: v2\n  reference: voices/b.wav\n")
    folder = write_story(tmp_path, cast=cast)
    (folder / "assets" / "voices").mkdir()
    (folder / "assets" / "voices" / "b.wav").write_bytes(b"one")
    first = fake_plan(folder)[0].asset("rich", "intro:2")
    assert first.request.reference == str((folder / "assets" / "voices" / "b.wav").resolve())
    assert len(first.key_fields["reference"]) == 64
    (folder / "assets" / "voices" / "b.wav").write_bytes(b"two")
    assert fake_plan(folder)[0].asset("rich", "intro:2").key != first.key


def test_the_file_engine_is_never_chosen_for_a_cue_without_file(tmp_path):
    from .generation_helpers import DummyEngine, TestRegistry

    score = MINI_SCORE.replace('[SFX porte qui claque | en="door slam"]', "[SING BASTIEN fredonne | en=hum]")
    folder = write_story(tmp_path, score, REAL_CAST)
    story, _ = load_story(folder)
    hum = plan_story(story, tmp_path, EngineRegistry.from_root(tmp_path)).asset("rich", "intro:cue:2")
    assert (hum.engine, hum.fallbacks) == ("fake", [])  # engines.yaml: sing: [soulx, file, fake]
    registry = TestRegistry({"sing": ["singer", "file", "fake"]}, {"singer": DummyEngine("singer", "sing")})
    hum = plan_story(story, tmp_path, registry).asset("rich", "intro:cue:2")
    assert (hum.engine, hum.fallbacks) == ("singer", ["fake"])
    with pytest.raises(PlanError, match="no available engine for sing"):
        plan_story(story, tmp_path, TestRegistry({"sing": ["file"]}, {}))


def test_the_story_language_is_in_the_key_of_engines_that_read_it(tmp_path):
    """Chatterbox sends the story language to the model; Voxtral's voice already sets it (keys unchanged)."""
    clone = MINI_CAST.replace("engine: dummy", "engine: chatterbox").replace("  voice: v2\n", "  reference: b.wav\n")
    keys = {}
    for lang in ("fr", "en"):
        score = MINI_SCORE.replace("lang: fr", f"lang: {lang}")
        for name, cast in (("clone", clone), ("preset", REAL_CAST)):
            root = tmp_path / f"{name}-{lang}"
            folder = write_story(root, score, cast)
            (folder / "assets" / "b.wav").write_bytes(b"RIFF")
            story, _ = load_story(folder)
            asset = plan_story(story, root, EngineRegistry.from_root(root)).asset("rich", "intro:2")
            keys[(name, lang)] = asset
    assert keys[("clone", "fr")].engine == "chatterbox"
    assert keys[("clone", "fr")].key_fields["lang"] == "fr"
    assert keys[("clone", "fr")].key != keys[("clone", "en")].key
    assert "lang" not in keys[("preset", "fr")].key_fields
    assert keys[("preset", "fr")].key == keys[("preset", "en")].key
