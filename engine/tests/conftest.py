"""Shared paths and helpers for the engine tests.

Two renders are made once per test session, with the fake engine, and shared:

- `reference_render`: the reference story (both variants, 2 takes per line, as CI does);
- `mini_render`: a small story with an ambience, two lines and a talk scene (1 take per line).

Tests read them and never write into them: a test that changes files works on `reference_copy` or
`mini_copy`, a fresh copy of the whole root (story, cache and dist/). This keeps the suite fast: a full
render of the reference story takes about half a minute.
"""

from __future__ import annotations

import contextlib
import io
import shutil
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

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


@dataclass
class ReferenceRender:
    """The reference story rendered once with `render_story(folder, RenderOptions(forced="fake"))`."""

    root: Path  # repository root: engines.yaml, stories/, .cache/, dist/
    folder: Path  # stories/ep00-la-crue
    out: Path  # dist/ep00-la-crue
    story: Any  # score.model.Story
    result: Any  # render.RenderResult
    said: list[str]  # every line the render printed
    mix: Any  # mix.StoryMix that the render encoded and evaluated
    mix_seconds: float  # time spent in mix_story
    story_files: list[Path]  # files of the story folder before the render (relative)


@pytest.fixture(scope="session")
def reference_render(tmp_path_factory) -> ReferenceRender:
    """Render the reference story once for the whole session. Read only: use `reference_copy` to change it."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    import immerscore.mix as mix_module
    from immerscore.render import RenderOptions, render_story
    from immerscore.score.parser import load_story

    root = tmp_path_factory.mktemp("reference-render")
    shutil.copy(REPO / "engines.yaml", root / "engines.yaml")
    folder = root / "stories" / "ep00-la-crue"
    shutil.copytree(REFERENCE_STORY, folder)
    story_files = sorted(path.relative_to(folder) for path in folder.rglob("*"))
    kept: dict[str, Any] = {}
    real_mix_story = mix_module.mix_story

    def keep_mix(*args: Any, **kwargs: Any) -> Any:
        """The render's own mix_story call, unchanged; its result is kept for the mix tests."""
        started = perf_counter()
        kept["mix"] = real_mix_story(*args, **kwargs)
        kept["seconds"] = perf_counter() - started
        return kept["mix"]

    said: list[str] = []
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("IMMERSCORE_ENGINE", raising=False)
        patch.setattr(mix_module, "mix_story", keep_mix)
        result = render_story(folder, RenderOptions(forced="fake"), say=said.append)
    story, _ = load_story(folder)
    return ReferenceRender(
        root=root,
        folder=folder,
        out=root / "dist" / "ep00-la-crue",
        story=story,
        result=result,
        said=said,
        mix=kept["mix"],
        mix_seconds=kept["seconds"],
        story_files=story_files,
    )


@pytest.fixture
def reference_copy(reference_render, tmp_path) -> Path:
    """A copy of the rendered reference root (story, cache, dist/) that a test may change. Returns the root."""
    root = tmp_path / "root"
    shutil.copytree(reference_render.root, root, symlinks=True)
    return root


MINI_BODY = """[AMBIENCE pluie fine | en="light rain"]

Il pleut sur Vaulx.

BASTIEN: Rentre chez toi."""


def mini_story(root: Path) -> Path:
    """A scene with an ambience, then a talk node with its clips, then two endings. Returns the story folder."""
    from .generation_helpers import write_story
    from .mix_helpers import CAST, score

    return write_story(root, score(MINI_BODY, "talk"), CAST)


def mini_files(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


@dataclass
class MiniRender:
    """The small story rendered once with `immerscore --engine fake render <story> --takes 1`."""

    root: Path
    folder: Path
    out: Path
    story_files: dict[str, bytes]  # files of the story folder before the render
    exit_code: int
    printed: str  # what the command printed


@pytest.fixture(scope="session")
def mini_render(tmp_path_factory) -> MiniRender:
    """Render the small story once for the whole session. Read only: use `mini_copy` to change it."""
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg is not installed")
    from immerscore.cli import main

    root = tmp_path_factory.mktemp("mini-render")
    folder = mini_story(root)
    before = mini_files(folder)
    printed = io.StringIO()
    with contextlib.redirect_stdout(printed):
        code = main(["--engine", "fake", "render", str(folder), "--takes", "1"])
    return MiniRender(root, folder, root / "dist" / "mini", before, code, printed.getvalue())


@pytest.fixture
def mini_copy(mini_render, tmp_path) -> Path:
    """A copy of the rendered small story root that a test may change. Returns the root."""
    root = tmp_path / "mini-root"
    shutil.copytree(mini_render.root, root, symlinks=True)
    return root
