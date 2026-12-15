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


def test_fetch_assets_explains_there_is_nothing_to_download(capsys):
    assert main(["doctor", "--fetch-assets"]) == 0
    assert "No HRTF dataset is chosen yet" in capsys.readouterr().out


def test_ram_rule_uses_twenty_percent():
    assert doctor.MIN_FREE_RAM == 0.20
