"""`immerscore pick <story> <asset-key> <take>`: pin a take in the lock (PRD 13.2, 13.3)."""

from __future__ import annotations

import json

import pytest

from immerscore.cli import main
from immerscore.generate import generate_assets
from immerscore.lock import Lock

from .generation_helpers import fake_plan, write_story


@pytest.fixture
def rendered(tmp_path, monkeypatch):
    """The mini story generated with the fake engine (2 takes per line)."""
    monkeypatch.delenv("IMMERSCORE_ENGINE", raising=False)
    folder = write_story(tmp_path)
    plan, registry, lock = fake_plan(folder)
    generate_assets(plan, root=tmp_path, registry=registry, lock=lock)
    return folder, plan, lock


def test_pick_pins_a_take_in_the_fake_lock(rendered, capsys):
    folder, plan, lock = rendered
    asset = plan.asset("rich", "intro:2")
    assert lock.entry(asset.key)["take"] == 1
    assert main(["--engine", "fake", "pick", str(folder), asset.key, "2"]) == 0
    out = capsys.readouterr().out
    assert f"wrote {lock.path}: {asset.key} (intro:2) uses take 2, chosen_by owner" in out
    assert "pick: take 2 scores: cer 0.0, duration_ratio 1.0" in out
    entry = json.loads(lock.path.read_text(encoding="utf-8"))["assets"][asset.key]
    assert (entry["chosen_by"], entry["take"], entry["engine"], entry["ref"]) == ("owner", 2, "fake", "intro:2")
    meta_seed = json.loads((lock.path.parents[1] / "line" / asset.key / "meta.json").read_text())["takes"]["2"]["seed"]
    assert entry["seed"] == meta_seed
    assert not (folder / "score.lock.json").exists()
    # A later generation keeps the owner's choice.
    plan, registry, lock = fake_plan(folder)
    generate_assets(plan, root=folder.parents[1], registry=registry, lock=lock)
    assert Lock.load(lock.path).entry(asset.key)["take"] == 2


def test_pick_without_forced_engine_writes_the_story_lock(rendered, capsys):
    folder, plan, _ = rendered
    key = plan.asset("rich", "intro:cue:1").key
    assert main(["pick", str(folder), key, "1"]) == 0
    lock = Lock.load(folder / "score.lock.json")
    assert lock.entry(key)["chosen_by"] == "owner" and lock.entry(key)["kind"] == "ambience"
    assert lock.entry(key)["scores"] is None
    assert "wrote" in capsys.readouterr().out


@pytest.mark.parametrize(
    "key, take, code, message",
    [
        ("XYZ", "1", 2, "invalid asset key 'XYZ'"),
        ("0123456789abcdef", "1", 1, "unknown asset key 0123456789abcdef"),
        (None, "0", 2, "invalid take 0"),
        (None, "3", 1, "has no take 3 (takes in the cache: 1, 2)"),
    ],
)
def test_pick_validates_key_and_take(rendered, capsys, key, take, code, message):
    folder, plan, _ = rendered
    key = key or plan.asset("rich", "intro:2").key
    assert main(["--engine", "fake", "pick", str(folder), key, take]) == code
    assert message in capsys.readouterr().err


def test_pick_on_a_key_only_in_the_lock(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("IMMERSCORE_ENGINE", raising=False)
    folder = write_story(tmp_path)
    lock = Lock(folder / "score.lock.json")
    lock.set_auto("0123456789abcdef", {"kind": "line", "ref": "intro:1", "take": 1})
    lock.save()
    assert main(["pick", str(folder), "0123456789abcdef", "1"]) == 1
    assert "not in the cache: run immerscore render" in capsys.readouterr().err


def test_the_review_page_command_runs_through_uv():
    """After `uv sync --project engine`, immerscore is only reachable through `uv run` (README, docs/setup.md)."""
    from immerscore.export.review import pick_command

    assert pick_command("stories/ep00-la-crue", "0123456789abcdef", 2) == (
        "uv run --project engine immerscore pick stories/ep00-la-crue 0123456789abcdef 2"
    )
    assert pick_command("my story", "0123456789abcdef", 1, "fake") == (
        "uv run --project engine immerscore --engine fake pick 'my story' 0123456789abcdef 1"
    )
