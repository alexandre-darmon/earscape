"""Encode: AAC `.m4a` for segments and talk clips, FLAC for loops, content-hashed names (PRD 13.5.7).

Usage (the render command):

    from immerscore.export.encode import Encoder, Output, encode_outputs
    encoder = Encoder.find()                                   # ffmpeg with aac_at when available, else aac
    outputs = [Output.segment("intro", "rich", audio), Output.loop("intro", audio),
               Output.clip("bastien", "bastien:reply:r_order", "rich", audio)]
    files = encode_outputs(outputs, folder, encoder, index_path)   # EncodedFile per output, same order

Rules:

- Segments and talk clips: AAC in `.m4a`, 160 kbps, 48 kHz, stereo, written by ffmpeg with the
  `aac_at` encoder (Apple) when this ffmpeg has it, else `aac`. Loops: 16-bit FLAC, written with
  soundfile (libsndfile), because AAC adds padding that makes browser loops click (PRD D14).
- Names carry a content hash: `<node>.<variant>.<hash6>.m4a`, `<node>.<clip>.<variant>.<hash6>.m4a`
  (clip ids `reply-<reply_id>`, `thinking`, `not_understood`, `idle`, `reprompt`) and
  `<node>.loop.rich.<hash6>.flac`. The hash covers the mixed audio and the encoder settings, so an
  unchanged mix keeps its name and its file is not encoded again.
- Durations come from the mixed audio (frames / 48 kHz), not from the encoded file, which AAC pads.
- True peak: every file is decoded after encoding and measured with 4x oversampling. AAC can overshoot
  the master's -1.0 dBTP ceiling. When the decoded file is above it, the audio is limited again at a
  lower ceiling, by the overshoot plus 0.2 dB, and encoded again (at most 4 attempts). Only the files
  that overshoot are touched, and only as much as needed.
- Measurements of every file (true peak of the decoded file, loudness, sample peak and samples at full
  scale of the audio that was encoded) are kept in an index in the cache
  (`.cache/immerscore/encoded/<story id>.json`), so a file that is reused is not decoded again.
- Every file is written to a hidden temporary name in the same folder, then renamed: an interrupted
  render never leaves a half file under a final name. Encoding runs in a few threads (ffmpeg runs in
  its own process).

`encode_review_takes()` encodes the takes and casting candidates of the review page, at a lower
bitrate, under `dist/<story id>/review/`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..audio import master
from ..audio.io import SR, as_frames, db_to_gain

AAC_BITRATE = "160k"
REVIEW_BITRATE = "96k"
HASH_LENGTH = 6
TRUE_PEAK_LIMIT_DBTP = master.CEILING_DBTP  # -1.0 dBTP, measured on the decoded file
CEILING_MARGIN_DB = 0.2  # a new ceiling sits this far under what the overshoot asks for
MAX_ATTEMPTS = 4
MIN_CEILING_DBTP = -6.0  # never limit harder than this: the true peak eval reports the file instead
FULL_SCALE = 1.0
LOOP_EDGE_FRAMES = 64  # a loop's true peak is measured across its loop point too
INDEX_SCHEMA = "earscape.encoded/1"
REVIEW_PEAK_DBFS = -1.0
FFMPEG_TIMEOUT_S = 600

Progress = Callable[[str], None]


class EncodeError(RuntimeError):
    """ffmpeg is missing or failed. The message says what to do."""


# Encoder --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Encoder:
    """The ffmpeg binary and the AAC encoder it offers (`aac_at` on a Mac with Apple's encoder, else `aac`)."""

    ffmpeg: str
    codec: str

    @classmethod
    def find(cls) -> Encoder:
        """Find ffmpeg on the PATH and pick its AAC encoder. Raises EncodeError when ffmpeg is missing."""
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise EncodeError("ffmpeg not found: install it (brew install ffmpeg) and run the command again")
        try:
            listed = subprocess.run(
                [ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=30, check=False
            ).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise EncodeError(f"cannot run ffmpeg: {exc}") from exc
        names = {line.split()[1] for line in listed.splitlines() if len(line.split()) > 1}
        if "aac_at" in names:
            return cls(ffmpeg, "aac_at")
        if "aac" in names:
            return cls(ffmpeg, "aac")
        raise EncodeError("this ffmpeg has no AAC encoder (aac_at or aac): install a full ffmpeg build")

    def settings(self, bitrate: str = AAC_BITRATE) -> str:
        """The encoder settings that go into the content hash of a file name."""
        return f"m4a:{self.codec}:{bitrate}:{SR}"

    def encode_m4a(self, audio: np.ndarray, path: Path, bitrate: str = AAC_BITRATE) -> None:
        """Write AAC in .m4a at 48 kHz, keeping the channel count. Atomic: temporary name, then rename."""
        data = as_frames(audio)
        temp = path.with_name(f".{path.stem}.part-{os.getpid()}-{_thread_id()}{path.suffix}")
        command = [
            self.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "f32le",
            "-ar",
            str(SR),
            "-ac",
            str(data.shape[1]),
            "-i",
            "pipe:0",
            "-c:a",
            self.codec,
            "-b:a",
            bitrate,
            "-ar",
            str(SR),
            "-map_metadata",
            "-1",
            "-fflags",
            "+bitexact",
            "-flags:a",
            "+bitexact",
            "-movflags",
            "+faststart",
            str(temp),
        ]
        try:
            result = subprocess.run(
                command,
                input=np.ascontiguousarray(data, dtype="<f4").tobytes(),
                capture_output=True,
                timeout=FFMPEG_TIMEOUT_S,
                check=False,
            )
            if result.returncode != 0 or not temp.is_file():
                message = result.stderr.decode("utf-8", "replace").strip().splitlines()
                raise EncodeError(f"ffmpeg failed on {path.name}: {message[-1] if message else 'no output'}")
            os.replace(temp, path)
        finally:
            if temp.exists():
                temp.unlink()

    def decode(self, path: Path, channels: int = 2) -> np.ndarray:
        """Decode a file with ffmpeg to float32 (frames, channels) at 48 kHz."""
        command = [
            self.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-f",
            "f32le",
            "-ac",
            str(channels),
            "-ar",
            str(SR),
            "pipe:1",
        ]
        result = subprocess.run(command, capture_output=True, timeout=FFMPEG_TIMEOUT_S, check=False)
        if result.returncode != 0:
            message = result.stderr.decode("utf-8", "replace").strip().splitlines()
            raise EncodeError(f"ffmpeg cannot decode {path.name}: {message[-1] if message else 'no output'}")
        return np.frombuffer(result.stdout, dtype="<f4").reshape(-1, channels).astype(np.float32)


def _thread_id() -> int:
    import threading

    return threading.get_ident() % 100_000


# Names ----------------------------------------------------------------------------------------------------------


def content_hash(audio: np.ndarray, settings: str) -> str:
    """First 6 hex characters of the SHA-256 of the encoder settings and the float32 samples."""
    data = np.ascontiguousarray(as_frames(audio), dtype="<f4")
    digest = hashlib.sha256(settings.encode("utf-8"))
    digest.update(str(data.shape).encode("ascii"))
    digest.update(data.tobytes())
    return digest.hexdigest()[:HASH_LENGTH]


def clip_id(ref: str) -> str:
    """The clip part of a file name: `bastien:reply:r_order` -> `reply-r_order`, `path:reprompt` -> `reprompt`."""
    parts = ref.split(":")
    if len(parts) == 3 and parts[1] == "reply":
        return f"reply-{parts[2]}"
    if len(parts) == 2:
        return parts[1]
    raise ValueError(f"not a clip ref: {ref}")


def segment_name(node: str, variant: str, digest: str) -> str:
    return f"{node}.{variant}.{digest}.m4a"


def clip_name(node: str, clip: str, variant: str, digest: str) -> str:
    return f"{node}.{clip}.{variant}.{digest}.m4a"


def loop_name(node: str, digest: str) -> str:
    return f"{node}.loop.rich.{digest}.flac"


# Outputs --------------------------------------------------------------------------------------------------------


@dataclass
class Output:
    """One file to write: a segment, a loop or a talk clip, with its mixed audio."""

    kind: str  # segment, loop or clip
    node: str
    variant: str
    audio: np.ndarray
    ref: str | None = None  # clips: `<node>:reply:<id>`, `<node>:thinking`, ...

    @classmethod
    def segment(cls, node: str, variant: str, audio: np.ndarray) -> Output:
        return cls("segment", node, variant, audio)

    @classmethod
    def loop(cls, node: str, audio: np.ndarray) -> Output:
        return cls("loop", node, "rich", audio)

    @classmethod
    def clip(cls, node: str, ref: str, variant: str, audio: np.ndarray) -> Output:
        return cls("clip", node, variant, audio, ref)

    @property
    def is_flac(self) -> bool:
        return self.kind == "loop"

    def file_name(self, encoder: Encoder) -> str:
        if self.is_flac:
            return loop_name(self.node, content_hash(self.audio, "flac:pcm16"))
        digest = content_hash(self.audio, encoder.settings())
        if self.kind == "segment":
            return segment_name(self.node, self.variant, digest)
        return clip_name(self.node, clip_id(self.ref or ""), self.variant, digest)


@dataclass
class EncodedFile:
    """A written file and what was measured on it. Levels in LUFS, dBTP and dBFS; None for silence."""

    name: str  # file name in the output folder
    kind: str  # segment, loop or clip
    node: str
    variant: str
    ref: str | None
    duration: float  # seconds, from the mixed audio
    bytes: int
    reused: bool  # the same name was already there: nothing was encoded
    true_peak_dbtp: float | None  # of the decoded file (loops: across the loop point too)
    lufs: float | None  # integrated loudness of the audio that was encoded
    sample_peak_dbfs: float | None
    clipped_samples: int  # samples at full scale in the audio that was encoded
    ceiling_dbtp: float | None = None  # a lower limiter ceiling applied before AAC, when one was needed
    attempts: int = 1

    @property
    def src(self) -> dict[str, Any]:
        """The manifest's audio reference `{src, duration}`."""
        return {"src": self.name, "duration": round(self.duration, 3)}

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        for name in ("true_peak_dbtp", "lufs", "sample_peak_dbfs", "ceiling_dbtp"):
            if data[name] is not None:
                data[name] = round(data[name], 3)
        data["duration"] = round(self.duration, 3)
        return data

    def measures(self) -> dict[str, Any]:
        """What the cache index keeps about a file, so a reused file is not decoded again."""
        data = self.to_dict()
        for name in ("name", "kind", "node", "variant", "ref", "duration", "reused"):
            data.pop(name)
        return data


@dataclass
class EncodeIndex:
    """`.cache/immerscore/encoded/<story id>.json`: measurements of the files already written."""

    path: Path | None
    files: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None) -> EncodeIndex:
        if path is None or not path.is_file():
            return cls(path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls(path)
        files = data.get("files") if isinstance(data, dict) and data.get("schema") == INDEX_SCHEMA else None
        return cls(
            path, {str(k): v for k, v in files.items() if isinstance(v, dict)} if isinstance(files, dict) else {}
        )

    def save(self) -> None:
        if self.path is None:
            return
        from ..cache import write_text

        text = json.dumps({"schema": INDEX_SCHEMA, "files": dict(sorted(self.files.items()))}, indent=1) + "\n"
        write_text(self.path, text)


def _finite(value: float) -> float | None:
    return float(value) if math.isfinite(value) else None


def _measure_pcm(audio: np.ndarray) -> tuple[float | None, float | None, int]:
    data = as_frames(audio)
    peak = float(np.max(np.abs(data))) if data.size else 0.0
    sample_peak = 20.0 * math.log10(peak) if peak > 0 else None
    return _finite(master.integrated_lufs(data)), sample_peak, int(np.count_nonzero(np.abs(data) >= FULL_SCALE))


def _loop_true_peak(audio: np.ndarray) -> float:
    """True peak of a loop as it plays: its end is followed by its start."""
    data = as_frames(audio)
    edge = min(LOOP_EDGE_FRAMES, data.shape[0])
    return master.true_peak_dbtp(np.concatenate([data[data.shape[0] - edge :], data, data[:edge]]))


def write_flac(audio: np.ndarray, path: Path) -> None:
    """16-bit FLAC at 48 kHz, written through a temporary file and a rename."""
    import soundfile

    temp = path.with_name(f".{path.stem}.part-{os.getpid()}-{_thread_id()}{path.suffix}")
    try:
        soundfile.write(str(temp), np.clip(as_frames(audio), -1.0, 1.0), SR, format="FLAC", subtype="PCM_16")
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()


def _encode_one(output: Output, name: str, folder: Path, encoder: Encoder, known: dict[str, Any] | None) -> EncodedFile:
    path = folder / name
    duration = as_frames(output.audio).shape[0] / SR
    base = {"name": name, "kind": output.kind, "node": output.node, "variant": output.variant, "ref": output.ref}
    if known and path.is_file() and known.get("bytes") == path.stat().st_size:
        return EncodedFile(**base, duration=duration, reused=True, **_known_measures(known))
    if output.is_flac:
        write_flac(output.audio, path)
        decoded = _read_flac(path)
        lufs, sample_peak, clipped = _measure_pcm(decoded)
        return EncodedFile(
            **base,
            duration=duration,
            bytes=path.stat().st_size,
            reused=False,
            true_peak_dbtp=_finite(_loop_true_peak(decoded)),
            lufs=lufs,
            sample_peak_dbfs=sample_peak,
            clipped_samples=clipped,
        )
    audio = as_frames(output.audio)
    ceiling: float | None = None
    attempts = 0
    while True:
        attempts += 1
        encoder.encode_m4a(audio, path)
        peak = master.true_peak_dbtp(encoder.decode(path, audio.shape[1]))
        overshoot = peak - TRUE_PEAK_LIMIT_DBTP
        current = ceiling if ceiling is not None else master.CEILING_DBTP
        if overshoot <= 0 or attempts >= MAX_ATTEMPTS or current <= MIN_CEILING_DBTP:
            break
        # Lower the ceiling under the peak the encoded audio really had (often under -1.0 dBTP already),
        # by the overshoot and a margin, then limit the mixed audio again from scratch.
        sent_peak = master.true_peak_dbtp(audio)
        ceiling = max(MIN_CEILING_DBTP, min(current, sent_peak) - overshoot - CEILING_MARGIN_DB)
        audio, _ = master.limit(as_frames(output.audio), ceiling)
    lufs, sample_peak, clipped = _measure_pcm(audio)
    return EncodedFile(
        **base,
        duration=duration,
        bytes=path.stat().st_size,
        reused=False,
        true_peak_dbtp=_finite(peak),
        lufs=lufs,
        sample_peak_dbfs=sample_peak,
        clipped_samples=clipped,
        ceiling_dbtp=ceiling,
        attempts=attempts,
    )


def _known_measures(known: dict[str, Any]) -> dict[str, Any]:
    return {
        "bytes": int(known.get("bytes", 0)),
        "true_peak_dbtp": known.get("true_peak_dbtp"),
        "lufs": known.get("lufs"),
        "sample_peak_dbfs": known.get("sample_peak_dbfs"),
        "clipped_samples": int(known.get("clipped_samples", 0)),
        "ceiling_dbtp": known.get("ceiling_dbtp"),
        "attempts": int(known.get("attempts", 1)),
    }


def _read_flac(path: Path) -> np.ndarray:
    import soundfile

    audio, _ = soundfile.read(str(path), dtype="float32", always_2d=True)
    return audio


def workers() -> int:
    """Threads for encoding: ffmpeg runs in its own process, so a few threads keep the cores busy."""
    return max(1, min(4, os.cpu_count() or 1))


def encode_outputs(
    outputs: Iterable[Output],
    folder: Path,
    encoder: Encoder,
    index_path: Path | None = None,
    progress: Progress | None = None,
) -> list[EncodedFile]:
    """Write every output to `folder` (reusing files whose name already exists), in the order given."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    items = list(outputs)
    index = EncodeIndex.load(index_path)

    def run(output: Output) -> EncodedFile:
        name = output.file_name(encoder)
        return _encode_one(output, name, folder, encoder, index.files.get(name))

    with ThreadPoolExecutor(max_workers=workers()) as pool:
        files = list(pool.map(run, items))
    for item in files:
        index.files[item.name] = item.measures()
        if progress and item.ceiling_dbtp is not None and not item.reused:
            progress(
                f"encode: {item.name}: AAC overshoot, limited again at {item.ceiling_dbtp:.2f} dBTP "
                f"({item.attempts} attempts, true peak {item.true_peak_dbtp:.2f} dBTP)"
            )
    index.files = {name: data for name, data in index.files.items() if (folder / name).is_file()}
    index.save()
    return files


# Review page audio ----------------------------------------------------------------------------------------------


@dataclass
class ReviewAudio:
    """A WAV file (a take or a casting candidate) to encode for the review page."""

    source: Path  # the WAV in the cache
    stem: str  # file name without hash and extension, may hold folders: `casting/BASTIEN/fr_male`
    kind: str  # asset kind, for the level it is played at (see master.normalize_asset)


def review_name(item: ReviewAudio, encoder: Encoder) -> str:
    """`<stem>.<hash6>.m4a`, the hash of the WAV file's bytes and the encoder settings."""
    digest = hashlib.sha256(encoder.settings(REVIEW_BITRATE).encode("utf-8"))
    with item.source.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return f"{item.stem}.{digest.hexdigest()[:HASH_LENGTH]}.m4a"


def encode_review_audio(items: Iterable[ReviewAudio], folder: Path, encoder: Encoder) -> dict[Path, str]:
    """Encode takes and casting candidates at 96 kbps under `folder`, at their mix level.

    Each WAV is brought to the level the mix uses for its kind (speech at -20 LUFS, for example), so
    takes compare at the same loudness, and lowered when its peak would pass -1 dBFS. A file whose
    name already exists is kept. Returns source WAV -> path relative to `folder`.
    """
    from ..audio.io import read_audio

    folder = Path(folder)
    entries = list(items)

    def run(item: ReviewAudio) -> tuple[Path, str]:
        name = review_name(item, encoder)
        path = folder / name
        if not path.is_file():
            path.parent.mkdir(parents=True, exist_ok=True)
            audio = read_audio(item.source)
            try:
                audio = master.normalize_asset(audio, item.kind)
            except ValueError:
                audio = master.normalize_lufs(audio)
            peak = float(np.max(np.abs(audio))) if audio.size else 0.0
            if peak > db_to_gain(REVIEW_PEAK_DBFS):
                audio = (audio * (db_to_gain(REVIEW_PEAK_DBFS) / peak)).astype(np.float32)
            encoder.encode_m4a(audio, path, REVIEW_BITRATE)
        return item.source, name

    with ThreadPoolExecutor(max_workers=workers()) as pool:
        return dict(pool.map(run, entries))


def remove_unlisted(
    folder: Path, keep: Iterable[str], *, recursive: bool = False, suffixes: tuple[str, ...] = (".m4a", ".flac")
) -> list[str]:
    """Delete audio files in `folder` that are not in `keep` (paths relative to `folder`). Returns them.

    Only files with one of `suffixes` are touched, never hidden files, so reports, the manifest and
    anything else the owner put there stay. With `recursive`, subfolders are cleaned too and the empty
    ones left behind are removed.
    """
    folder = Path(folder)
    if not folder.is_dir():
        return []
    wanted = set(keep)
    removed: list[str] = []
    for path in sorted(folder.rglob("*") if recursive else folder.iterdir()):
        relative = path.relative_to(folder).as_posix()
        if not path.is_file() or path.suffix.lower() not in suffixes or relative in wanted:
            continue
        if any(part.startswith(".") for part in path.relative_to(folder).parts):
            continue
        path.unlink()
        removed.append(relative)
    if recursive:
        for path in sorted(folder.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()
    return removed
