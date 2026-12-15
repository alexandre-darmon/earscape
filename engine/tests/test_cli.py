"""Command line: every command of PRD 13.2 is registered; commands of later milestones exit with 2."""

from __future__ import annotations

import pytest

from immerscore.cli import build_parser, main

from .conftest import REFERENCE_STORY, SCORES

COMMANDS = ["doctor", "check", "graph", "cast", "render", "pick", "eval", "publish"]


def test_help_lists_every_command(capsys):
    with pytest.raises(SystemExit) as done:
        main(["--help"])
    assert done.value.code == 0
    out = capsys.readouterr().out
    for command in COMMANDS:
        assert command in out
    assert "--engine" in out


def test_options_of_later_commands_are_registered():
    parser = build_parser()
    args = parser.parse_args(
        [
            "render",
            "s",
            "--variant",
            "plain",
            "--only",
            "intro",
            "--takes",
            "3",
            "--cue-takes",
            "2",
            "--no-generate",
            "--prune",
            "--strict",
        ]
    )
    assert (args.variant, args.only, args.takes, args.cue_takes, args.no_generate, args.prune, args.strict) == (
        "plain",
        "intro",
        3,
        2,
        True,
        True,
        True,
    )
    args = parser.parse_args(["cast", "s", "BASTIEN", "--candidates", "4", "--line", "Bonjour"])
    assert (args.name, args.candidates, args.line) == ("BASTIEN", 4, "Bonjour")
    args = parser.parse_args(["pick", "s", "a3f9c2d17b0e4c55", "2"])
    assert (args.asset_key, args.take) == ("a3f9c2d17b0e4c55", 2)
    args = parser.parse_args(["eval", "s", "--audio", "--talk", "--endpoint", "http://x", "--golden", "g.jsonl"])
    assert (args.audio, args.talk, args.endpoint, args.golden) == (True, True, "http://x", "g.jsonl")
    assert parser.parse_args(["--engine", "fake", "publish", "s"]).engine == "fake"


@pytest.mark.parametrize(
    "argv, message",
    [
        (["eval", "s", "--talk"], "story folder not found"),
        (["eval", "s", "--audio", "--talk"], "give --audio or --talk, not both"),
    ],
)
def test_eval_talk_usage_errors_exit_with_2(capsys, argv, message):
    assert main(argv) == 2
    assert message in capsys.readouterr().err


def test_render_needs_a_story_folder(capsys, tmp_path):
    assert main(["render", str(tmp_path / "missing")]) == 2
    assert "story folder not found" in capsys.readouterr().err
    assert main(["--engine", "fake", "render", str(tmp_path), "--takes", "0"]) == 2
    assert "at least 1" in capsys.readouterr().err


def test_engine_option_and_environment(monkeypatch, capsys):
    monkeypatch.setenv("IMMERSCORE_ENGINE", "voxtral")
    assert main(["check", str(REFERENCE_STORY)]) == 2
    assert "must be one of: fake" in capsys.readouterr().err
    monkeypatch.setenv("IMMERSCORE_ENGINE", "fake")
    assert main(["check", str(REFERENCE_STORY)]) == 0


def test_check_prints_findings_then_stats(capsys):
    assert main(["check", str(REFERENCE_STORY)]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("cast.yaml:8: warning: cast NARRATOR: voice is still TODO")
    assert "story.score.md: info: 9 nodes (7 scene, 1 choice, 1 talk)" in out
    assert out[-1] == "check: 0 errors, 3 warnings"


def test_check_exits_1_on_error(tmp_path, capsys):
    folder = tmp_path / "err-unknown-cast"
    folder.mkdir()
    (folder / "story.score.md").write_text((SCORES / "err-unknown-cast.score.md").read_text(encoding="utf-8"))
    (folder / "cast.yaml").write_text('NARRATOR: { display: "N", engine: voxtral, voice: fr_female }\n')
    assert main(["check", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "story.score.md:13: error: unknown cast name 'BASTEIN'" in out
    assert "check: 1 error, 1 warning" in out


def test_check_missing_folder(capsys):
    assert main(["check", "does/not/exist"]) == 2
    assert "story folder not found" in capsys.readouterr().err


def test_graph_formats(tmp_path, capsys):
    assert main(["graph", str(REFERENCE_STORY)]) == 0
    assert capsys.readouterr().out.startswith("flowchart TD\n")
    assert main(["graph", str(REFERENCE_STORY), "--format", "dot"]) == 0
    dot = capsys.readouterr().out
    assert dot.startswith('digraph "ep00-la-crue" {') and '"path" -> "bridge" [label="Le vieux pont de bois"];' in dot
    out = tmp_path / "graphs" / "story.md"
    assert main(["graph", str(REFERENCE_STORY), "--out", str(out)]) == 0
    assert f"wrote {out}" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8").startswith("# Branch graph: La crue (ep00-la-crue)\n\n```mermaid\n")


def test_no_command_prints_help(capsys):
    assert main([]) == 2
    assert "usage: immerscore" in capsys.readouterr().out


def test_check_json_shape_and_exit_code(tmp_path, capsys):
    import json

    folder = tmp_path / "err-unknown-cast"
    folder.mkdir()
    (folder / "story.score.md").write_text((SCORES / "err-unknown-cast.score.md").read_text(encoding="utf-8"))
    (folder / "cast.yaml").write_text('NARRATOR: { display: "N", engine: voxtral, voice: fr_female }\n')
    assert main(["check", str(folder), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"ok", "counts", "findings", "stats", "story", "graph"}
    assert data["ok"] is False and data["counts"] == {"error": 1, "warning": 1}
    assert data["findings"][1] == {
        "file": "story.score.md",
        "line": 13,
        "level": "error",
        "message": "unknown cast name 'BASTEIN'",
    }
    assert data["stats"]["nodes"] == {"scene": 1, "choice": 0, "talk": 0}
    assert data["graph"]["start"] == "intro"
    assert data["graph"]["nodes"] == {"intro": {"type": "scene", "line": 11}}
    assert data["graph"]["edges"] == [
        {"source": "intro", "target": "END", "kind": "transition", "label": None, "line": 15}
    ]
    assert data["story"]["nodes"]["intro"]["items"][0]["who"] == "BASTEIN"


def test_check_and_doctor_survive_a_broken_engines_file(tmp_path, capsys):
    (tmp_path / "engines.yaml").write_text("tts: [voxtral, fake\n", encoding="utf-8")
    story = tmp_path / "ep00-la-crue"
    story.mkdir()
    for name in ("story.score.md", "cast.yaml"):
        (story / name).write_text((REFERENCE_STORY / name).read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["check", str(story)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "check: 0 errors, 3 warnings"

    from immerscore import doctor

    items = doctor.run(tmp_path)
    broken = [item for item in items if item.name == "engines.yaml"]
    assert broken and broken[0].status == "WARN" and "cannot read it" in broken[0].detail


def test_doctor_survives_odd_values_in_engines_file(tmp_path):
    from immerscore import doctor

    (tmp_path / "engines.yaml").write_text("spatial: { sofa: 123 }\ntts: voxtral\nstt_eval: [x]\n", encoding="utf-8")
    items = doctor.run(tmp_path)
    assert {item.status for item in items} <= {"OK", "MISSING", "WARN", "INFO"}
    assert any(item.name == "SOFA file" for item in items)


def test_mermaid_labels_are_escaped():
    from immerscore.score import graph

    text = graph._mermaid_text('Le "pont" #1 & <b> | `x`\nfin')
    assert text == "Le #quot;pont#quot; #35;1 #amp; #lt;b#gt; #124; #96;x#96; fin"


def test_mermaid_output_has_one_statement_per_line(tmp_path, capsys):
    """Every line is a node, an edge or a style statement, so GitHub renders the diagram (checked with mermaid 11)."""
    import re

    text = (SCORES / "valid.score.md").read_text(encoding="utf-8")
    text = text.replace('label: "Le vieux pont"', 'label: "Le `vieux` pont #1\\n(à gauche)"')
    folder = tmp_path / "valid"
    folder.mkdir()
    (folder / "story.score.md").write_text(text, encoding="utf-8")
    (folder / "cast.yaml").write_text((SCORES.parent / "cast.yaml").read_text(encoding="utf-8"), encoding="utf-8")
    assert main(["graph", str(folder)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "flowchart TD"
    node = r'    n_\w+(\["[^"`\n]*"\]|\{"[^"`\n]*"\}|\(\["[^"`\n]*"\]\)|\(\("END"\)\))'
    edge = r'    n_\w+ -->(\|"[^"`\n]*"\|)? n_\w+'
    style = r"    (classDef start stroke-width:3px|class n_\w+ start)"
    for line in lines[1:]:
        assert re.fullmatch(f"{node}|{edge}|{style}", line), line
    assert '    n_path -->|"Le #96;vieux#96; pont #35;1 (à gauche)"| n_bridge' in lines
