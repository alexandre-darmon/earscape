"""One failing fixture per error rule of PRD 11.11, the warnings, and the cast rules of PRD 12."""

from __future__ import annotations

import pytest

from .conftest import CASTS, REFERENCE_STORY, SCORES, SHARED_CAST

# fixture name -> (line, message) of its only error.
ERROR_CASES = {
    # Front matter field missing or invalid; `start` is not a node
    "err-front-missing-field": (1, "front matter: missing field 'title'"),
    "err-front-invalid-field": (6, "front matter: invalid status 'final' (use draft, review or published)"),
    "err-front-id-mismatch": (2, "front matter: id 'another-id' must equal the folder name 'err-front-id-mismatch'"),
    "err-start-not-node": (7, "front matter: start 'opening' is not a node"),
    # Duplicate node id; unknown node type; transition or option pointing to an unknown node
    "err-duplicate-node": (17, "duplicate node id 'intro' (first defined on line 11)"),
    "err-unknown-node-type": (17, "unknown node type 'cutscene' (use scene, choice or talk)"),
    "err-transition-unknown-node": (15, "transition to unknown node 'nowhere'"),
    "err-option-unknown-node": (23, "choice 'path': option to unknown node 'nowhere'"),
    # Scene without a final unconditional transition
    "err-scene-no-final-transition": (
        32,
        "scene 'willows' has no final unconditional transition: end it with '-> <node>' or '-> END'",
    ),
    # Unknown cast name; unknown flag; expression syntax error
    "err-unknown-cast": (13, "unknown cast name 'BASTEIN'"),
    "err-unknown-flag": (15, "unknown flag 'lise_safe'"),
    "err-expr-syntax": (15, "expression syntax error in 'done &&': unexpected end of expression"),
    # Malformed cue; unknown cue type or parameter; invalid duration, gain or position
    "err-cue-malformed": (13, "malformed cue: a cue starts with '[' and ends with ']' on the same line"),
    "err-cue-unknown-type": (13, "unknown cue type 'NOISE' (use AMBIENCE, MUSIC, SFX, SING, PAUSE, MOVE, STOP)"),
    "err-cue-unknown-param": (13, "unknown parameter 'speed' for SFX"),
    "err-cue-invalid-duration": (13, "invalid duration '2 secondes' in PAUSE (use 2s or 500ms)"),
    "err-cue-invalid-gain": (13, "invalid gain '-6' for 'vol' (use -20dB)"),
    "err-cue-invalid-position": (
        13,
        "invalid position 'left-close' for 'pos' (use <direction>-<distance>, for example left-far)",
    ),
    # SING without a cast name; STOP or MOVE on an unknown id
    "err-sing-without-cast": (13, "SING without a cast name: write [SING NAME description]"),
    "err-stop-unknown-id": (14, "STOP on an unknown id 'river' (no cue with id=river earlier in this scene)"),
    "err-move-unknown-id": (13, "MOVE on an unknown id 'river' (no cue with id=river earlier in this scene)"),
    # Choice with fewer than 2 or more than 3 visible options in a reachable state
    "err-choice-too-few-options": (
        17,
        "choice 'path' has 1 visible option when the true flags are {} (none): a choice needs 2 or 3 visible options",
    ),
    "err-choice-too-many-options": (
        17,
        "choice 'path' has 4 visible options when the true flags are {} (none): a choice needs 2 or 3 visible options",
    ),
    # Talk rules
    "err-talk-unknown-reply": (41, "talk 'bastien': unknown reply id 'r_yes'"),
    "err-talk-unknown-outcome-node": (56, "talk 'bastien': unknown outcome node 'end-nowhere' for failure"),
    "err-talk-missing-off-topic-reply": (19, "talk 'bastien': missing field 'off_topic_reply'"),
    "err-talk-else-cycle": (34, "talk 'bastien': 'else' cycle: order -> ask -> order"),
    "err-talk-too-few-tap-options": (
        57,
        "talk 'bastien' has 1 visible tap option when the true flags are {} (none): "
        "a talk needs 2 or 3 visible tap options",
    ),
    "err-talk-too-many-tap-options": (
        57,
        "talk 'bastien' has 4 visible tap options when the true flags are {} (none): "
        "a talk needs 2 or 3 visible tap options",
    ),
    "err-talk-end-rules-no-final": (
        51,
        "talk 'bastien': end_rules without a final unconditional rule (the last rule has no 'if')",
    ),
    # A choice or talk node whose predecessors are not exactly one scene
    "err-predecessors-two-scenes": (
        24,
        "choice 'path' must have exactly one predecessor, a scene (found: intro, detour)",
    ),
    "err-predecessor-not-scene": (26, "choice 'second' must have exactly one predecessor, a scene (found: path)"),
    # No path from start reaches END; a cycle that contains no choice and no talk node
    "err-no-path-to-end": (7, "no path from start reaches END"),
    "err-scene-cycle": (17, "cycle without a choice or talk node: first -> second -> first"),
}

WARNING_CASES = {
    "warn-unreachable-node": (19, "scene 'orphan' is unreachable from start"),
    "warn-flag-set-never-read": (17, "flag 'done' is set but never read"),
    "warn-flag-read-never-set": (17, "flag 'done' is read but never set (it is always false)"),
    "warn-scene-without-ambience": (11, "scene 'intro' has no AMBIENCE: the rich variant would have a silent bed"),
    "warn-long-line": (15, "spoken line of 364 characters, over 300: split it (TTS quality drops)"),
    "warn-long-scene": (11, "scene 'intro' is estimated at 97 seconds, over 90: split it"),
}

CAST_ERRORS = {
    "missing-display": (7, "cast BASTIEN: missing field 'display'"),
    "missing-voice": (7, "cast BASTIEN: missing field 'voice' (or 'reference' to clone a recording)"),
    "unknown-engine": (9, "cast BASTIEN: unknown TTS engine 'elevenlabs' (known: voxtral, chatterbox, file, fake)"),
    "unknown-field": (11, "cast BASTIEN: unknown field 'colour'"),
    "invalid-spatial": (11, "cast BASTIEN: invalid spatial 'inside' (use world or head)"),
    "invalid-position": (
        11,
        "cast BASTIEN: invalid position 'left-close' (use <direction>-<distance>, for example front-mid)",
    ),
    "invalid-name": (12, "invalid cast name 'bastien_2' (use uppercase, for example BASTIEN)"),
    "reference-missing": (10, "cast BASTIEN: file not found: assets/voices/bastien.wav"),
}


def test_every_error_fixture_is_covered():
    on_disk = {path.name[: -len(".score.md")] for path in SCORES.glob("err-*.score.md")}
    assert on_disk == set(ERROR_CASES)


@pytest.mark.parametrize("name", sorted(ERROR_CASES))
def test_error_fixture(check_fixture, name):
    result = check_fixture(name)
    line, message = ERROR_CASES[name]
    found = [(item.file, item.line, item.message) for item in result.errors]
    assert found == [(f"{name}.score.md", line, message)]
    assert not result.ok


@pytest.mark.parametrize("name", sorted(WARNING_CASES))
def test_warning_fixture(check_fixture, name):
    result = check_fixture(name)
    assert result.ok, [item.format() for item in result.errors]
    line, message = WARNING_CASES[name]
    assert (line, message) in [(item.line, item.message) for item in result.warnings]


def test_valid_fixture_has_no_finding(check_fixture):
    result = check_fixture("valid")
    assert [item.format() for item in result.findings] == []
    # success and partial both lead to end-good: 2 branches x 2 endings.
    assert result.stats.paths == 4
    assert result.stats.nodes == {"scene": 6, "choice": 1, "talk": 1}


@pytest.mark.parametrize("name", sorted(CAST_ERRORS))
def test_cast_error(check_fixture, name):
    result = check_fixture("valid", CASTS / f"{name}.yaml")
    line, message = CAST_ERRORS[name]
    assert [(item.file, item.line, item.message) for item in result.errors] == [(f"{name}.yaml", line, message)]


def test_cast_voice_todo_is_a_warning(check_fixture):
    result = check_fixture("valid", CASTS / "voice-todo.yaml")
    assert result.ok
    assert [(item.line, item.message) for item in result.warnings] == [
        (10, "cast BASTIEN: voice is still TODO (render with a real engine will stop)")
    ]


def test_findings_are_sorted_by_file_then_line(check_fixture):
    result = check_fixture("err-choice-too-few-options", CASTS / "voice-todo.yaml")
    files = [item.file for item in result.findings]
    assert files == sorted(files, key=lambda name: name.endswith(".yaml"))
    lines = [item.line or 0 for item in result.findings if item.file.endswith(".score.md")]
    assert lines == sorted(lines)


def test_missing_story_files(tmp_path):
    from immerscore.score.validate import check_story

    result = check_story(tmp_path)
    assert [item.message for item in result.errors] == [
        f"file not found: {tmp_path / 'story.score.md'}",
        f"file not found: {tmp_path / 'cast.yaml'}",
    ]


def test_cue_file_must_exist_in_assets(tmp_path):
    from immerscore.score.validate import check_story

    folder = tmp_path / "demo"
    (folder / "assets").mkdir(parents=True)
    (folder / "assets" / "door.wav").write_bytes(b"")
    (folder / "cast.yaml").write_text('NARRATOR: { display: "N", engine: fake, voice: x }\n', encoding="utf-8")
    (folder / "story.score.md").write_text(
        "---\nid: demo\ntitle: D\nlang: fr\nversion: 0.1.0\nstatus: draft\nstart: intro\nflags: []\n---\n\n"
        "## scene intro\n\n[AMBIENCE pluie | file=rain.wav]\n[SFX porte | file=door.wav]\n\nTexte.\n\n-> END\n",
        encoding="utf-8",
    )
    result = check_story(folder)
    assert [(item.line, item.message) for item in result.errors] == [(13, "file not found: assets/rain.wav")]


# Reachable states, stats and edge cases found in review ------------------------------------------------------

HEADER = "---\nid: demo\ntitle: D\nlang: fr\nversion: 0.1.0\nstatus: draft\nstart: intro\nflags: [{flags}]\n---\n"
CAST = 'NARRATOR: { display: "N", engine: fake, voice: x }\nBASTIEN: { display: "B", engine: fake, voice: y }\n'


def scene(node_id: str, *lines: str) -> str:
    """A scene with an ambience, one narration line, then the given lines (state changes and transitions)."""
    return f"\n## scene {node_id}\n\n[AMBIENCE pluie]\nTexte.\n\n" + "\n".join(lines) + "\n"


def choice(node_id: str, *options: str) -> str:
    items = "".join(f"  - {option}\n" for option in options)
    return f"\n## choice {node_id}\n\n```yaml\nprompt: x\noptions:\n{items}```\n"


def check_text(tmp_path, body: str, flags: str = ""):
    from immerscore.score.validate import check_story

    folder = tmp_path / "demo"
    folder.mkdir(exist_ok=True)
    (folder / "story.score.md").write_text(HEADER.format(flags=flags) + body, encoding="utf-8")
    (folder / "cast.yaml").write_text(CAST, encoding="utf-8")
    return check_story(folder)


def lines_and_messages(findings):
    return [(item.line, item.message) for item in findings]


def test_visible_options_are_counted_in_every_reachable_state(tmp_path):
    body = (
        scene("intro", "-> path")
        + choice("path", "{ label: a, to: lit, set: [lamp] }", "{ label: b, to: dark }")
        + scene("lit", "-> lock")
        + scene("dark", "-> lock")
        + scene("lock", "-> door")
        + choice("door", "{ label: c, to: END }", '{ label: d, to: END, if: "!lamp" }')
    )
    result = check_text(tmp_path, body, "lamp")
    assert lines_and_messages(result.errors) == [
        (48, "choice 'door' has 1 visible option when the true flags are {lamp}: a choice needs 2 or 3 visible options")
    ]


def test_end_and_nodes_behind_a_flag_that_is_never_set(tmp_path):
    body = (
        scene("intro", "-> secret if lamp", "-> path")
        + choice("path", "{ label: a, to: intro }", "{ label: b, to: intro }")
        + scene("secret", "-> END")
    )
    result = check_text(tmp_path, body, "lamp")
    assert lines_and_messages(result.errors) == [(7, "no path from start reaches END")]
    assert (28, "scene 'secret' is unreachable from start") in lines_and_messages(result.warnings)


def test_a_cycle_through_a_choice_is_allowed(tmp_path):
    body = scene("intro", "-> path") + choice("path", "{ label: a, to: intro }", "{ label: b, to: END }")
    result = check_text(tmp_path, body)
    assert result.findings == []
    assert result.stats.paths == 1


def test_empty_tap_options_are_reported(tmp_path):
    text = (SCORES / "valid.score.md").read_text(encoding="utf-8")
    start = text.index("tap_options:")
    end = text.index("debrief:")
    folder = tmp_path / "valid"
    folder.mkdir()
    (folder / "story.score.md").write_text(text[:start] + "tap_options: []\n" + text[end:], encoding="utf-8")
    from immerscore.score.validate import check_files

    result = check_files(folder / "story.score.md", SHARED_CAST, "valid")
    message = "talk 'bastien' has 0 tap options: a talk needs at least 2 tap options"
    assert lines_and_messages(result.errors) == [(125, message)]


def test_tap_options_are_counted_after_each_turn(tmp_path):
    text = (SCORES / "valid.score.md").read_text(encoding="utf-8")
    text = text.replace('  - { label: "Lui proposer de prévenir sa fille", intent: propose, if: "need_found" }\n', "")
    folder = tmp_path / "valid"
    folder.mkdir()
    (folder / "story.score.md").write_text(text, encoding="utf-8")
    from immerscore.score.validate import check_files

    result = check_files(folder / "story.score.md", SHARED_CAST, "valid")
    assert [item.message for item in result.errors] == [
        "talk 'bastien' has 1 visible tap option when the true flags are {need_found}: "
        "a talk needs 2 or 3 visible tap options"
    ]


def test_flag_usage_warnings_point_to_the_first_use(tmp_path):
    body = (
        scene("intro", "-> path")
        + choice("path", "{ label: a, to: one, set: [lamp] }", "{ label: b, to: one }")
        + scene("one", "-> END if bell", "-> END")
    )
    result = check_text(tmp_path, body, "lamp, bell, unused")
    assert lines_and_messages(result.warnings) == [
        (23, "flag 'lamp' is set but never read"),
        (32, "flag 'bell' is read but never set (it is always false)"),
    ]


def test_stats_numbers(tmp_path):
    body = (
        "\n## scene intro\n\n[AMBIENCE pluie]\n[MUSIC drone]\nun deux trois quatre cinq\n\n"
        "BASTIEN: six sept huit\n[PAUSE 1s]\n[SFX porte | wait, dur=2s]\n[SFX loin | at=+5s, dur=4s]\n\n-> path\n"
        + choice("path", "{ label: a, to: short }", "{ label: b, to: long }")
        + "\n## scene short\n\n[AMBIENCE pluie]\nun deux\n\n-> END\n"
        + "\n## scene long\n\n[AMBIENCE pluie]\nun deux trois quatre cinq six sept huit neuf dix\n\n-> END\n"
    )
    result = check_text(tmp_path, body)
    assert result.findings == []
    stats = result.stats
    assert stats.nodes == {"scene": 3, "choice": 1, "talk": 0}
    assert (stats.lines, stats.words, stats.talk_clips) == (4, 20, 0)
    assert stats.cues == {"AMBIENCE": 3, "MUSIC": 1, "SFX": 2, "SING": 0, "PAUSE": 1, "MOVE": 0, "STOP": 0}
    # intro: 2 s + 0.35 + 1.2 s + 0.35, pause 1 s, waiting SFX 2 s: cursor 6.9 s; the last SFX ends at 6.9 + 5 + 4.
    assert stats.scene_seconds["intro"] == pytest.approx(15.9)
    assert stats.scene_seconds["short"] == pytest.approx(0.8 + 0.35)
    assert stats.paths == 2
    assert stats.shortest == pytest.approx(15.9 + 1.15)
    assert stats.longest == pytest.approx(15.9 + 4.35)


def test_path_stats_stay_fast_on_a_dense_graph(tmp_path):
    """Many loops between choices: path enumeration stops at its budget instead of running for minutes."""
    import time

    hubs = 48
    name = ["intro", *(f"h{hub}" for hub in range(1, hubs))]
    body = ""
    for hub in range(hubs):
        targets = [(hub + step) % hubs for step in (1, 2, 3)]
        options = [f"{{ label: o{k}, to: e{target}-{hub} }}" for k, target in enumerate(targets)]
        body += scene(name[hub], f"-> c{hub}") + choice(f"c{hub}", *options)
        for k, target in enumerate(targets):
            exit_to = "END" if hub == hubs - 1 and k == 0 else name[target]
            body += scene(f"e{target}-{hub}", f"-> {exit_to}")
    started = time.perf_counter()
    result = check_text(tmp_path, body)
    assert time.perf_counter() - started < 3.0
    assert result.errors == []
    assert result.stats.paths_capped
    assert result.stats.messages()[3].endswith("distinct paths from start to END (counting stopped at its limit)")


def test_exploration_stops_at_10000_states(tmp_path):
    """14 independent yes/no choices give 2^14 sets of flags: more states than the limit."""
    count = 14
    body = ""
    for index in range(count):
        after = f"s{index + 1}" if index < count - 1 else "last"
        body += scene("intro" if index == 0 else f"s{index}", f"-> c{index}")
        body += choice(f"c{index}", f"{{ label: a, to: t{index}, set: [f{index}] }}", f"{{ label: b, to: t{index} }}")
        body += scene(f"t{index}", f"-> {after}")
    body += scene("last", "-> END if " + " || ".join(f"f{index}" for index in range(count)), "-> END")
    result = check_text(tmp_path, body, ", ".join(f"f{index}" for index in range(count)))
    assert result.errors == []
    assert lines_and_messages(result.warnings) == [
        (None, "reachable-state exploration stopped after 10000 states: some checks are incomplete")
    ]


def test_talk_outcomes_reachable_by_voice_only_count_as_reachable(tmp_path):
    """Every intent is tried at each turn, not only those of the tap options (PRD 11.11)."""
    text = (SCORES / "valid.score.md").read_text(encoding="utf-8")
    text = text.replace("  success: end-good\n", "  success: end-win\n")
    text = text.replace(
        '  - { label: "Lui proposer de prévenir sa fille", intent: propose, if: "need_found" }\n',
        '  - { label: "Insister", intent: order, if: "need_found" }\n',
    )
    text += "\n## scene end-win\n\n[AMBIENCE pluie | id=rain]\n\nBastien ouvre la vanne.\n\n-> END\n"
    folder = tmp_path / "valid"
    folder.mkdir()
    (folder / "story.score.md").write_text(text, encoding="utf-8")
    from immerscore.score.validate import check_files

    result = check_files(folder / "story.score.md", SHARED_CAST, "valid")
    assert result.findings == []
    assert result.stats.paths == 6


def test_a_broken_yaml_block_gives_one_error_not_a_cascade(tmp_path):
    """The talk below cannot be read: no 'no path to END' error and no unreachable warnings follow from it."""
    folder = tmp_path / "ep00-la-crue"
    folder.mkdir()
    text = (REFERENCE_STORY / "story.score.md").read_text(encoding="utf-8")
    (folder / "story.score.md").write_text(text.replace("max_turns: 3", "max_turns: [3"), encoding="utf-8")
    (folder / "cast.yaml").write_text((REFERENCE_STORY / "cast.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    from immerscore.score.validate import check_story

    result = check_story(folder)
    assert [item.message.split(":")[0] for item in result.errors] == ["talk 'bastien'"]
    assert all(item.file == "cast.yaml" for item in result.warnings)


# Constraints of spec/manifest.schema.json that check must enforce before a render --------------------------


def _valid_copy(tmp_path, *replacements: tuple[str, str], extra: str = ""):
    text = (SCORES / "valid.score.md").read_text(encoding="utf-8")
    for old, new in replacements:
        assert old in text, old
        text = text.replace(old, new)
    folder = tmp_path / "valid"
    folder.mkdir()
    (folder / "story.score.md").write_text(text + extra, encoding="utf-8")
    from immerscore.score.validate import check_files

    return check_files(folder / "story.score.md", SHARED_CAST, "valid")


@pytest.mark.parametrize("reply_id", ["R-1", "r-order", "r:order", "Order_1"])
def test_reply_ids_must_be_snake_case(tmp_path, reply_id):
    """The manifest schema requires snake_case reply ids, as for intent ids."""
    result = _valid_copy(
        tmp_path,
        ("reply: r_order\n", f'reply: "{reply_id}"\n'),
        ('  r_order: { text: "Non." }\n', f'  "{reply_id}": {{ text: "Non." }}\n'),
    )
    assert [item.message for item in result.errors] == [
        f"talk 'bastien': replies: invalid reply id '{reply_id}' (use snake_case)"
    ]


def test_a_numeric_reply_id_is_reported(tmp_path):
    result = _valid_copy(tmp_path, ("reply: r_order\n", "reply: 123\n"), ("  r_order:", "  123:"))
    message = "talk 'bastien': replies: invalid reply id '123' (use snake_case)"
    assert message in [item.message for item in result.errors]


def test_an_unreachable_choice_with_one_option_is_an_error(tmp_path):
    """The schema needs 2 options on every choice, reachable or not: render would fail at export."""
    body = scene("intro", "-> END") + scene("b", "-> c") + choice("c", "{ label: a, to: END }")
    result = check_text(tmp_path, body)
    assert [item.message for item in result.errors] == ["choice 'c' has 1 option: a choice needs at least 2 options"]


def test_an_unreachable_talk_with_one_tap_option_is_an_error(tmp_path):
    result = _valid_copy(
        tmp_path,
        ("-> path\n\n## choice path", "-> path if need_found\n-> END\n\n## choice path"),
        ('  - { label: "Lui demander ce qui se passe", intent: ask, if: "!need_found" }\n', ""),
        ('  - { label: "Lui proposer de prévenir sa fille", intent: propose, if: "need_found" }\n', ""),
    )
    assert [item.message for item in result.errors] == [
        "talk 'bastien' has 1 tap option: a talk needs at least 2 tap options"
    ]


def test_a_reachable_choice_with_one_option_gets_one_error(check_fixture):
    """The static count and the count in reachable states do not report the same node twice."""
    result = check_fixture("err-choice-too-few-options")
    assert len(result.errors) == 1


def test_a_scene_without_a_spoken_line_is_a_warning(tmp_path):
    """Its plain segment is silent: the blocking loudness evals of the render cannot pass (PRD 16.1)."""
    body = scene("intro", "-> b") + "\n## scene b\n\n[AMBIENCE vent]\n[PAUSE 1s]\n\n-> END\n"
    result = check_text(tmp_path, body)
    assert result.ok
    assert lines_and_messages(result.warnings) == [
        (
            18,
            "scene 'b' has no spoken line: its plain segment would be silent, "
            "and the blocking loudness evals of the render would fail",
        )
    ]
