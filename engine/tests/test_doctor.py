"""`immerscore doctor` reports every item and never fails on a missing optional one."""

from __future__ import annotations

from immerscore import doctor
from immerscore.cli import main

from .conftest import REPO


def test_doctor_reports_every_item():
    items = doctor.run(REPO)
    names = [item.name for item in items]
    for expected in ("python", "uv", "repository", "base dependencies", "RAM", "SOFA file", "API keys"):
        assert expected in names
    assert any(name.startswith("extra ") for name in names)
    assert any(name.startswith("model ") for name in names)
    assert any(name == "engines tts" for name in names)
    assert all(item.status in ("OK", "MISSING", "WARN", "INFO") for item in items)


def test_missing_optional_items_do_not_fail(capsys):
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "extra mlx_audio" in out and out.strip().splitlines()[-1].startswith("doctor:")


def test_engine_listing_never_shows_file_as_the_engine_of_a_kind():
    config = {"sing": ["soulx", "file", "fake"], "translate": {"engine": "ollama", "model": "TODO"}}
    items = {item.name: item for item in doctor._engine_order(config, None)}
    assert items["engines sing"].detail.startswith("uses fake;")
    assert "file (only for cues with file=)" in items["engines sing"].detail
    only_file = {item.name: item for item in doctor._engine_order({"sing": ["file"]}, None)}
    assert only_file["engines sing"].status == "MISSING" and "uses nothing" in only_file["engines sing"].detail
    assert (
        items["engines translate"].status == "INFO" and "translate.model is TODO" in items["engines translate"].detail
    )
    forced = {item.name: item for item in doctor._engine_order(config, "fake")}
    assert "not used" in forced["engines translate"].detail


def test_library_engine_is_listed_with_its_reason(tmp_path):
    items = {
        item.name: item for item in doctor._engine_order({"sfx": ["library", "fake"], "library": {}}, None, tmp_path)
    }
    assert "library (library.path is not set" in items["engines sfx"].detail


def test_ram_rule_uses_twenty_percent():
    assert doctor.MIN_FREE_RAM == 0.20
