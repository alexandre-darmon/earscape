"""Encode stage: AAC segments and clips, FLAC loops, content-hashed names, true peak after AAC (PRD 13.5.7)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile

from immerscore.audio import master
from immerscore.audio.io import SR
from immerscore.export import encode
from immerscore.export.encode import (
    EncodedFile,
    Encoder,
    Output,
    ReviewAudio,
    clip_id,
    clip_name,
    content_hash,
    encode_outputs,
    encode_review_audio,
    loop_name,
    remove_unlisted,
    segment_name,
)

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")


def tone(seconds: float, channels: int = 2, level: float = 0.3, freq: float = 440.0) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    mono = level * np.sin(2 * np.pi * freq * t)
    return np.repeat(mono[:, None], channels, axis=1).astype(np.float32)


def test_names_follow_the_contract():
    assert segment_name("intro", "rich", "3f9a1c") == "intro.rich.3f9a1c.m4a"
    assert clip_name("bastien", "reply-r_order", "plain", "abcdef") == "bastien.reply-r_order.plain.abcdef.m4a"
    assert loop_name("intro", "c07e11") == "intro.loop.rich.c07e11.flac"
    assert clip_id("bastien:reply:r_order") == "reply-r_order"
    for name in ("thinking", "not_understood", "idle"):
        assert clip_id(f"bastien:{name}") == name
    assert clip_id("path:reprompt") == "reprompt"
    with pytest.raises(ValueError):
        clip_id("intro")


def test_content_hash_follows_audio_and_settings():
    audio = tone(1.0)
    first = content_hash(audio, "m4a:aac:160k:48000")
    assert len(first) == 6 and int(first, 16) >= 0
    assert content_hash(audio.copy(), "m4a:aac:160k:48000") == first
    assert content_hash(audio * 0.5, "m4a:aac:160k:48000") != first
    assert content_hash(audio, "m4a:aac_at:160k:48000") != first
    encoder = Encoder("ffmpeg", "aac")
    assert Output.segment("intro", "plain", audio).file_name(encoder) == f"intro.plain.{first}.m4a"
    clip = Output.clip("bastien", "bastien:thinking", "rich", audio).file_name(encoder)
    assert clip.startswith("bastien.thinking.rich.") and clip.endswith(".m4a")
    assert Output.loop("intro", audio).file_name(encoder).startswith("intro.loop.rich.")


@needs_ffmpeg
def test_encoder_prefers_apple_aac_and_falls_back_to_aac():
    encoder = Encoder.find()
    listed = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    assert encoder.codec == ("aac_at" if " aac_at " in listed else "aac")


def test_missing_ffmpeg_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(encode.shutil, "which", lambda name: None)
    with pytest.raises(encode.EncodeError, match="ffmpeg not found"):
        Encoder.find()


def _probe(path: Path) -> dict:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)], capture_output=True, text=True
    )
    return json.loads(result.stdout)["streams"][0]


@needs_ffmpeg
def test_segments_and_clips_are_aac_160k_48k_stereo_and_loops_are_flac(tmp_path):
    encoder = Encoder.find()
    segment = tone(3.0)
    loop = tone(2.0, freq=220.0)
    outputs = [
        Output.segment("intro", "rich", segment),
        Output.clip("bastien", "bastien:reply:r_order", "plain", tone(1.0, channels=2, freq=330.0)),
        Output.loop("intro", loop),
    ]
    files = encode_outputs(outputs, tmp_path / "dist", encoder, tmp_path / "index.json")
    assert [item.kind for item in files] == ["segment", "clip", "loop"]
    seg, clip, flac = files
    assert seg.name == f"intro.rich.{content_hash(segment, encoder.settings())}.m4a"
    assert clip.name.startswith("bastien.reply-r_order.plain.")
    assert flac.name.startswith("intro.loop.rich.") and flac.name.endswith(".flac")
    stream = _probe(tmp_path / "dist" / seg.name)
    assert (stream["codec_name"], stream["sample_rate"], stream["channels"]) == ("aac", "48000", 2)
    assert 140_000 <= int(stream["bit_rate"]) <= 180_000
    # Durations come from the mixed audio, not from the padded AAC file.
    assert seg.duration == 3.0 and clip.duration == 1.0 and flac.duration == 2.0
    assert seg.src == {"src": seg.name, "duration": 3.0}
    info = soundfile.info(str(tmp_path / "dist" / flac.name))
    assert (info.format, info.samplerate, info.channels, info.frames) == ("FLAC", SR, 2, 2 * SR)
    # FLAC is lossless: the loop comes back sample for sample (16-bit), so it stays seamless.
    back, _ = soundfile.read(str(tmp_path / "dist" / flac.name), dtype="float32", always_2d=True)
    assert np.max(np.abs(back - loop)) < 1e-4
    for item in files:
        assert not item.reused and item.clipped_samples == 0
        assert item.true_peak_dbtp is not None and item.true_peak_dbtp <= -1.0
        assert item.lufs is not None
    assert not list((tmp_path / "dist").glob(".*")), "no temporary file is left"


@needs_ffmpeg
def test_an_unchanged_file_is_not_encoded_again(tmp_path):
    encoder = Encoder.find()
    index = tmp_path / "index.json"
    outputs = [Output.segment("intro", "plain", tone(1.0))]
    first = encode_outputs(outputs, tmp_path, encoder, index)[0]
    path = tmp_path / first.name
    stamp = path.stat().st_mtime_ns
    again = encode_outputs(outputs, tmp_path, encoder, index)[0]
    assert again.reused and again.name == first.name and path.stat().st_mtime_ns == stamp
    assert again.true_peak_dbtp == pytest.approx(first.true_peak_dbtp, abs=1e-3)
    changed = encode_outputs([Output.segment("intro", "plain", tone(1.0, level=0.2))], tmp_path, encoder, index)[0]
    assert changed.name != first.name and not changed.reused
    # Without the index entry, the file is encoded again (its measurements are unknown).
    index.unlink()
    assert not encode_outputs(outputs, tmp_path, encoder, index)[0].reused


class OvershootingEncoder(Encoder):
    """Writes raw samples and decodes them 0.8 dB louder, like an AAC encoder that overshoots."""

    def __init__(self):
        super().__init__("none", "fake-aac")
        self.encoded = 0

    def encode_m4a(self, audio, path, bitrate=encode.AAC_BITRATE):
        self.encoded += 1
        np.save(path.with_suffix(".npy"), audio)
        path.write_bytes(b"x" * 100)

    def decode(self, path, channels=2):
        return np.load(path.with_suffix(".npy")) * np.float32(10 ** (0.8 / 20))


def test_an_overshooting_file_is_limited_again_only_as_much_as_needed():
    import tempfile

    mastered = tone(1.0, level=10 ** (-1.1 / 20))  # a true peak of -1.1 dBTP, as a master can leave it
    assert master.true_peak_dbtp(mastered) == pytest.approx(-1.1, abs=0.01)
    encoder = OvershootingEncoder()
    with tempfile.TemporaryDirectory() as folder:
        item = encode_outputs([Output.segment("s", "rich", mastered)], Path(folder), encoder)[0]
    assert encoder.encoded == 2
    assert item.true_peak_dbtp <= -1.0
    # 0.8 dB of overshoot on a -1.1 dBTP peak: 0.7 dB too loud, plus the 0.2 dB margin.
    assert item.ceiling_dbtp == pytest.approx(-1.1 - 0.7 - 0.2, abs=0.02)
    assert item.attempts == 2


def test_a_file_under_the_ceiling_is_left_alone():
    import tempfile

    quiet = tone(1.0, level=0.1)
    encoder = OvershootingEncoder()
    with tempfile.TemporaryDirectory() as folder:
        item = encode_outputs([Output.segment("s", "plain", quiet)], Path(folder), encoder)[0]
    assert encoder.encoded == 1 and item.ceiling_dbtp is None
    assert item.lufs == pytest.approx(master.integrated_lufs(quiet), abs=1e-6)


@needs_ffmpeg
def test_real_aac_on_heavy_transients_stays_under_minus_one_dbtp(tmp_path):
    rng = np.random.default_rng(1)
    frames = 4 * SR
    signal = 0.05 * rng.standard_normal(frames)
    for start in rng.integers(0, frames - 4800, 12):
        signal[start : start + 4800] += 8 * rng.standard_normal(4800) * np.exp(-np.arange(4800) / 600)
    stereo = np.stack([signal, 0.8 * signal + 0.2 * np.roll(signal, 7)], axis=1).astype(np.float32)
    mastered, _ = master.master(stereo)
    item = encode_outputs([Output.segment("bang", "rich", mastered)], tmp_path, Encoder.find())[0]
    decoded = Encoder.find().decode(tmp_path / item.name)
    assert master.true_peak_dbtp(decoded) <= -1.0
    assert item.true_peak_dbtp == pytest.approx(master.true_peak_dbtp(decoded), abs=1e-3)


@needs_ffmpeg
def test_review_audio_is_normalized_and_kept_when_unchanged(tmp_path):
    take = tmp_path / "take-1.wav"
    soundfile.write(str(take), tone(1.0, channels=1, level=0.9), SR, subtype="FLOAT")
    names = encode_review_audio([ReviewAudio(take, "abc.take-1", "line")], tmp_path / "review", Encoder.find())
    name = names[take]
    assert name.startswith("abc.take-1.") and name.endswith(".m4a")
    path = tmp_path / "review" / name
    stamp = path.stat().st_mtime_ns
    assert encode_review_audio([ReviewAudio(take, "abc.take-1", "line")], tmp_path / "review", Encoder.find()) == names
    assert path.stat().st_mtime_ns == stamp
    decoded = Encoder.find().decode(path, 1)
    assert master.integrated_lufs(decoded) == pytest.approx(master.ASSET_LUFS, abs=0.5)


def test_remove_unlisted_only_touches_audio(tmp_path):
    for name in ("a.rich.111111.m4a", "a.rich.222222.m4a", "l.loop.rich.333333.flac", "manifest.json", ".hidden.m4a"):
        (tmp_path / name).write_text("x")
    (tmp_path / "review" / "casting").mkdir(parents=True)
    (tmp_path / "review" / "k.take-1.444444.m4a").write_text("x")
    (tmp_path / "review" / "casting" / "old.555555.m4a").write_text("x")
    removed = remove_unlisted(tmp_path, {"a.rich.222222.m4a"})
    assert removed == ["a.rich.111111.m4a", "l.loop.rich.333333.flac"]
    assert sorted(path.name for path in tmp_path.iterdir() if path.is_file()) == [
        ".hidden.m4a",
        "a.rich.222222.m4a",
        "manifest.json",
    ]
    assert (tmp_path / "review" / "k.take-1.444444.m4a").is_file(), "not recursive by default"
    removed = remove_unlisted(tmp_path / "review", {"k.take-1.444444.m4a"}, recursive=True)
    assert removed == ["casting/old.555555.m4a"]
    assert not (tmp_path / "review" / "casting").exists()


def test_encoded_file_measures_round_trip():
    item = EncodedFile("a.m4a", "segment", "a", "plain", None, 1.23456, 10, False, -1.5, -16.0, -2.0, 0)
    assert item.to_dict()["duration"] == 1.235
    assert set(item.measures()) == {
        "bytes",
        "true_peak_dbtp",
        "lufs",
        "sample_peak_dbfs",
        "clipped_samples",
        "ceiling_dbtp",
        "attempts",
    }
