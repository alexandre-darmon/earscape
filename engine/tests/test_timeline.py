"""Timeline of a scene (PRD 11.7): cursor, PAUSE, at, wait, STOP, MOVE, from/to, crossfades, tail, END fade.

Each test writes a small partition, generates it with the fake engine and reads the timeline the
mixer builds. Expected times come from the take lengths in the timeline itself, so they do not depend
on the fake engine's speaking rate.
"""

from __future__ import annotations

import pytest

from immerscore.audio.spatial import Trajectory, named_position
from immerscore.audio.timeline import TAIL_S, TimelineError, build_timeline, shift
from immerscore.score.parser import load_story

from .generation_helpers import write_story
from .mix_helpers import CAST, render, score

GAP = 0.5  # defaults.line_gap of the fixture partitions


def approx(value: float) -> object:
    return pytest.approx(value, abs=1e-6)


def test_lines_follow_the_cursor_and_never_overlap(tmp_path):
    rendered = render(tmp_path, "Il pleut.\n\nBASTIEN: Rentre chez toi.\n\nTu restes là.")
    timeline = rendered.mixer.timeline("s", "rich")
    first, second, third = timeline.lines()
    assert first.start == 0.0
    assert second.start == approx(first.end + GAP)
    assert third.start == approx(second.end + GAP)
    assert timeline.cursor == approx(third.end + GAP)
    assert [caption["t"] for caption in timeline.captions] == [first.start, second.start, third.start]
    assert [caption["d"] for caption in timeline.captions] == [first.length, second.length, third.length]
    assert timeline.captions[1] == {"t": second.start, "d": second.length, "who": "BASTIEN", "text": "Rentre chez toi."}


def test_pause_adds_its_duration_in_both_variants(tmp_path):
    rendered = render(tmp_path, "Il pleut.\n\n[PAUSE 2s]\n\nTu attends.")
    for variant in ("plain", "rich"):
        timeline = rendered.mixer.timeline("s", variant)
        first, second = timeline.lines()
        assert second.start == approx(first.end + GAP + 2.0)
        assert timeline.pauses == [(approx(first.end + GAP), approx(first.end + GAP + 2.0))]


def test_cue_starts_at_cursor_plus_at_clamped_at_zero_and_does_not_move_the_cursor(tmp_path):
    body = """
[SFX porte | at=-5s, dur=1s]

Il pleut.

[SFX tonnerre | at=+0.4s, dur=1s]
[SFX chien | at=-0.3s, dur=1s]

Tu attends.
"""
    timeline = render(tmp_path, body).mixer.timeline("s", "rich")
    door, thunder, dog = timeline.cues()
    first, second = timeline.lines()
    assert door.start == 0.0  # 0 - 5 s, clamped
    assert thunder.start == approx(first.end + GAP + 0.4)
    assert dog.start == approx(first.end + GAP - 0.3)
    assert second.start == approx(first.end + GAP)  # cues without wait leave the cursor alone


def test_wait_moves_the_cursor_to_the_end_of_the_cue_never_back(tmp_path):
    body = """
Il pleut.

[SFX porte | dur=3s, wait]

Tu entres.

[SFX pas | at=-1s, dur=0.5s, wait]

Tu attends.
"""
    timeline = render(tmp_path, body).mixer.timeline("s", "rich")
    door, steps = timeline.cues()
    first, second, third = timeline.lines()
    assert door.end == approx(first.end + GAP + 3.0)
    assert second.start == approx(door.end)
    assert steps.end < second.end + GAP  # the cue ends before the cursor
    assert third.start == approx(second.end + GAP)  # max(cursor, end of the cue)


def test_music_with_wait_waits_for_its_dur_and_keeps_playing(tmp_path):
    body = "[MUSIC violoncelle | dur=4s, wait]\n\nIl pleut."
    timeline = render(tmp_path, body, after="choice").mixer.timeline("s", "rich")
    music = timeline.by_ref("s:cue:1")
    line = timeline.lines()[0]
    assert line.start == approx(4.0)
    assert music.continuous and music.end == approx(timeline.end)


def test_ambience_replacement_crossfades_over_the_new_fade(tmp_path):
    body = """
[AMBIENCE pluie | id=rain, fade=1s]

Il pleut.

[AMBIENCE vent | fade=3s]

Le vent se lève.
"""
    rendered = render(tmp_path, body, after="choice")
    timeline = rendered.mixer.timeline("s", "rich")
    rain, wind = timeline.cues()
    line = timeline.lines()[0]
    assert rain.fade_in == 1.0 and wind.fade_in == 3.0
    assert wind.start == approx(line.end + GAP)
    assert rain.stopped and rain.fade_out_at == approx(wind.start) and rain.fade_out == 3.0
    assert rain.end == approx(wind.start + 3.0)
    assert wind.end == approx(timeline.end) and not wind.stopped
    assert timeline.continuous_at_end() == [wind]
    # Rendered: the old bed is gone once the crossfade ends, the new one starts from silence.
    old = rendered.mixer.render_source(rain)
    assert old.shape[0] == round(rain.length * 48000)
    assert abs(old[-100:]).max() < 1e-3 < abs(old[: 48000 * 2]).max()
    new = rendered.mixer.render_source(wind)
    assert abs(new[:10]).max() < 1e-3


def test_music_replacement_uses_the_music_channel_only(tmp_path):
    body = "[AMBIENCE pluie]\n[MUSIC drone]\n\nIl pleut.\n\n[MUSIC thème | fade=1s]\n\nFin."
    timeline = render(tmp_path, body, after="choice").mixer.timeline("s", "rich")
    rain, drone, theme = timeline.cues()
    assert not rain.stopped and drone.stopped and not theme.stopped
    assert drone.fade_out == 1.0


def test_stop_fades_out_from_cursor_plus_at(tmp_path):
    body = """
[AMBIENCE pluie | id=rain]
[SFX rivière | id=river, loop, pos=left-far]
[MUSIC drone]

Il pleut.

[STOP rain | fade=1s]
[STOP river | at=+0.5s]
[STOP MUSIC | fade=0s]

Silence.
"""
    timeline = render(tmp_path, body, after="choice").mixer.timeline("s", "rich")
    rain, river, music = timeline.cues()
    cursor = timeline.lines()[0].end + GAP
    assert rain.fade_out_at == approx(cursor) and rain.fade_out == 1.0 and rain.end == approx(cursor + 1.0)
    assert river.fade_out_at == approx(cursor + 0.5) and river.fade_out == 2.0  # default STOP fade
    assert music.fade_out == 0.05  # never an instant cut
    assert timeline.continuous_at_end() == []
    assert timeline.lines()[1].start == approx(cursor)  # STOP does not move the cursor


def test_stop_on_a_one_shot_cuts_it_with_a_fade(tmp_path):
    body = "[SING JOUBERT fredonne | id=hum, dur=8s]\n\nIl pleut.\n\n[STOP hum | fade=1s]\n\nFin."
    timeline = render(tmp_path, body).mixer.timeline("s", "rich")
    hum = timeline.by_ref("s:cue:1")
    cursor = timeline.lines()[0].end + GAP
    assert hum.stopped and hum.fade_out_at == approx(cursor)
    assert hum.end == approx(cursor + 1.0)
    assert hum.end < 8.0


def test_sing_is_a_positioned_one_shot_of_8_seconds(tmp_path):
    timeline = render(tmp_path, "[SING JOUBERT fredonne]\n\nIl pleut.").mixer.timeline("s", "rich")
    sing = timeline.by_ref("s:cue:1")
    assert not sing.continuous and sing.length == approx(8.0) and sing.bus == "sfx"
    where = sing.trajectory.origin
    assert (where.az, where.dist) == (90.0, 1.0)  # the singer's cast position, right-near
    assert (sing.room, sing.occluded) == ("room", True)  # the singer's cast room and occlusion
    assert timeline.content_end == approx(8.0)


def test_move_a_character_keeps_its_new_position_for_later_lines(tmp_path):
    body = """
BASTIEN: Je suis là.

[MOVE BASTIEN | to=left-near, dur=1s]
[PAUSE 1.5s]

BASTIEN: Maintenant, je suis ici.
"""
    rendered = render(tmp_path, body, after="talk")
    timeline = rendered.mixer.timeline("s", "rich")
    first, second = timeline.lines()
    assert first.trajectory.position_at(0.0).az == 0.0  # cast position, front-mid
    end = second.trajectory.position_at(0.0)
    assert (end.az, end.dist) == (-90.0, 1.0)
    assert second.trajectory.is_static  # the move ended before the line
    assert timeline.position_at_end("BASTIEN").az == -90.0
    scene = rendered.mixer.mix_scene("s", "rich")
    assert scene.end_state.positions["BASTIEN"].az == -90.0


def test_move_during_a_line_moves_that_line(tmp_path):
    body = "BASTIEN: Je marche en parlant, longtemps, longtemps.\n\n[MOVE BASTIEN | at=-2s, to=right-mid, dur=1s]"
    timeline = render(tmp_path, body).mixer.timeline("s", "rich")
    line = timeline.lines()[0]
    start = line.end + GAP - 2.0 - line.start  # move start in the line's own time
    assert line.trajectory.position_at(start - 0.1).az == 0.0
    assert line.trajectory.position_at(start + 1.0).az == 90.0


def test_move_a_cue_from_its_position_and_with_from(tmp_path):
    body = """
[SFX rivière | id=river, loop, pos=left-mid]
[SFX cloche | id=bell, dur=6s]

Il pleut.

[MOVE river | to=right-mid, dur=2s]
[MOVE bell | from=back-mid, to=front-mid, dur=1s]

Fin.
"""
    timeline = render(tmp_path, body).mixer.timeline("s", "rich")
    river, bell = timeline.cues()
    moved_at = timeline.lines()[0].end + GAP
    assert river.trajectory.position_at(moved_at - 0.01).az == -90.0
    assert river.trajectory.position_at(moved_at + 1.0).az == pytest.approx(0.0, abs=1.0)  # passes in front
    assert river.trajectory.position_at(moved_at + 2.0).az == 90.0
    assert abs(bell.trajectory.position_at(moved_at).az) == 180.0  # jumps to from=
    assert bell.trajectory.position_at(moved_at + 1.0).az == 0.0


def test_sfx_from_to_moves_during_dur(tmp_path):
    timeline = render(tmp_path, "[SFX tronc | from=left-mid, to=right-mid, dur=4s]\n\nIl passe.").mixer.timeline(
        "s", "rich"
    )
    log = timeline.by_ref("s:cue:1")
    assert not log.trajectory.is_static
    assert log.trajectory.position_at(0.0).az == -90.0
    assert log.trajectory.position_at(2.0).az == pytest.approx(0.0)
    assert log.trajectory.position_at(4.0).az == 90.0


def test_tail_after_the_last_one_shot_and_continuous_sources_play_through_it(tmp_path):
    body = "[AMBIENCE pluie]\n\nIl pleut.\n\n[SFX orage | dur=6s]"
    timeline = render(tmp_path, body, after="choice").mixer.timeline("s", "rich")
    rain, storm = timeline.cues()
    assert storm.end > timeline.cursor
    assert timeline.content_end == approx(storm.end)
    assert timeline.end == approx(storm.end + TAIL_S)
    assert rain.end == approx(timeline.end) and rain.fade_out_at is None
    assert not timeline.end_fade


def test_tail_after_the_cursor(tmp_path):
    timeline = render(tmp_path, "[SFX porte | dur=1s]\n\nIl pleut longtemps sur le village.").mixer.timeline(
        "s", "rich"
    )
    assert timeline.content_end == approx(timeline.cursor)
    assert timeline.end == approx(timeline.cursor + TAIL_S)


def test_end_fade_when_the_only_transition_is_end(tmp_path):
    body = "[AMBIENCE pluie]\n[SFX rivière | loop]\n\nIl pleut."
    rendered = render(tmp_path, body)
    timeline = rendered.mixer.timeline("s", "rich")
    assert timeline.end_fade
    for source in timeline.cues():
        assert source.fade_out_at == approx(timeline.content_end) and source.fade_out == TAIL_S
        assert source.end == approx(timeline.end)
    rain = rendered.mixer.render_source(timeline.cues()[0])
    assert abs(rain[-10:]).max() < 1e-3  # faded out by the end of the tail


def test_plain_has_only_lines_and_pauses_centred_and_dry(tmp_path):
    body = """
[AMBIENCE pluie]
[SFX porte | dur=3s, wait]

BASTIEN (dur | pos=left-far, vol=-6dB, room=cave): Rentre chez toi.

[PAUSE 1s]
[MOVE BASTIEN | to=right-near]

Il pleut.
"""
    rendered = render(tmp_path, body)
    plain = rendered.mixer.timeline("s", "plain")
    assert [source.kind for source in plain.sources] == ["line", "line"]
    first, second = plain.sources
    assert first.start == 0.0  # the waiting SFX does not exist in plain
    assert all(source.head and source.trajectory is None and source.room == "none" for source in plain.sources)
    assert first.gain_db == 0.0
    assert second.start == approx(first.end + GAP + 1.0)
    assert plain.captions[0]["text"] == "Rentre chez toi."  # no plain prefix in captions
    rich_first = rendered.mixer.timeline("s", "rich").lines()[0]
    assert first.length > rich_first.length  # the plain voice also says "Bastien : "


def test_levels_rooms_and_occlusion_of_lines(tmp_path):
    body = """
BASTIEN: Bonsoir.

BASTIEN (| vol=-6dB, room=cave, occluded): Plus bas.

JOUBERT: Entre.

JOUBERT (| vol=0dB, occluded=false, az=-30): Viens.

Le narrateur parle.
"""
    lines = render(tmp_path, body).mixer.timeline("s", "rich").lines()
    assert [line.gain_db for line in lines] == [0.0, -6.0, -3.0, 0.0, 0.0]  # line vol > cast vol > 0
    assert [line.room for line in lines[:4]] == ["outdoor", "cave", "room", "room"]  # line > cast > story
    assert [line.occluded for line in lines[:4]] == [False, True, True, False]
    viens = lines[3].trajectory.origin
    assert (viens.az, viens.dist) == (-30.0, 1.0)  # az overrides the cast position, distance kept
    narrator = lines[4]
    assert narrator.head and narrator.trajectory is None and narrator.room == "none"


def test_cue_defaults(tmp_path):
    body = "[AMBIENCE pluie]\n[MUSIC drone]\n[SFX porte]\n[SING JOUBERT berceuse]\n[SFX vent | vol=-3dB]\n\nIl pleut."
    timeline = render(tmp_path, body).mixer.timeline("s", "rich")
    ambience, music, door, sing, wind = timeline.cues()
    assert [source.gain_db for source in timeline.cues()] == [-20.0, -26.0, -12.0, -14.0, -3.0]
    assert [source.bus for source in timeline.cues()] == ["ambience", "music", "sfx", "sfx", "sfx"]
    assert ambience.fade_in == 2.0 and music.fade_in == 2.0 and door.fade_in == 0.0
    assert ambience.trajectory is None and music.trajectory is None
    assert door.trajectory.origin.name == "front-mid" and door.room == "outdoor-rain"


class StubLookup:
    """Fixed take lengths, to test cuts the fake engine never produces (it makes takes of exactly `dur`)."""

    def __init__(self, seconds: dict[str, float]):
        self.lengths = seconds

    def key(self, variant: str, ref: str) -> str:
        if ref not in self.lengths:
            raise KeyError(ref)
        return f"key-{ref}"

    def seconds(self, variant: str, ref: str) -> float:
        return self.lengths[ref]


def test_one_shot_is_cut_to_dur_and_sing_to_8_seconds(tmp_path):
    folder = write_story(tmp_path, score("[SFX porte | dur=3s, wait]\n[SING JOUBERT berceuse]\n\nIl pleut."), CAST)
    story, _ = load_story(folder)
    lookup = StubLookup({"s:cue:1": 9.0, "s:cue:2": 12.0, "s:1": 2.0})
    timeline = build_timeline(story, story.nodes["s"], "rich", lookup)
    door, sing = timeline.cues()
    assert (door.length, door.take_seconds) == (3.0, 9.0)
    assert sing.length == 8.0
    assert timeline.lines()[0].start == 3.0
    with pytest.raises(TimelineError, match="no planned asset"):
        build_timeline(story, story.nodes["s"], "rich", StubLookup({}))


def test_shift_keeps_moves_in_progress_and_simplifies_finished_ones():
    path = Trajectory.static(named_position("front-mid")).then(named_position("left-mid"), 2.0, 2.0)
    late = shift(path, 10.0)
    assert late.is_static and late.origin.az == -90.0
    during = shift(path, 3.0)
    assert during.position_at(0.0).az == pytest.approx(path.position_at(3.0).az)
    assert during.position_at(1.0).az == -90.0


def test_a_stop_timed_after_the_scene_end_does_not_happen_in_the_scene(tmp_path):
    """The bed plays to the end of the segment, so it is in the loop (PRD 13.5.5, D9)."""
    body = "[AMBIENCE pluie | id=rain]\n\nIl pleut.\n\n[STOP rain | at=+5s]"
    timeline = render(tmp_path, body, after="choice").mixer.timeline("s", "rich")
    rain = timeline.cues()[0]
    assert rain.fade_out_at is None and not rain.stopped
    assert rain.end == approx(timeline.end)
    assert timeline.continuous_at_end() == [rain]


def test_a_bed_that_starts_after_the_scene_end_is_not_in_the_loop(tmp_path):
    body = "[AMBIENCE pluie | id=rain]\n\nIl pleut.\n\n[AMBIENCE vent | id=wind, at=+5s]"
    timeline = render(tmp_path, body, after="choice").mixer.timeline("s", "rich")
    rain, wind = timeline.cues()
    assert wind.length == 0.0
    assert not rain.stopped and rain.end == approx(timeline.end)
    assert timeline.continuous_at_end() == [rain]


def test_the_end_fade_applies_when_a_stop_comes_after_the_scene_end(tmp_path):
    body = "[AMBIENCE pluie | id=rain]\n\nIl pleut.\n\n[STOP rain | at=+4s]"
    rendered = render(tmp_path, body)
    timeline = rendered.mixer.timeline("s", "rich")
    rain = timeline.cues()[0]
    assert timeline.end_fade
    assert rain.fade_out_at == approx(timeline.content_end) and rain.fade_out == TAIL_S
    audio = rendered.mixer.render_source(rain)
    assert abs(audio[-10:]).max() < 1e-3
