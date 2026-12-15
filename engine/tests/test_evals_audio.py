"""Audio evals that need an engine (PRD 16.1): mix intelligibility, speaker consistency, and the skipped
rows they give when nothing can measure them. Also `immerscore eval <story> --audio` on the last render.

Mix intelligibility and speaker consistency run on a small story mixed once per module with the fake
engine; the transcription and embedding engines are test doubles.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from immerscore.cli import main
from immerscore.engines.base import EngineRegistry
from immerscore.evals import report as report_module
from immerscore.evals import speaker
from immerscore.evals.intelligibility import MAX_MIX_CER_GAP_POINTS, segment_script
from immerscore.evals.report import (
    AUDIO_EVALS,
    AudioEval,
    EvalContext,
    EvalItem,
    EvalSkipped,
    SegmentAudio,
    run_audio_evals,
)
from immerscore.evals.transcripts import SegmentTranscriber, file_sha256
from immerscore.mix import mix_story
from immerscore.score.model import Scene

from .conftest import mini_story
from .generation_helpers import DummyStt, TestRegistry
from .mix_helpers import render

BODY = "[AMBIENCE pluie fine | en=rain]\n\nIl pleut sur Vaulx.\n\nBASTIEN: Rentre chez toi.\n\nTu attends."
STT_CONFIG = {"stt_eval": {"engine": "dummystt"}}


@pytest.fixture(scope="module")
def mixed(tmp_path_factory):
    """A small story generated with the fake engine and mixed in both variants."""
    rendered = render(tmp_path_factory.mktemp("mixed"), BODY)
    mix = mix_story(rendered.story, rendered.plan, rendered.lock, cache=rendered.cache)
    return rendered, mix


def context_for(mixed, transcriber=None, engines=None) -> EvalContext:
    rendered, mix = mixed
    return EvalContext(
        rendered.story,
        rendered.plan,
        rendered.lock,
        rendered.cache,
        mix=mix,
        mixer=mix.mixer,
        transcriber=transcriber,
        engines=engines,
    )


def transcriber_for(root: Path, stt, **options) -> SegmentTranscriber:
    return SegmentTranscriber(TestRegistry(STT_CONFIG, {"dummystt": stt}), root, "fr", **options)


def spec(eval_id: str) -> AudioEval:
    return next(row for row in AUDIO_EVALS if row.id == eval_id)


def run(context: EvalContext, *eval_ids: str):
    return run_audio_evals(context, [spec(eval_id) for eval_id in eval_ids])


class RecordingStt(DummyStt):
    """A DummyStt that keeps the references it was given."""

    def __init__(self, answers=None):
        super().__init__(answers)
        self.references: list[str] = []

    def transcribe(self, audio, lang, reference=None):
        self.references.append(reference)
        return super().transcribe(audio, lang, reference)


class ModelStt(DummyStt):
    """A DummyStt with a model to load: goes through the RAM guard, can fail to load, counts unloads."""

    loads_model = True

    def __init__(self, fail_load: bool = False):
        super().__init__()
        self.fail_load = fail_load
        self.loads = 0
        self.unloads = 0

    def load(self):
        self.loads += 1
        if self.fail_load:
            raise RuntimeError("weights not found")

    def unload(self):
        self.unloads += 1


# Mix intelligibility


def test_registry_has_mix_intelligibility_blocking_and_speaker_consistency_as_a_warning():
    assert spec("mix_intelligibility").blocking is True and spec("mix_intelligibility").unit == "points"
    assert spec("speaker_consistency").blocking is False


def test_mix_intelligibility_transcribes_each_segment_against_its_own_script(mixed, tmp_path):
    rendered, _ = mixed
    stt = RecordingStt()
    report = run(context_for(mixed, transcriber_for(tmp_path, stt)), "mix_intelligibility")
    row = report.rows[0]
    assert row.status == "pass" and report.passed and report.verdict() == "pass"
    assert [(item.what, item.value, item.passed) for item in row.items] == [("s", 0.0, True)]
    assert row.items[0].detail == "plain CER 0.0%, rich CER 0.0%"
    scene = rendered.story.nodes["s"]
    plain, rich = segment_script(rendered.plan, scene, "plain"), segment_script(rendered.plan, scene, "rich")
    assert stt.references == [plain, rich]
    assert "Rentre chez toi." in rich and "Tu attends." in rich


def test_mix_intelligibility_fails_when_the_rich_mix_is_harder_to_understand(mixed, tmp_path):
    stt = DummyStt([None, "il pleut sur vaux rentre chez moi tu tends"])  # plain: the script; rich: misheard
    report = run(context_for(mixed, transcriber_for(tmp_path, stt)), "mix_intelligibility")
    row = report.rows[0]
    assert row.status == "fail" and row.items[0].value > MAX_MIX_CER_GAP_POINTS
    assert row.items[0].detail.startswith("plain CER 0.0%, rich CER ")
    assert [failure.id for failure in report.blocking_failures] == ["mix_intelligibility"]
    assert report.verdict() == "FAIL (mix_intelligibility)" and not report.passed


def test_segment_transcripts_are_cached_by_audio_content(mixed, tmp_path):
    first = transcriber_for(tmp_path, DummyStt())
    assert run(context_for(mixed, first), "mix_intelligibility").passed
    assert first.stats["transcribed"] == 2 and first.stats["cached"] == 0
    files = sorted((tmp_path / ".cache" / "immerscore" / "transcripts").glob("*.json"))
    assert len(files) == 2
    saved = json.loads(files[0].read_text(encoding="utf-8"))
    assert saved["schema"] == "earscape.transcript/1" and saved["stt"] == "dummystt:dummystt-model"
    assert saved["lang"] == "fr" and saved["text"]

    again_stt = DummyStt(["rien", "rien"])  # would fail the row if it were asked
    again = transcriber_for(tmp_path, again_stt)
    report = run(context_for(mixed, again), "mix_intelligibility")
    assert report.passed and again_stt.calls == 0
    assert again.stats["transcribed"] == 0 and again.stats["cached"] == 2
    assert report.transcription == again.stats


def test_the_cache_key_of_a_published_segment_is_its_file(tmp_path):
    transcriber = transcriber_for(tmp_path, DummyStt())
    path = tmp_path / "segment.m4a"
    path.write_bytes(b"encoded bytes")
    samples = np.zeros((10, 2), dtype=np.float32)
    published = SegmentAudio("s", "rich", samples, None, path)
    assert transcriber.audio_hash(published) == file_sha256(path)
    unpublished = SegmentAudio("s", "rich", samples, None, None)
    assert transcriber.audio_hash(unpublished) != file_sha256(path)
    other = DummyStt()
    other.model = "other-model"
    assert transcriber_for(tmp_path, other).key("abc") != transcriber.key("abc")
    english = SegmentTranscriber(TestRegistry(STT_CONFIG, {"dummystt": DummyStt()}), tmp_path, "en")
    assert english.key("abc") != transcriber.key("abc")


# Skipped rows


def test_without_a_transcription_engine_the_blocking_row_is_skipped_and_not_a_pass(mixed, tmp_path):
    nothing = SegmentTranscriber(TestRegistry({"stt_eval": {"engine": "nothing"}}, {}), tmp_path, "fr")
    report = run(context_for(mixed, nothing), "mix_intelligibility", "speaker_consistency")
    row = report.rows[0]
    assert row.status == "skipped" and row.not_measured and not row.nothing_to_measure
    assert row.summary.startswith("not measured: no transcription engine:")
    assert [skipped.id for skipped in report.blocking_skipped] == ["mix_intelligibility"]
    assert not report.passed and report.verdict() == "SKIPPED (mix_intelligibility)"
    assert report.strict_reason() == "a blocking eval was skipped: it was not measured, so it does not pass"
    assert report.summary()["blocking_skipped"] == ["mix_intelligibility"]
    assert report.to_dict()["rows"][0]["not_measured"] is True

    terminal = "\n".join(report.lines())
    assert "(blocking, not a pass)" in terminal and "no transcription engine" in terminal
    markdown = report.to_markdown()
    assert "## Skipped" in markdown and "incomplete" in markdown
    assert "A skipped blocking eval is not a pass" in markdown
    skipped = markdown.split("## Skipped")[1]
    assert f"- {spec('mix_intelligibility').name} (blocking): not measured: no transcription engine" in skipped
    assert f"- {spec('speaker_consistency').name} (warning): not measured: {speaker.NO_ENGINE}" in skipped

    assert run(context_for(mixed, None), "mix_intelligibility").rows[0].summary == (
        "not measured: no transcription engine was given to the evals"
    )


def test_the_verdict_names_failed_and_skipped_blocking_rows(mixed):
    def fails(context):
        return [EvalItem("everything", 1.0, False, "test row")]

    def skips(context):
        raise EvalSkipped("no engine for this test")

    rows = [
        AudioEval("fails", "Fails", True, "never", "LU", fails),
        AudioEval("skips", "Skips", True, "x", "LU", skips),
    ]
    report = run_audio_evals(context_for(mixed), rows)
    assert report.verdict() == "FAIL (fails); SKIPPED (skips)"
    assert report.strict_reason() == "a blocking eval failed"


def test_a_row_with_nothing_to_measure_blocks_nothing():
    empty_plan = type("Plan", (), {"lines": lambda self: []})()
    report = run(EvalContext(None, empty_plan, None, None), "mix_intelligibility")
    row = report.rows[0]
    assert row.status == "skipped" and row.nothing_to_measure and not row.not_measured
    assert report.passed and report.verdict() == "pass" and report.blocking_skipped == []


def test_a_segment_that_cannot_be_transcribed_is_not_measured(mixed, tmp_path):
    class Crashes(DummyStt):
        def transcribe(self, audio, lang, reference=None):
            raise RuntimeError("decoder error")

    report = run(context_for(mixed, transcriber_for(tmp_path, Crashes())), "mix_intelligibility")
    row = report.rows[0]
    assert row.items[0].value is None and "rich: transcription failed: decoder error" in row.items[0].detail
    assert row.status == "skipped" and row.not_measured and not report.passed


def test_the_ram_guard_skips_mix_intelligibility_and_unloads(mixed, tmp_path):
    stt = ModelStt()
    transcriber = transcriber_for(tmp_path, stt, ram_probe=lambda: (100, 10))
    report = run(context_for(mixed, transcriber), "mix_intelligibility")
    row = report.rows[0]
    assert row.status == "skipped" and "RAM guard: only 10% of RAM is free before loading" in row.summary
    assert stt.loads == 0 and stt.calls == 0 and not report.passed

    after_load = ModelStt()
    probes = iter([(100, 50), (100, 5)])
    transcriber = transcriber_for(tmp_path / "after", after_load, ram_probe=lambda: next(probes))
    row = run(context_for(mixed, transcriber), "mix_intelligibility").rows[0]
    assert "after loading" in row.summary and after_load.loads == 1 and after_load.unloads == 1


def test_a_model_that_fails_to_load_skips_the_row_once(mixed, tmp_path):
    stt = ModelStt(fail_load=True)
    transcriber = transcriber_for(tmp_path, stt, ram_probe=lambda: (100, 90))
    row = run(context_for(mixed, transcriber), "mix_intelligibility").rows[0]
    assert row.summary == "not measured: engine 'dummystt' failed to load: weights not found"
    assert stt.loads == 1 and stt.unloads == 1
    with pytest.raises(EvalSkipped, match="failed to load"):
        transcriber.transcribe(context_for(mixed).segment_audio()[("s", "plain")], "Il pleut.")
    assert stt.loads == 1, "a model that failed once is not loaded again"
    transcriber.close()


def test_a_loaded_model_is_unloaded_when_the_transcriber_closes(mixed, tmp_path):
    stt = ModelStt()
    transcriber = transcriber_for(tmp_path, stt, ram_probe=lambda: (100, 90))
    assert run(context_for(mixed, transcriber), "mix_intelligibility").passed
    assert stt.loads == 1 and stt.unloads == 0
    transcriber.close()
    transcriber.close()
    assert stt.unloads == 1


# Speaker consistency


class Embedder:
    """A speaker-embedding test engine: the same vector for every take, or one direction per take."""

    loads_model = False

    def __init__(self, settings, same: bool = True):
        self.id = settings["engine"]
        self.same = same
        self.calls = 0
        self.loads = 0
        self.unloads = 0

    def available(self):
        return True, "test"

    def load(self):
        self.loads += 1

    def unload(self):
        self.unloads += 1

    def embed(self, audio):
        self.calls += 1
        if self.same:
            return np.ones(8)
        vector = np.zeros(64)
        vector[self.calls] = 1.0
        return vector


def test_speaker_consistency_is_skipped_without_an_engine(mixed):
    for engines, reason in [
        (None, speaker.NO_ENGINE),
        (EngineRegistry({}), speaker.NO_ENGINE),
        (EngineRegistry({"speaker_eval": {"engine": "ecapa"}}), "speaker_eval engine 'ecapa' is not implemented"),
        (EngineRegistry({"speaker_eval": "ecapa"}), "speaker_eval must be a mapping with an engine id"),
    ]:
        report = run(context_for(mixed, engines=engines), "speaker_consistency")
        row = report.rows[0]
        assert row.status == "skipped" and reason in row.summary
        assert report.passed and report.blocking_skipped == [], "a skipped warning blocks nothing"


def test_speaker_consistency_compares_the_takes_of_each_voice(mixed, monkeypatch):
    rendered, _ = mixed
    made = []

    def factory(settings, same=True):
        made.append(Embedder(settings, same))
        return made[-1]

    monkeypatch.setitem(speaker.ENGINES, "embedder", factory)
    engines = EngineRegistry({"speaker_eval": {"engine": "embedder"}})
    row = run(context_for(mixed, engines=engines), "speaker_consistency").rows[0]
    voices = {asset.who or "?" for asset in rendered.plan.lines()}
    assert row.status == "pass" and row.items and {item.what for item in row.items} <= voices
    assert all(item.value == pytest.approx(1.0) for item in row.items)
    assert made[0].calls == sum(int(item.detail.split()[0]) for item in row.items)
    assert made[0].loads == 1 and made[0].unloads == 1

    monkeypatch.setitem(speaker.ENGINES, "embedder", lambda settings: factory(settings, same=False))
    row = run(context_for(mixed, engines=engines), "speaker_consistency").rows[0]
    assert row.status == "fail" and all(item.passed is False for item in row.items)
    assert row.items[0].detail.split(", ")[1].startswith("lowest s:")


def test_lowest_similarity_names_the_take_that_differs():
    value, index = speaker.lowest_similarity([np.array([1.0, 0.0]), np.array([1.0, 0.1]), np.array([0.0, 1.0])])
    assert index == 2 and value < speaker.MIN_SIMILARITY


# immerscore eval <story> --audio


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def eval_audio(folder: Path, *args: str, engine: str | None = "fake") -> int:
    head = ["--engine", engine] if engine else []
    return main([*head, "eval", str(folder), "--audio", *args])


def published(out: Path) -> dict[str, bytes]:
    """Every file of dist/<story>/ but the eval reports."""
    return {
        path.name: path.read_bytes()
        for path in sorted(out.iterdir())
        if path.is_file() and not path.name.startswith("eval-report")
    }


def test_eval_audio_measures_the_last_render_again_without_rendering(
    reference_render, reference_copy, capsys, monkeypatch
):
    folder = reference_copy / "stories" / "ep00-la-crue"
    out = reference_copy / "dist" / "ep00-la-crue"
    before = read_json(out / "eval-report.json")
    files_before = published(out)
    locks = sorted((reference_copy / ".cache" / "immerscore" / "locks").glob("*.json"))
    locks_before = [path.read_bytes() for path in locks]

    def refuse(*args, **kwargs):
        raise AssertionError("eval --audio must not generate or mix again")

    monkeypatch.setattr("immerscore.mix.mix_story", refuse)
    monkeypatch.setattr("immerscore.generate.generate_assets", refuse)
    monkeypatch.delenv("IMMERSCORE_ENGINE", raising=False)
    capsys.readouterr()
    assert eval_audio(folder, "--strict") == 0
    printed = capsys.readouterr().out
    assert "eval: decoded and measured" in printed and "eval: blocking evals: pass" in printed
    assert "eval-report.json" in printed and "eval-report.md" in printed

    after = read_json(out / "eval-report.json")
    assert after["source"] == "eval --audio" and after["evaluated_at"] and after["passed"] is True
    assert after["rendered_at"] == before["rendered_at"]
    assert [(row["id"], row["status"]) for row in after["rows"]] == [
        (row["id"], row["status"]) for row in before["rows"]
    ]
    story_scenes = sum(1 for node in reference_render.story.nodes.values() if isinstance(node, Scene))
    assert after["transcription"]["transcribed"] == 0, "every segment transcript comes from the render's cache"
    assert after["transcription"]["cached"] == 2 * story_scenes
    rows = {row["id"]: row for row in after["rows"]}
    assert len(rows["mix_intelligibility"]["items"]) == story_scenes
    assert rows["speaker_consistency"]["status"] == "skipped"
    assert "Evaluated again" in (out / "eval-report.md").read_text(encoding="utf-8")

    assert published(out) == files_before, "the files of the render are not touched"
    assert [path.read_bytes() for path in locks] == locks_before


def test_eval_audio_without_a_render_says_so(tmp_path, capsys):
    folder = mini_story(tmp_path)
    assert eval_audio(folder) == 1
    err = capsys.readouterr().err
    assert err.startswith("immerscore eval: no render of mini in ") and "run immerscore render" in err


def test_eval_audio_needs_audio_and_a_story_folder(tmp_path, capsys):
    folder = mini_story(tmp_path)
    assert main(["--engine", "fake", "eval", str(folder)]) == 2
    assert "give --audio" in capsys.readouterr().err
    assert eval_audio(tmp_path / "missing") == 2


def test_eval_audio_refuses_a_render_the_story_no_longer_matches(mini_copy, capsys):
    folder = mini_copy / "stories" / "mini"
    score = folder / "story.score.md"
    score.write_text(score.read_text(encoding="utf-8").replace("Il pleut sur Vaulx.", "Il neige."), encoding="utf-8")
    assert eval_audio(folder) == 1
    err = capsys.readouterr().err
    assert "the last render does not match the story and the cache any more" in err
    assert "s (rich): the text changed since the render" in err and "run immerscore render" in err


def test_eval_audio_uses_the_engine_setting_of_the_render(mini_copy, capsys, monkeypatch):
    monkeypatch.delenv("IMMERSCORE_ENGINE", raising=False)
    assert eval_audio(mini_copy / "stories" / "mini", engine=None) == 1
    assert "the last render used --engine fake" in capsys.readouterr().err


def test_eval_audio_strict_exits_1_on_a_failing_or_skipped_blocking_row(mini_copy, capsys, monkeypatch):
    folder = mini_copy / "stories" / "mini"
    out = mini_copy / "dist" / "mini"

    def fails(context):
        return [EvalItem("everything", 1.0, False, "test row")]

    def skips(context):
        raise EvalSkipped("no engine for this test")

    monkeypatch.setattr(report_module, "AUDIO_EVALS", [AudioEval("fails", "Fails", True, "never", "LU", fails)])
    assert eval_audio(folder) == 0, "without --strict a failing eval is reported only"
    assert "eval: blocking evals: FAIL (fails)" in capsys.readouterr().out
    assert eval_audio(folder, "--strict") == 1
    assert "eval: --strict: a blocking eval failed" in capsys.readouterr().out
    assert read_json(out / "eval-report.json")["blocking_failures"] == ["fails"]

    monkeypatch.setattr(report_module, "AUDIO_EVALS", [AudioEval("skips", "Skips", True, "x", "LU", skips)])
    assert eval_audio(folder, "--strict") == 1
    printed = capsys.readouterr().out
    assert "eval: blocking evals: SKIPPED (skips)" in printed and "(blocking, not a pass)" in printed
    assert "eval: --strict: a blocking eval was skipped" in printed
    saved = read_json(out / "eval-report.json")
    assert saved["passed"] is False and saved["blocking_skipped"] == ["skips"]
    assert "## Skipped" in (out / "eval-report.md").read_text(encoding="utf-8")


def test_eval_audio_on_the_small_story_matches_its_render(mini_render, mini_copy, capsys):
    out = mini_copy / "dist" / "mini"
    before = read_json(out / "eval-report.json")
    assert eval_audio(mini_copy / "stories" / "mini", "--strict") == 0
    after = read_json(out / "eval-report.json")
    assert after["rows"] and [row["status"] for row in after["rows"]] == [row["status"] for row in before["rows"]]
    loudness = [row["worst"] for row in after["rows"] if row["unit"] == "LUFS"]
    assert loudness and all(-17.0 <= value <= -15.0 for value in loudness), "decoded files are mastered at -16"
    scenes = next(row for row in after["rows"] if row["id"] == "mix_intelligibility")["measured"]
    assert scenes == 3 and after["transcription"]["transcribed"] == 0
    assert after["transcription"]["cached"] == 2 * scenes, "both variants of each scene, from the render's cache"


@pytest.mark.parametrize(
    "name, old, new, changed",
    [
        ("cast.yaml", "pos: front-mid", "pos: left-near", "cast.yaml"),
        ("story.score.md", 'en="light rain"]', 'en="light rain", vol=-30dB]', "story.score.md"),
    ],
)
def test_eval_audio_refuses_when_what_the_files_were_mixed_from_changed(mini_copy, capsys, name, old, new, changed):
    """A position, a volume or a pick changes no asset key and no text, but the files in dist/ were mixed before
    it. eval --audio rebuilds the timelines from the story (left and right renders each cue again), so it would
    judge positions that the published files do not have."""
    folder = mini_copy / "stories" / "mini"
    path = folder / name
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new), encoding="utf-8")
    capsys.readouterr()
    assert eval_audio(folder) == 1
    err = capsys.readouterr().err
    assert f"{changed} changed since the files in dist/ were mixed" in err and "run immerscore render" in err


def test_eval_audio_refuses_files_with_no_record_of_their_inputs(mini_copy, capsys):
    cache = mini_copy / ".cache" / "immerscore" / "evals" / "mini.json"
    cache.unlink()
    assert eval_audio(mini_copy / "stories" / "mini") == 1
    assert "no record of what they were mixed from" in capsys.readouterr().err
