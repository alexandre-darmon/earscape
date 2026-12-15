"""Shared paths and helpers for the engine tests."""

from __future__ import annotations

from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
REPO = TESTS.parents[1]
SPEC = REPO / "spec"
FIXTURES = TESTS / "fixtures"
SCORES = FIXTURES / "scores"
CASTS = FIXTURES / "casts"
SHARED_CAST = FIXTURES / "cast.yaml"
REFERENCE_STORY = REPO / "stories" / "ep00-la-crue"


@pytest.fixture
def check_fixture():
    """Validate a fixture partition with the shared cast (or another cast file)."""
    from immerscore.score.validate import check_files

    def run(name: str, cast: Path = SHARED_CAST):
        return check_files(SCORES / f"{name}.score.md", cast)

    return run
