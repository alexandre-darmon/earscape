"""The reference story is the main fixture (PRD 18.2, M1 acceptance)."""

from __future__ import annotations

import json
import subprocess
import sys
import time

from immerscore.score import graph
from immerscore.score.validate import check_story

from .conftest import REFERENCE_STORY, REPO


def test_reference_story_has_no_error():
    result = check_story(REFERENCE_STORY)
    assert result.errors == []
    # The only warnings expected until casting (O2): voices still set to TODO.
    assert {item.file for item in result.warnings} <= {"cast.yaml"}
    assert all("voice is still TODO" in item.message for item in result.warnings)


def test_reference_story_stats():
    stats = check_story(REFERENCE_STORY).stats
    assert stats.nodes == {"scene": 7, "choice": 1, "talk": 1}
    assert stats.paths == 6
    assert stats.cues["AMBIENCE"] == 7 and stats.cues["SING"] == 1 and stats.cues["STOP"] == 4
    assert 90 < stats.shortest <= stats.longest < 300


def test_check_cli_under_one_second_and_json():
    command = [sys.executable, "-m", "immerscore", "check", str(REFERENCE_STORY), "--json"]
    start = time.perf_counter()
    done = subprocess.run(command, capture_output=True, text=True, cwd=REPO, timeout=30)
    elapsed = time.perf_counter() - start
    assert done.returncode == 0, done.stderr
    assert elapsed < 1.0, f"check took {elapsed:.2f} s"
    data = json.loads(done.stdout)
    assert data["ok"] is True and data["counts"]["error"] == 0
    assert data["story"]["front"]["start"] == "intro"
    assert data["story"]["nodes"]["bastien"]["intents"][4]["else"] == "generic_proposal"
    assert {"source": "path", "target": "bridge", "kind": "option", "label": "Le vieux pont de bois", "line": 54} in (
        data["graph"]["edges"]
    )


def test_check_does_not_import_audio_libraries():
    code = (
        "import sys; from pathlib import Path; from immerscore.cli import main; "
        f"main(['check', {str(REFERENCE_STORY)!r}]); "
        "print(sorted(m for m in ('numpy', 'scipy', 'pedalboard', 'soundfile', 'h5py') if m in sys.modules))"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=REPO, timeout=30)
    assert done.stdout.strip().splitlines()[-1] == "[]"


def test_committed_graph_matches_the_story():
    from immerscore.score.parser import load_story

    story, _ = load_story(REFERENCE_STORY)
    committed = (REPO / "docs" / "graphs" / "ep00-la-crue.md").read_text(encoding="utf-8")
    assert committed == graph.to_markdown(story)
    assert "```mermaid\nflowchart TD\n" in committed
    assert 'n_bastien -->|"success"| n_end_success' in committed
