"""Unit tests of the partition parser (PRD 11.2 to 11.9) and of the value formats (11.5, 11.6)."""

from __future__ import annotations

import pytest

from immerscore.score import units
from immerscore.score.model import Choice, Cue, Scene, SpokenLine, Talk
from immerscore.score.parser import Reporter, parse_cast, parse_cue, parse_score, split_params

HEADER = """---
id: demo
title: "Démo"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: [clue]
---
"""


def parse(body: str):
    front, nodes, findings = parse_score(HEADER + body)
    return front, nodes, findings


def errors(findings):
    return [(item.line, item.message) for item in findings if item.level == "error"]


def test_front_matter_fields_and_defaults():
    front, _, findings = parse("\n## scene intro\n\nTexte.\n\n-> END\n")
    assert not findings
    assert (front.id, front.title, front.lang, front.version, front.status, front.start) == (
        "demo",
        "Démo",
        "fr",
        "0.1.0",
        "draft",
        "intro",
    )
    assert front.flags == ["clue"]
    assert front.line_gap == 0.35 and front.room == "none" and front.plain_voice == "NARRATOR"


def test_front_matter_must_open_the_file():
    _, _, findings = parse_score("## scene intro\n\nTexte.\n\n-> END\n")
    assert errors(findings) == [(1, "front matter missing: the file must start with a line '---'")]


def test_front_matter_unknown_field_and_bad_flag():
    text = HEADER.replace("flags: [clue]", "flags: [Clue]\nauthor: Alex")
    _, _, findings = parse_score(text + "\n## scene intro\n\nTexte.\n\n-> END\n")
    assert sorted(errors(findings)) == [
        (8, "front matter: invalid flag 'Clue' (use snake_case)"),
        (9, "front matter: unknown field 'author'"),
    ]


def test_nodes_and_author_notes():
    body = """
Note before the first node.

## scene intro

<!-- comment -->
// note
### note heading
Première ligne
deuxième ligne.

Nouveau paragraphe.

-> END
"""
    _, nodes, findings = parse(body)
    assert not findings
    scene = nodes["intro"]
    assert isinstance(scene, Scene) and scene.line == 13
    assert [(line.line, line.index, line.who, line.text) for line in scene.lines] == [
        (18, 1, "NARRATOR", "Première ligne deuxième ligne."),
        (21, 2, "NARRATOR", "Nouveau paragraphe."),
    ]


def test_comment_line_does_not_split_a_paragraph():
    _, nodes, _ = parse("\n## scene intro\n\nUn.\n<!-- note -->\nDeux.\n\n-> END\n")
    assert [line.text for line in nodes["intro"].lines] == ["Un. Deux."]


def test_dialogue_with_direction_and_parameters():
    body = "\n## scene intro\n\nBASTIEN (dur, épuisé | pos=left-near, vol=-3dB, occluded): Non.\n\n-> END\n"
    _, nodes, findings = parse(body)
    assert not findings
    line = nodes["intro"].lines[0]
    assert (line.who, line.direction, line.text, line.narration) == ("BASTIEN", "dur, épuisé", "Non.", False)
    assert line.params["pos"] == units.Position(-90.0, 0.0, 1.0, "left-near")
    assert line.params["vol"] == -3.0 and line.params["occluded"] is True


def test_dialogue_rejects_cue_only_parameters():
    _, _, findings = parse("\n## scene intro\n\nBASTIEN (| loop): Non.\n\n-> END\n")
    assert errors(findings) == [(13, "unknown parameter 'loop' for a spoken line")]


def test_state_changes_and_transitions():
    body = "\n## scene intro\n\nTexte.\n\n@set clue\n@unset clue\n-> intro if clue\n-> END\n"
    _, nodes, findings = parse(body)
    assert not findings
    scene = nodes["intro"]
    assert [(c.op, c.flags) for c in scene.changes] == [("set", ["clue"]), ("unset", ["clue"])]
    assert [(t.to, t.if_) for t in scene.transitions] == [("intro", "clue"), ("END", None)]


def test_transitions_must_be_last():
    _, _, findings = parse("\n## scene intro\n\n-> END\nTexte.\n")
    assert errors(findings) == [(14, "transitions must be the last lines of the scene")]


def test_unknown_directive():
    _, _, findings = parse("\n## scene intro\n\n@toggle clue\n-> END\n")
    assert errors(findings) == [(13, "unknown directive '@toggle' (use @set or @unset)")]


def cue(text: str):
    report = Reporter("x")
    return parse_cue(1, text, 1, report), [item.message for item in report.findings]


def test_cue_with_quoted_values_and_flags():
    parsed, messages = cue('[SFX tonnerre | id=thunder, pos=right-far, at=-0.5s, loop, en="rain, wind | storm"]')
    assert not messages
    assert isinstance(parsed, Cue)
    assert (parsed.type, parsed.description, parsed.id) == ("SFX", "tonnerre", "thunder")
    assert parsed.params["en"] == "rain, wind | storm"
    assert parsed.params["at"] == -0.5 and parsed.params["loop"] is True


@pytest.mark.parametrize(
    "text, message",
    [
        ("[SFX porte | vol=loud]", "invalid gain 'loud' for 'vol' (use -20dB)"),
        ("[SFX porte | fade=2]", "invalid duration '2' for 'fade' (use 2s or 500ms)"),
        ("[SFX porte | at=soon]", "invalid offset 'soon' for 'at' (use +0.4s, -0.5s or 500ms)"),
        ("[SFX porte | az=200]", "invalid position: az='200' must be a number of degrees from -180 to 180"),
        ("[SFX porte | dist=0.2]", "invalid position: dist='0.2' must be a number of metres, at least 0.5"),
        ("[SFX porte | room=church]", "invalid room 'church' (use none, room, hall, outdoor, outdoor-rain, cave)"),
        ("[SFX porte | dur=12s]", "invalid duration for 'dur': a one-shot SFX lasts at most 10s"),
        ("[SFX porte | pos]", "parameter 'pos' needs a value, for example pos=..."),
        ('[SFX porte | en="open]', "malformed cue: unclosed quote"),
        ("[SFX porte | loop,, wait]", "malformed cue: empty parameter (check the commas)"),
        ("[SFX porte | loop, loop]", "duplicate parameter 'loop'"),
        ("[AMBIENCE pluie | pos=left-far]", "unknown parameter 'pos' for AMBIENCE"),
        ("[PAUSE 1s | at=+1s]", "unknown parameter 'at' for PAUSE"),
        ("[MOVE river]", "malformed cue: MOVE needs a destination (to=, pos= or az=)"),
        ("[STOP]", "malformed cue: STOP takes a cue id, AMBIENCE or MUSIC, for example [STOP rain]"),
        ("[SFX]", "malformed cue: SFX needs a description (the generation prompt) or file="),
        ("[SFX une [porte]]", "malformed cue: '[' and ']' are not allowed in the description"),
        (
            "[SFX porte | file=../secret.wav]",
            "invalid file '../secret.wav': give a path inside the story's assets/ folder",
        ),
    ],
)
def test_invalid_cues(text, message):
    _, messages = cue(text)
    assert messages == [message]


def test_long_looped_sfx_is_allowed():
    _, messages = cue("[SFX rivière | loop, dur=30s]")
    assert messages == []


def test_pause_sing_move_stop():
    pause, _ = cue("[PAUSE 500ms]")
    assert pause.params["dur"] == 0.5
    sing, _ = cue("[SING JOUBERT fredonne | dur=10s, occluded]")
    assert sing.who == "JOUBERT" and sing.params["dur"] == 10.0
    move, _ = cue("[MOVE BASTIEN | to=left-near, dur=3s]")
    assert move.target == "BASTIEN" and move.params["to"].name == "left-near"
    stop, _ = cue("[STOP AMBIENCE | fade=1.5s]")
    assert stop.target == "AMBIENCE" and stop.params["fade"] == 1.5


def test_split_params_keeps_escaped_quotes():
    assert split_params('en="a \\"b\\", c", wait') == [("en", 'a "b", c'), ("wait", True)]


@pytest.mark.parametrize(
    "text, seconds", [("4s", 4.0), ("0.5s", 0.5), ("500ms", 0.5), ("4", None), ("-1s", None), ("4 s", None)]
)
def test_durations(text, seconds):
    assert units.parse_duration(text) == seconds


@pytest.mark.parametrize("text, value", [("+0.4s", 0.4), ("-0.5s", -0.5), ("0s", 0.0), ("-200ms", -0.2), ("x", None)])
def test_offsets(text, value):
    assert units.parse_offset(text) == pytest.approx(value) if value is not None else units.parse_offset(text) is None


@pytest.mark.parametrize("text, value", [("-20dB", -20.0), ("+3dB", 3.0), ("0dB", 0.0), ("-20", None), ("-20db", None)])
def test_gains(text, value):
    assert units.parse_gain(text) == value


@pytest.mark.parametrize(
    "name, az, el, dist",
    [
        ("front-mid", 0, 0, 3),
        ("front-right-near", 45, 0, 1),
        ("right-far", 90, 0, 12),
        ("back-right-mid", 135, 0, 3),
        ("back-near", 180, 0, 1),
        ("back-left-far", -135, 0, 12),
        ("left-mid", -90, 0, 3),
        ("front-left-near", -45, 0, 1),
        ("above-near", 0, 60, 1),
        ("below-far", 0, -45, 12),
    ],
)
def test_named_positions(name, az, el, dist):
    assert units.parse_position(name) == units.Position(az, el, dist, name)


@pytest.mark.parametrize("name", ["left", "left-close", "up-near", "", "front-mid-far"])
def test_invalid_positions(name):
    assert units.parse_position(name) is None


CHOICE = """
## scene intro

Texte.

-> path

## choice path

```yaml
prompt: "Où ?"
reprompt: { text: "Alors ?" }
reprompt_after: 20s
options:
  - { label: "Le pont", to: intro, set: [clue], if: "!clue" }
  - label: "Les saules"
    to: END
```
"""


def test_choice_yaml_with_line_numbers():
    _, nodes, findings = parse(CHOICE)
    assert not findings
    choice = nodes["path"]
    assert isinstance(choice, Choice)
    assert choice.prompt == "Où ?"
    assert choice.reprompt.text == "Alors ?" and choice.reprompt.who == "NARRATOR" and choice.reprompt.after == 20.0
    assert [(o.label, o.to, o.set, o.if_, o.line) for o in choice.options] == [
        ("Le pont", "intro", ["clue"], "!clue", 24),
        ("Les saules", "END", [], None, 25),
    ]


def test_choice_field_errors_point_to_the_yaml_line():
    body = CHOICE.replace('prompt: "Où ?"', 'prompt: "Où ?"\ncolor: red').replace("Le pont", "x" * 61)
    _, _, findings = parse(body)
    assert errors(findings) == [
        (21, "choice 'path': unknown field 'color'"),
        (25, "choice 'path': option 1: field 'label' is longer than 60 characters (61)"),
    ]


def test_yaml_error_has_the_file_line():
    body = '\n## choice path\n\n```yaml\nprompt: "Où ?"\noptions: [\n```\n'
    _, _, findings = parse(body)
    assert len(errors(findings)) == 1
    line, message = errors(findings)[0]
    assert line in (15, 16) and message.startswith("choice 'path': invalid YAML")


def test_unquoted_bang_expression_gets_a_hint():
    body = "\n## choice path\n\n```yaml\nprompt: x\noptions:\n  - { label: a, to: b, if: !clue }\n```\n"
    _, _, findings = parse(body)
    assert "put expressions that start with '!' in quotes" in errors(findings)[0][1]


def test_text_outside_the_yaml_block():
    _, _, findings = parse("\n## choice path\n\nUne phrase.\n\n```yaml\nprompt: x\noptions: []\n```\n")
    assert errors(findings) == [(13, "text outside the YAML block: a choice node holds one fenced YAML block")]


def test_invalid_heading_body_is_not_given_to_the_previous_node():
    body = "\n## scene intro\n\nTexte.\n\n-> END\n\n## scene Bad_Id\n\nAutre texte.\n"
    _, nodes, findings = parse(body)
    assert errors(findings) == [(17, "invalid node id 'Bad_Id' (use kebab-case, for example end-success)")]
    assert [line.text for line in nodes["intro"].lines] == ["Texte."]


def test_reference_talk_node(tmp_path):
    from .conftest import REFERENCE_STORY

    _, nodes, findings = parse_score((REFERENCE_STORY / "story.score.md").read_text(encoding="utf-8"))
    assert not findings
    bastien = nodes["bastien"]
    assert isinstance(bastien, Talk)
    assert bastien.character == "BASTIEN" and bastien.max_turns == 3
    assert [intent.id for intent in bastien.intents] == [
        "order",
        "village",
        "open_question",
        "clue",
        "fit_proposal",
        "generic_proposal",
    ]
    fit = bastien.intent("fit_proposal")
    assert (fit.requires, fit.else_, fit.outcome, fit.critical, fit.line) == (
        "need_found || clue_lantern || clue_lullaby",
        "generic_proposal",
        "success",
        True,
        146,
    )
    assert bastien.idle.after == 25.0 and bastien.thinking.text == "Hmm…"
    assert [(rule.if_, rule.outcome) for rule in bastien.end_rules] == [("need_found", "partial"), (None, "failure")]
    assert len(bastien.tap_options) == 7 and bastien.tap_options[0].line == 176


def test_reference_scene_items():
    from .conftest import REFERENCE_STORY

    _, nodes, _ = parse_score((REFERENCE_STORY / "story.score.md").read_text(encoding="utf-8"))
    willows = nodes["willows"]
    kinds = [(item.line, item.type if isinstance(item, Cue) else item.who) for item in willows.items]
    assert kinds == [
        (82, "AMBIENCE"),
        (83, "MUSIC"),
        (84, "SFX"),
        (86, "NARRATOR"),
        (88, "SING"),
        (90, "NARRATOR"),
        (92, "STOP"),
        (94, "JOUBERT"),
        (96, "NARRATOR"),
    ]
    assert [line.index for line in willows.items if isinstance(line, SpokenLine)] == [1, 2, 3, 4]
    assert [cue.index for cue in willows.cues] == [1, 2, 3, 4, 5]


def test_cast_file():
    cast, findings = parse_cast(
        'A:\n  display: "A"\n  engine: voxtral\n  voice: fr_male\n  vol: -3dB\n  occluded: true\n'
    )
    assert not findings
    assert cast["A"].vol == -3.0 and cast["A"].occluded is True and cast["A"].spatial == "world"


# Edge cases found in review ----------------------------------------------------------------------------------


def test_unclosed_html_comment_is_reported_where_it_opens():
    _, nodes, findings = parse("\n<!-- a note that never ends\n\n## scene intro\n\nTexte.\n\n-> END\n")
    assert errors(findings) == [(11, "HTML comment not closed: add '-->' after the note")]
    assert nodes == {}


def test_author_notes_inside_a_yaml_block_are_ignored():
    body = (
        "\n## choice path\n\n```yaml\n// a note line\nprompt: x  <!-- inline note -->\n<!-- a note\non two lines -->\n"
        "options:\n  - { label: a, to: x }\n  - { label: b, to: y }\n```\n"
    )
    _, nodes, findings = parse(body)
    assert not findings
    choice = nodes["path"]
    assert choice.prompt == "x"
    assert [option.line for option in choice.options] == [19, 20]


def test_unclosed_fence_is_reported_once_in_any_node():
    _, _, findings = parse("\n## scene intro\n\nTexte.\n```\n-> END\n")
    assert sorted(errors(findings)) == [
        (11, "scene 'intro' has no final unconditional transition: end it with '-> <node>' or '-> END'"),
        (14, "a fenced block is only allowed in choice and talk nodes"),
        (14, "fenced block not closed: add a line '```'"),
    ]
    _, _, findings = parse("\n## choice path\n\n```yaml\nprompt: x\n")
    assert errors(findings) == [(13, "fenced block not closed: add a line '```'")]


def test_byte_order_mark_is_ignored():
    front, nodes, findings = parse_score("﻿" + HEADER + "\n## scene intro\n\nTexte.\n\n-> END\n")
    assert not findings
    assert front.id == "demo" and "intro" in nodes


@pytest.mark.parametrize(
    "text, message",
    [
        ("[SFX porte | en=a | b]", "malformed cue: '|' in a value: put the value in double quotes"),
        ("[SFX porte | en=a]b]", "malformed cue: ']' in a value: put the value in double quotes"),
        ("[SFX porte | en=a [b]", "malformed cue: '[' in a value: put the value in double quotes"),
    ],
)
def test_unquoted_reserved_characters_in_parameters(text, message):
    _, messages = cue(text)
    assert messages == [message]


def test_quoted_values_may_hold_reserved_characters():
    parsed, messages = cue('[SFX porte | en="a | b ] c [ d, e", wait]')
    assert not messages
    assert parsed.params == {"en": "a | b ] c [ d, e", "wait": True}


def test_numeric_position_and_bare_booleans():
    parsed, messages = cue("[SFX porte | az=-90, el=10.5, dist=3m, occluded, loop=false, wait=true]")
    assert not messages
    assert parsed.params == {"az": -90.0, "el": 10.5, "dist": 3.0, "occluded": True, "loop": False, "wait": True}


def test_direction_with_parentheses_is_an_error_not_narration():
    _, nodes, findings = parse("\n## scene intro\n\nBASTIEN (dur (très)): Non.\n\n-> END\n")
    assert errors(findings) == [
        (13, "malformed spoken line: write 'NAME (direction): text', without parentheses inside the direction")
    ]
    assert nodes["intro"].lines == []


def test_narration_may_start_with_a_capital_word_and_parentheses():
    _, nodes, findings = parse("\n## scene intro\n\nA (petit) pas, puis un autre.\n\n-> END\n")
    assert not findings
    assert nodes["intro"].lines[0].narration


def test_heading_without_space_is_an_error():
    _, nodes, findings = parse("\n## scene intro\n\nTexte.\n\n-> END\n\n##scene other\n\nAutre.\n\n-> END\n")
    assert errors(findings) == [
        (17, "malformed heading: put a space after the '#' signs, for example '## scene intro'")
    ]
    assert [line.text for line in nodes["intro"].lines] == ["Texte."]


def test_note_heading_without_space_is_an_error_and_skipped():
    _, nodes, findings = parse("\n## scene intro\n\nTexte.\n###note\nSuite.\n\n-> END\n")
    assert errors(findings) == [
        (14, "malformed heading: put a space after the '#' signs, for example '## scene intro'")
    ]
    assert [line.text for line in nodes["intro"].lines] == ["Texte. Suite."]


@pytest.mark.parametrize(
    "line, message",
    [
        ("-> a b", "malformed transition: use '-> <node>', '-> <node> if <expression>' or '-> END'"),
        ("-> a iff x", "malformed transition: use '-> <node>', '-> <node> if <expression>' or '-> END'"),
        ("@set", "@set needs at least one flag"),
    ],
)
def test_malformed_scene_directives(line, message):
    _, _, findings = parse(f"\n## scene intro\n\nTexte.\n\n{line}\n-> END\n")
    assert (15, message) in errors(findings)


def test_dialogue_variants():
    body = "\n## scene intro\n\nBASTIEN : Non.\nBASTIEN(dur): Oui.\nJOUBERT (| pos=right-near): Là.\n\n-> END\n"
    _, nodes, findings = parse(body)
    assert not findings
    assert [(line.who, line.direction, line.text) for line in nodes["intro"].lines] == [
        ("BASTIEN", None, "Non."),
        ("BASTIEN", "dur", "Oui."),
        ("JOUBERT", None, "Là."),
    ]
    assert nodes["intro"].lines[2].params["pos"].name == "right-near"


@pytest.mark.parametrize("seed", ["²", "１２", "-3", "1.5", "x"])
def test_a_seed_that_is_not_ascii_digits_is_an_error_not_a_crash(seed):
    from immerscore.score.parser import Reporter, parse_cue

    findings = []
    cue = parse_cue(12, f"[AMBIENCE pluie | seed={seed}]", 1, Reporter("story.score.md", findings))
    assert [item.message for item in findings] == [f"invalid seed '{seed}' (use a whole number)"]
    assert cue is None or "seed" not in cue.params
