"""Mix of both variants (PRD 13.5, 13.6): buses, narrator, plain, ducking, loops, talk clips, loudness.

Small partitions are generated with the fake engine (see mix_helpers.py). The reference story tests read
the mix of the shared session render (conftest.py `reference_render`): every scene, loop and clip, and
how long mixing took.
"""

from __future__ import annotations

import json
import math
import re

import numpy as np
import pytest
import soundfile

from immerscore.audio import loops, master
from immerscore.audio.io import SR
from immerscore.audio.timeline import BUSES
from immerscore.lock import pick_take
from immerscore.mix import (
    MixError,
    clip_refs,
    followed_by_input,
    nodes_to_mix,
    preceding_scene,
)
from immerscore.score.model import Scene

from .generation_helpers import fake_plan
from .mix_helpers import energy, render

ALL_STEMS = {"keep_stems": BUSES}


def rms_db(audio: np.ndarray, start_s: float, end_s: float) -> float:
    part = audio[int(start_s * SR) : int(end_s * SR)].astype(np.float64)
    return 10 * math.log10(max(float(np.mean(part**2)), 1e-30))


def test_each_cue_type_goes_to_its_bus(tmp_path):
    body = "[AMBIENCE pluie]\n[MUSIC drone]\n[SFX porte | dur=1s]\n[SING JOUBERT berceuse | dur=2s]\n\nIl pleut."
    rendered = render(tmp_path, body, **ALL_STEMS)
    scene = rendered.mixer.mix_scene("s", "rich")
    assert set(scene.stems) == set(BUSES)
    assert all(energy(scene.stems[name]).sum() > 0 for name in BUSES)
    only_sfx = render(tmp_path / "sfx", "[SFX porte | dur=1s]\n[SING JOUBERT berceuse | dur=2s]", **ALL_STEMS)
    stems = only_sfx.mixer.mix_scene("s", "rich").stems
    assert energy(stems["sfx"]).sum() > 0
    assert energy(stems["dialogue"]).sum() == energy(stems["ambience"]).sum() == energy(stems["music"]).sum() == 0
    beds = render(tmp_path / "beds", "[AMBIENCE pluie]\n\nIl pleut.", **ALL_STEMS).mixer.mix_scene("s", "rich").stems
    assert energy(beds["ambience"]).sum() > 0 and energy(beds["music"]).sum() == energy(beds["sfx"]).sum() == 0


def test_narrator_is_centred_and_dry_in_rich(tmp_path):
    rendered = render(tmp_path, "Le narrateur parle doucement.")
    scene = rendered.mixer.mix_scene("s", "rich")
    dialogue = scene.stems["dialogue"]
    line = scene.timeline.lines()[0]
    assert np.array_equal(dialogue[:, 0], dialogue[:, 1])
    assert energy(dialogue, 0, line.end).sum() > 0
    assert energy(dialogue, line.end + 0.001).sum() == 0  # no reverb tail


def test_a_character_is_placed_in_its_room(tmp_path):
    rendered = render(tmp_path, "JOUBERT: Entre donc, il fait froid dehors.")
    scene = rendered.mixer.mix_scene("s", "rich")
    dialogue = scene.stems["dialogue"]
    line = scene.timeline.lines()[0]
    left, right = energy(dialogue)
    assert right > 2 * left  # right-near
    assert energy(dialogue, line.end + 0.05).sum() > 0  # the room rings after the line


def test_moving_sfx_goes_from_left_to_right(tmp_path):
    rendered = render(tmp_path, "[SFX tronc | from=left-mid, to=right-mid, dur=4s, room=none]", **ALL_STEMS)
    sfx = rendered.mixer.mix_scene("s", "rich").stems["sfx"]
    early, late = energy(sfx, 0.2, 1.2), energy(sfx, 2.8, 3.8)
    assert early[0] > early[1] and late[1] > late[0]


def test_plain_has_no_cue_energy(tmp_path):
    body = "[AMBIENCE pluie]\n[MUSIC drone]\n[SFX rivière | loop, pos=left-far]\n\nIl pleut.\n\n[SFX porte | dur=3s]"
    rendered = render(tmp_path, body, after="choice", **ALL_STEMS)
    plain = rendered.mixer.mix_scene("s", "plain")
    rich = rendered.mixer.mix_scene("s", "rich")
    assert [source.kind for source in plain.timeline.sources] == ["line"]
    line_end = plain.timeline.lines()[0].end
    assert all(energy(plain.stems[name]).sum() == 0 for name in ("sfx", "ambience", "music"))
    assert np.abs(plain.audio[int((line_end + 0.2) * SR) :]).max() < 1e-4  # silence after the line
    assert np.abs(rich.audio[int((line_end + 0.2) * SR) : -int(0.1 * SR)]).max() > 0.01  # beds and cues
    assert plain.duration < rich.duration  # the 3 s SFX extends only the rich scene
    with pytest.raises(MixError, match="no loop"):
        rendered.mixer.mix_loop(plain)


def test_beds_are_ducked_under_the_voice_and_sfx_is_not(tmp_path):
    body = "[AMBIENCE pluie | fade=0s]\n[MUSIC drone | fade=0s]\n[SFX rivière | loop]\n\n" + "Il pleut sans arrêt. " * 6
    rendered = render(tmp_path, body, after="choice", **ALL_STEMS)
    scene = rendered.mixer.mix_scene("s", "rich")
    line = scene.timeline.lines()[0]
    during = (line.start + 1.0, line.end - 0.5)
    after = (line.end + 0.9, scene.duration - 0.1)

    def ducking_db(bus: str, window: tuple[float, float]) -> float:
        """Level of the bus relative to its sources rendered alone, without ducking."""
        alone = sum(rendered.mixer.render_source(source) for source in scene.timeline.cues() if source.bus == bus)
        return rms_db(scene.stems[bus], *window) - rms_db(alone, *window)

    assert ducking_db("ambience", during) == pytest.approx(-4.0, abs=0.3)
    assert ducking_db("music", during) == pytest.approx(-6.0, abs=0.3)
    assert ducking_db("sfx", during) == pytest.approx(0.0, abs=0.01)
    for bus in ("ambience", "music"):
        assert ducking_db(bus, after) == pytest.approx(0.0, abs=0.1)  # released after the voice


def test_segment_is_mastered_and_ends_with_a_short_fade(tmp_path):
    rendered = render(tmp_path, "[AMBIENCE pluie]\n\nIl pleut.", after="choice")
    scene = rendered.mixer.mix_scene("s", "rich")
    assert scene.audio.shape == (round(scene.timeline.end * SR), 2) and scene.audio.dtype == np.float32
    assert scene.duration == pytest.approx(scene.timeline.end, abs=1 / SR)
    assert master.integrated_lufs(scene.audio) == pytest.approx(-16.0, abs=0.2)
    assert master.true_peak_dbtp(scene.audio) <= -1.0
    assert np.abs(scene.audio[-1]).max() < 1e-4 < np.abs(scene.audio[-int(0.2 * SR) : -int(0.06 * SR)]).max()


def test_loop_is_20_seconds_seamless_and_uses_the_scene_gain(tmp_path):
    body = """
[AMBIENCE pluie]
[MUSIC drone]
[SFX rivière | id=river, loop, pos=left-far]
[SFX porte | dur=1s]

Il pleut.

[SFX vent | id=wind, loop]
[STOP wind | fade=1s]
"""
    rendered = render(tmp_path, body, after="choice")
    scene = rendered.mixer.mix_scene("s", "rich")
    loop = rendered.mixer.mix_loop(scene)
    assert loop.audio.shape == (20 * SR, 2) and loop.duration == 20.0
    assert loop.sources == ["s:cue:1", "s:cue:2", "s:cue:3"]  # no speech, no one-shot, not the stopped wind
    assert loop.master.gain_db == scene.master.gain_db
    assert loop.seam_db < loops.SEAM_WARNING_DB
    assert loop.master.true_peak_dbtp <= -1.0
    left, right = energy(loop.audio)
    assert left > right  # the river stays on the left
    # The loop plays at the level of the scene's tail, where only the beds remain.
    tail = scene.audio[-int(1.3 * SR) : -int(0.1 * SR)]
    assert rms_db(loop.audio, 0, 20) == pytest.approx(rms_db(tail, 0, tail.shape[0] / SR), abs=1.5)
    # The loop point is as smooth as the rest of the loop.
    jumps = np.abs(np.diff(loop.audio, axis=0)).max(axis=1)
    wrap = np.abs(loop.audio[0] - loop.audio[-1]).max()
    assert wrap <= 2 * np.percentile(jumps, 99.9)


def test_clips_match_the_dialogue_of_the_preceding_scene(tmp_path):
    body = "[AMBIENCE pluie | vol=-10dB]\n[SFX rivière | loop, vol=-6dB]\n\nIl pleut.\n\nBASTIEN: Je ne bougerai pas."
    rendered = render(tmp_path, body, after="talk")
    assert preceding_scene(rendered.story, "t") == "s"
    for variant in ("plain", "rich"):
        scene = rendered.mixer.mix_scene("s", variant)
        clips = rendered.mixer.mix_clips("t", variant, scene)
        assert sorted(clips) == sorted(ref for ref, _, _ in clip_refs(rendered.story, "t"))
        brief_target = scene.dialogue_bus_lufs + scene.master.gain_db
        for clip in clips.values():
            assert clip.audio.shape[1] == 2 and clip.duration > 0
            assert abs(clip.lufs - scene.dialogue_lufs) <= 1.0
            assert abs(clip.lufs - brief_target) <= 1.0
            assert clip.true_peak_dbtp <= -1.0
        if variant == "plain":
            # The plain segment is only dialogue: its master output is the dialogue stem after mastering.
            reply = clips["t:reply:r_ask"]
            assert reply.lufs == pytest.approx(master.integrated_lufs(scene.audio), abs=0.2)
            assert reply.text == "Ma fille est sur le marais." and reply.who == "BASTIEN"


def test_reprompt_clip_uses_the_choice_scene(tmp_path):
    rendered = render(tmp_path, "[AMBIENCE pluie]\n\nOù vas-tu ?", after="choice")
    scene = rendered.mixer.mix_scene("s", "rich")
    clips = rendered.mixer.mix_clips("c", "rich", scene)
    assert list(clips) == ["c:reprompt"]
    reprompt = clips["c:reprompt"].audio
    assert np.array_equal(reprompt[:, 0], reprompt[:, 1])  # the narrator: centred and dry
    with pytest.raises(MixError, match="mixed for rich"):
        rendered.mixer.mix_clip("c", "c:reprompt", "plain", scene)


def test_talk_clip_is_heard_where_the_character_stands(tmp_path):
    body = "BASTIEN: Je vais à la vanne.\n\n[MOVE BASTIEN | to=left-near, dur=1s]\n[PAUSE 1s]"
    rendered = render(tmp_path, body, after="talk")
    scene = rendered.mixer.mix_scene("s", "rich")
    reply = rendered.mixer.mix_clip("t", "t:reply:r_order", "rich", scene)
    left, right = energy(reply.audio)
    assert left > 2 * right
    plain = rendered.mixer.mix_clip("t", "t:reply:r_order", "plain", rendered.mixer.mix_scene("s", "plain"))
    assert np.array_equal(plain.audio[:, 0], plain.audio[:, 1])


def test_spoken_takes_are_trimmed_of_silence(tmp_path):
    rendered = render(tmp_path, "Il pleut.")
    asset = rendered.plan.asset("rich", "s:1")
    path = rendered.cache.take_path("line", asset.key, 1)
    take, _ = soundfile.read(path, dtype="float32", always_2d=True)
    padded = np.concatenate([np.zeros((SR, 1), np.float32), take, np.zeros((2 * SR, 1), np.float32)])
    soundfile.write(path, padded, SR, subtype="FLOAT")
    line = rendered.new_mixer().timeline("s", "rich").lines()[0]
    assert line.length <= take.shape[0] / SR + 0.07  # at most 30 ms kept on each side


def test_the_mix_uses_the_take_chosen_in_the_lock(tmp_path):
    rendered = render(tmp_path, "BASTIEN: Rentre chez toi.", takes=2)
    asset = rendered.plan.asset("rich", "s:1")
    path = rendered.cache.take_path("line", asset.key, 2)
    take, _ = soundfile.read(path, dtype="float32", always_2d=True)
    longer = np.concatenate([take, take])
    soundfile.write(path, longer, SR, subtype="FLOAT")
    assert rendered.new_mixer().timeline("s", "rich").lines()[0].length < longer.shape[0] / SR - 0.5
    pick_take(rendered.lock, rendered.cache, asset.key, 2)
    chosen = rendered.new_mixer().timeline("s", "rich").lines()[0]
    assert chosen.length == pytest.approx(longer.shape[0] / SR, abs=0.07)


def test_missing_takes_and_variants_raise_mix_errors(tmp_path):
    rendered = render(tmp_path, "Il pleut.")
    with pytest.raises(MixError, match="not a scene"):
        rendered.mixer.mix_scene("missing", "rich")
    asset = rendered.plan.asset("rich", "s:1")
    rendered.cache.take_path("line", asset.key, 1).unlink()
    with pytest.raises(MixError, match="no take in the cache"):
        rendered.new_mixer().mix_scene("s", "rich")
    plan, _, _ = fake_plan(rendered.folder, variants=("plain",))
    mixer = rendered.new_mixer()
    mixer.plan = plan
    mixer.takes.plan = plan
    with pytest.raises(MixError, match="no planned asset for the rich variant"):
        mixer.mix_scene("s", "rich")


def test_story_helpers(tmp_path):
    rendered = render(tmp_path, "Il pleut.", after="talk")
    story = rendered.story
    assert followed_by_input(story, "s") and not followed_by_input(story, "win")
    assert preceding_scene(story, "t") == "s" and preceding_scene(story, "win") is None
    assert nodes_to_mix(story, ["t"]) == ["s", "t"]
    assert nodes_to_mix(story) == list(story.nodes)
    refs = [ref for ref, _, _ in clip_refs(story, "t")]
    assert refs[:4] == ["t:reply:r_ask", "t:reply:r_order", "t:reply:r_help", "t:reply:r_off"]
    assert refs[4:] == ["t:thinking", "t:not_understood"]
    assert clip_refs(story, "s") == []


@pytest.fixture(scope="module")
def reference_mix(reference_render):
    """The mix of the reference story (fake engine, 2 takes per line), as the shared session render made it."""
    messages = [line for line in reference_render.said if line.startswith("mix: ")]
    return reference_render.story, reference_render.mix, reference_render.mix_seconds, messages


def test_reference_story_mixes_in_seconds(reference_mix):
    story, result, elapsed, messages = reference_mix
    scenes = [node for node in story.nodes.values() if isinstance(node, Scene)]
    audio_seconds = sum(scene.duration for scene in result.scenes.values())
    print(
        f"mixed {len(result.scenes)} segments ({audio_seconds:.0f} s of audio), {len(result.loops)} loops and "
        f"{len(result.clips)} clips in {elapsed:.1f} s"
    )
    assert elapsed < 60, f"mixing the reference story took {elapsed:.1f} s"
    assert len(result.scenes) == 2 * len(scenes)
    assert messages[-1].startswith(f"mix: {2 * len(scenes)} segments, 2 loops, ")
    json.dumps(result.report())


def test_reference_story_levels(reference_mix):
    story, result, _, _ = reference_mix
    for node in story.nodes.values():
        if not isinstance(node, Scene):
            continue
        plain, rich = result.scenes[(node.id, "plain")], result.scenes[(node.id, "rich")]
        for scene in (plain, rich):
            assert scene.master.lufs_after == pytest.approx(-16.0, abs=0.2), scene.node
            assert master.true_peak_dbtp(scene.audio) <= -1.0
            assert len(scene.captions) == len(node.lines)
        assert abs(master.integrated_lufs(plain.audio) - master.integrated_lufs(rich.audio)) <= 0.5, node.id
        assert [caption["text"] for caption in plain.captions] == [line.text for line in node.lines]


def test_reference_story_loops_and_clips(reference_mix):
    story, result, _, _ = reference_mix
    assert sorted(result.loops) == ["intro", "lock"]  # followed by the choice `path` and the talk `bastien`
    for node_id, loop in result.loops.items():
        assert loop.audio.shape == (20 * SR, 2)
        assert loop.seam_db < loops.SEAM_WARNING_DB
        assert loop.master.gain_db == result.scenes[(node_id, "rich")].master.gain_db
    expected = {
        (variant, ref)
        for variant in ("plain", "rich")
        for node in ("path", "bastien")
        for ref, _, _ in clip_refs(story, node)
    }
    assert set(result.clips) == expected
    for (variant, ref), clip in result.clips.items():
        scene = result.scenes[(preceding_scene(story, clip.node), variant)]
        assert abs(clip.lufs - scene.dialogue_lufs) <= 1.0, ref
        assert clip.true_peak_dbtp <= -1.0
    # The narrator is never spatialized: its reprompt is centred in both variants.
    reprompt = result.clips[("rich", "path:reprompt")].audio
    assert np.array_equal(reprompt[:, 0], reprompt[:, 1])


def test_mixer_uses_the_spatializer_of_engines_yaml(tmp_path):
    from immerscore.mix import Mixer

    from .test_audio_spatial import write_sofa

    rendered = render(tmp_path, "[SFX porte | pos=left-mid, dur=1s, room=none]")
    engines = tmp_path / "engines.yaml"
    text = engines.read_text(encoding="utf-8")
    assert re.search(r"(?m)^spatial: \{ mode: hrtf, sofa: \.cache/", text)  # the repository's choice
    # Its SOFA file is not in this root (as in CI): the mix falls back to the simple spatializer.
    assert Mixer.from_root(rendered.story, rendered.plan, rendered.lock, tmp_path).spatializer.name == "simple"
    engines.write_text(re.sub(r"(?m)^spatial: .*$", "spatial: { mode: simple, sofa: null }", text))
    assert Mixer.from_root(rendered.story, rendered.plan, rendered.lock, tmp_path).spatializer.name == "simple"
    write_sofa(tmp_path / "tiny.sofa")
    engines.write_text(re.sub(r"(?m)^spatial: .*$", "spatial: { mode: hrtf, sofa: tiny.sofa }", text))
    mixer = Mixer.from_root(rendered.story, rendered.plan, rendered.lock, tmp_path, keep_stems=BUSES)
    assert mixer.spatializer.name == "hrtf"
    left, right = energy(mixer.mix_scene("s", "rich").stems["sfx"])
    assert left > 2 * right
    (tmp_path / "tiny.sofa").unlink()
    warnings: list[str] = []
    fallback = Mixer.from_root(rendered.story, rendered.plan, rendered.lock, tmp_path, on_warning=warnings.append)
    assert fallback.spatializer.name == "simple" and "SOFA file" in warnings[0]


def test_silent_scene_and_silent_loop_do_not_fail(tmp_path):
    rendered = render(tmp_path, "[AMBIENCE pluie | id=rain]\n\n[PAUSE 1s]\n\n[STOP rain | fade=0.5s]", after="choice")
    for variant in ("plain", "rich"):
        scene = rendered.mixer.mix_scene("s", variant)
        assert scene.duration == pytest.approx(1.0 + 1.5, abs=1e-3)
        assert scene.captions == [] and scene.dialogue_lufs == -math.inf
    loop = rendered.mixer.mix_loop(rendered.mixer.mix_scene("s", "rich"))
    assert loop.sources == [] and loop.audio.shape == (20 * SR, 2) and not np.any(loop.audio)
    json.dumps(loop.report())
    clip = rendered.mixer.mix_clips("c", "rich", rendered.mixer.mix_scene("s", "rich"))["c:reprompt"]
    assert math.isfinite(clip.lufs) and clip.true_peak_dbtp <= -1.0


def test_clips_reach_their_target_when_the_limiter_works_hard(tmp_path):
    """Sparse dialogue between loud effects: the clip target needs make-up gain after the limiter."""
    body = """[AMBIENCE pluie | id=rain]
[SFX riviere | id=river, loop, pos=left-far]

Tu sors.

[SFX pas dans la boue | pos=front-near, dur=10s, wait]

BASTIEN: Alors ?

[SFX tonnerre | pos=right-far, dur=8s, wait]"""
    rendered = render(tmp_path, body, after="choice")
    scene = rendered.mixer.mix_scene("s", "rich")
    clip = rendered.mixer.mix_clips("c", "rich", scene)["c:reprompt"]
    assert clip.lufs == pytest.approx(clip.target_lufs, abs=0.5)
    assert clip.true_peak_dbtp <= -1.0


def test_clips_after_a_scene_without_dialogue_aim_at_the_program_level(tmp_path):
    """No spoken line in the preceding scene: the clips sit at -16 LUFS in both variants."""
    body = "[AMBIENCE pluie | id=rain]\n\n[SFX on frappe à la porte | pos=front-near, dur=3s, wait]"
    rendered = render(tmp_path, body, after="choice")
    for variant in ("plain", "rich"):
        scene = rendered.mixer.mix_scene("s", variant)
        clip = rendered.mixer.mix_clips("c", variant, scene)["c:reprompt"]
        assert clip.target_lufs == master.MASTER_LUFS
        assert clip.lufs == pytest.approx(master.MASTER_LUFS, abs=0.5)
        assert clip.true_peak_dbtp <= -1.0
