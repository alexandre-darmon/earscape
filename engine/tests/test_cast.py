"""`immerscore cast <story> <NAME>`: the same line in several voices (PRD 13.2, use case A2)."""

from __future__ import annotations

import json

import numpy as np
import pytest
import soundfile

from immerscore.audio.io import SR
from immerscore.cli import main
from immerscore.generate import DEFAULT_CAST_LINE, CastError, cast_voices, first_line_of
from immerscore.score.parser import load_story

from .generation_helpers import MINI_CAST, DummyEngine, TestRegistry, copy_reference, write_story


@pytest.fixture(autouse=True)
def no_forced_engine(monkeypatch):
    monkeypatch.delenv("IMMERSCORE_ENGINE", raising=False)


def test_cast_with_the_fake_engine(tmp_path, capsys):
    folder = copy_reference(tmp_path)
    assert main(["--engine", "fake", "cast", str(folder), "BASTIEN", "--candidates", "3"]) == 0
    out = capsys.readouterr().out
    casting = tmp_path / ".cache" / "immerscore" / "casting" / "ep00-la-crue" / "BASTIEN"
    index = json.loads((casting / "casting.json").read_text(encoding="utf-8"))
    line = "Je sais pourquoi tu viens. La réponse est non. La vanne reste fermée."
    assert (index["name"], index["engine"], index["text"]) == ("BASTIEN", "fake", line)
    assert [item["voice"] for item in index["candidates"]] == ["fake-1", "fake-2", "fake-3"]
    first = index["candidates"][0]
    assert (first["engine"], first["text"], first["file"]) == ("fake", line, "fake-1.wav")
    assert first["duration"] == pytest.approx(len(line) / 14, abs=1e-3)
    info = soundfile.info(str(casting / "fake-1.wav"))
    assert (info.samplerate, info.subtype) == (SR, "FLOAT")
    assert f'cast BASTIEN: 3 candidates with fake, line: "{line}"' in out
    assert "fake-1.wav (voice fake-1" in out and "casting.json" in out
    assert "review.html" in out and "Casting section" in out
    one = soundfile.read(str(casting / "fake-1.wav"))[0]
    two = soundfile.read(str(casting / "fake-2.wav"))[0]
    assert not np.array_equal(one, two)
    # A second run with the same line reuses the files.
    assert main(["--engine", "fake", "cast", str(folder), "BASTIEN", "--candidates", "3"]) == 0
    assert capsys.readouterr().out.count("cached ") == 3


def test_cast_line_option_and_candidate_limit(tmp_path, capsys):
    folder = copy_reference(tmp_path)
    assert main(["--engine", "fake", "cast", str(folder), "JOUBERT", "--candidates", "9", "--line", "Bonsoir."]) == 0
    index = json.loads(
        (tmp_path / ".cache/immerscore/casting/ep00-la-crue/JOUBERT/casting.json").read_text(encoding="utf-8")
    )
    assert index["text"] == "Bonsoir." and len(index["candidates"]) == 4  # the fake engine has 4 voices
    assert index["style"] == "vieille femme, voix douce et inquiète"


def test_default_lines():
    from .conftest import REFERENCE_STORY

    story, _ = load_story(REFERENCE_STORY)
    assert first_line_of(story, "NARRATOR").startswith("Il pleut depuis trois jours sur Vaulx.")
    assert first_line_of(story, "JOUBERT").startswith("La petite Lise est passée")
    assert first_line_of(story, "NOBODY") is None


def test_a_character_without_lines_gets_the_fixed_sentence(tmp_path):
    cast = copy_reference(tmp_path) / "cast.yaml"
    cast.write_text(
        cast.read_text(encoding="utf-8") + '\nLISE:\n  display: "Lise"\n  engine: voxtral\n  voice: "TODO"\n'
    )
    story, _ = load_story(cast.parent)
    from immerscore.engines.base import EngineRegistry

    result = cast_voices(story, tmp_path, EngineRegistry.from_root(tmp_path, "fake"), "LISE", 1)
    assert result.text == DEFAULT_CAST_LINE and len(result.candidates) == 1


def test_cast_errors(tmp_path, capsys):
    folder = copy_reference(tmp_path)
    assert main(["--engine", "fake", "cast", str(folder), "NOBODY"]) == 1
    assert "'NOBODY' is not in cast.yaml (cast names: BASTIEN, JOUBERT, NARRATOR)" in capsys.readouterr().err
    assert main(["--engine", "fake", "cast", str(folder), "BASTIEN", "--candidates", "0"]) == 1
    assert "--candidates must be at least 1" in capsys.readouterr().err
    # Without the fake engine, voxtral needs mlx-audio, which CI does not have.
    assert main(["cast", str(folder), "BASTIEN"]) == 1
    assert "engine 'voxtral' is unavailable" in capsys.readouterr().err


def test_cast_with_reference_recordings(tmp_path):
    cast = 'NARRATOR:\n  display: "N"\n  engine: clone\n  reference: voices/a.wav\n'
    folder = write_story(tmp_path, cast=cast)
    voices = folder / "assets" / "voices"
    voices.mkdir()
    for name in ("a.wav", "b.flac", "notes.txt"):
        (voices / name).write_bytes(b"x")
    clone = DummyEngine("clone", "tts", loads_model=False)
    clone.needs_reference = True
    story, _ = load_story(folder)
    result = cast_voices(story, tmp_path, TestRegistry({}, {"clone": clone}), "NARRATOR", 4)
    assert [item.voice for item in result.candidates] == ["a", "b"]
    assert [request.reference for request, _ in clone.calls] == [str(voices / "a.wav"), str(voices / "b.flac")]
    assert all(request.voice is None for request, _ in clone.calls)
    empty = write_story(tmp_path / "other", cast=cast)
    with pytest.raises(CastError, match="no recordings in assets/voices/"):
        cast_voices(load_story(empty)[0], tmp_path / "other", TestRegistry({}, {"clone": clone}), "NARRATOR")


def _review_data(page: str) -> dict:
    marker = '<script type="application/json" id="review-data">'
    start = page.index(marker) + len(marker)
    return json.loads(page[start : page.index("</script>", start)])


@pytest.mark.skipif(__import__("shutil").which("ffmpeg") is None, reason="ffmpeg is not installed")
def test_cast_adds_its_candidates_to_the_review_page_without_a_render(tmp_path, capsys):
    """PRD 13.2: cast adds the candidates to review.html. A render stops while voices are TODO, so cast must."""
    folder = copy_reference(tmp_path)
    assert main(["--engine", "fake", "cast", str(folder), "BASTIEN", "--candidates", "2"]) == 0
    out = capsys.readouterr().out
    page_path = tmp_path / "dist" / "ep00-la-crue" / "review.html"
    assert "wrote " in out and "review.html" in out
    page = page_path.read_text(encoding="utf-8")
    data = _review_data(page)
    group = next(group for group in data["casting"] if group["name"] == "BASTIEN")
    assert [item["voice"] for item in group["candidates"]] == ["fake-1", "fake-2"]
    assert all((page_path.parent / item["src"]).is_file() for item in group["candidates"])
    assert "not rendered yet" in page and 'Blocking evals: <span class="badge fail">' not in page

    from .conftest import REFERENCE_STORY

    assert _files(folder) == _files(REFERENCE_STORY), "a fake cast writes nothing in the story folder"

    # After a render, a new casting keeps what the render wrote and adds its character (small story: fast).
    mini = write_story(tmp_path / "mini", cast=MINI_CAST.replace("engine: dummy", "engine: fake"))
    before = _files(mini)
    assert main(["--engine", "fake", "render", str(mini), "--variant", "plain", "--takes", "1"]) == 0
    capsys.readouterr()
    mini_page = tmp_path / "mini" / "dist" / "mini" / "review.html"
    rendered = _review_data(mini_page.read_text(encoding="utf-8"))
    assert rendered["nodes"] and rendered["evals"]["rows"]
    assert main(["--engine", "fake", "cast", str(mini), "BASTIEN", "--candidates", "1"]) == 0
    data = _review_data(mini_page.read_text(encoding="utf-8"))
    assert data["nodes"] == rendered["nodes"] and data["evals"] == rendered["evals"]
    assert [group["name"] for group in data["casting"]] == ["BASTIEN"]
    assert _files(mini) == before, "a fake render or cast writes nothing in the story folder"


def _files(root):
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file())


def test_a_model_that_fails_to_load_is_a_cast_error_and_is_unloaded(tmp_path):
    folder = write_story(tmp_path, cast='NARRATOR:\n  display: "N"\n  engine: dummy\n  voice: v1\n')
    dummy = DummyEngine("dummy", "tts", fail_load=True)
    story, _ = load_story(folder)
    with pytest.raises(CastError, match="engine 'dummy' failed to load: cannot load the test model"):
        cast_voices(story, tmp_path, TestRegistry({}, {"dummy": dummy}), "NARRATOR", 2, ram_probe=lambda: (100, 90))
    assert dummy.unloaded == 1
