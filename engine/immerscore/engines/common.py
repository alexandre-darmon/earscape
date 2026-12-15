"""Helpers shared by the model engines (Voxtral, Chatterbox, mlx-whisper).

They mirror book2audio (spike S3, docs/decisions.md): models are loaded from the local Hugging Face
cache when a copy is there, long text is cut into chunks of at most 350 characters on sentence ends
then commas, and the model's audio is resampled to 48 kHz.

Model libraries (mlx, mlx-audio, mlx-whisper) are imported inside functions only, so importing
immerscore never needs them.
"""

from __future__ import annotations

import gc
import importlib.util
import inspect
import os
import re
import sys
from collections.abc import Callable, Iterable
from math import gcd
from pathlib import Path
from typing import Any

MAX_CHARS = 350  # at most this many characters are sent to a TTS model at once (book2audio)
CHUNK_GAP = 0.15  # seconds of silence between two chunks of one line (book2audio PAUSE_SENTENCE)
MODEL_RATE = 24_000  # sample rate of Voxtral and Chatterbox when the model does not say

# "J. R. R. Tolkien", "M. Dupont": a dot after an initial or a title is not the end of a sentence (book2audio).
NOT_A_SENTENCE_END = re.compile(
    r"(?:^|[\s(«“\"'-])(?:[A-ZÀ-Ý]|MM|Mr|Mrs|Ms|Dr|Pr|St|Ste|Mgr|Jr|Sr|vs|cf|vol|chap|art|fig"
    r"|env|av|apr)\.$"
)
_SENTENCES = re.compile(r".+?(?:[.!?…]+[\"'”’»)\]]*(?=\s|$)|$)", flags=re.S)
_CLAUSE_END = re.compile(r"(?<=[,;:\u2014\u2013])\s+")


def missing_modules(names: Iterable[str]) -> list[str]:
    """The Python modules of `names` that cannot be imported here (without importing them)."""
    missing = []
    for name in names:
        if name in sys.modules:
            continue
        try:
            found = importlib.util.find_spec(name) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(name)
    return missing


def split_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """Cut on sentence ends first, then on commas, so the voice never stops mid-phrase (book2audio)."""
    sentences = _SENTENCES.findall(text) or [text]
    merged: list[str] = []
    for part in sentences:
        if merged and NOT_A_SENTENCE_END.search(merged[-1].rstrip()):
            merged[-1] += part
        else:
            merged.append(part)
    pieces: list[str] = []
    for sentence in (item.strip() for item in merged):
        if not sentence:
            continue
        if len(sentence) <= max_chars:
            pieces.append(sentence)
            continue
        part = ""
        for clause in _CLAUSE_END.split(sentence):
            while len(clause) > max_chars:  # no punctuation at all: cut on a space
                cut = clause.rfind(" ", 0, max_chars)
                cut = cut if cut > 0 else max_chars
                if part:
                    pieces.append(part)
                    part = ""
                pieces.append(clause[:cut].strip())
                clause = clause[cut:].strip()
            if part and len(part) + 1 + len(clause) > max_chars:
                pieces.append(part)
                part = clause
            else:
                part = f"{part} {clause}".strip()
        if part:
            pieces.append(part)
    chunks: list[str] = []  # pack short sentences together
    for piece in pieces:
        if chunks and len(chunks[-1]) + 1 + len(piece) <= max_chars:
            chunks[-1] += " " + piece
        else:
            chunks.append(piece)
    return chunks


def resample(audio: Any, rate: int, target: int) -> Any:
    """Resample float audio of shape (frames,) or (frames, channels) with scipy's polyphase filter."""
    import numpy as np
    from scipy.signal import resample_poly

    data = np.asarray(audio, dtype=np.float32)
    if rate == target or data.shape[0] == 0:
        return data
    factor = gcd(int(rate), int(target))
    return resample_poly(data, int(target) // factor, int(rate) // factor, axis=0).astype(np.float32)


def to_48k(audio: Any, rate: int) -> Any:
    """Model audio at any rate to float32, 48 kHz, shape (frames, channels)."""
    from ..audio.io import SR, as_frames

    return as_frames(resample(audio, rate, SR))


def hf_cache_dir() -> Path:
    """The Hugging Face hub cache, where models stay after their first download."""
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def local_snapshot(model_id: str) -> Path | None:
    """The folder of a model already downloaded to the Hugging Face cache, or None."""
    if Path(model_id).exists():
        return Path(model_id)
    folder = hf_cache_dir() / ("models--" + model_id.replace("/", "--"))
    ref = folder / "refs" / "main"
    if ref.is_file():
        snapshot = folder / "snapshots" / ref.read_text(encoding="utf-8").strip()
        if snapshot.is_dir() and any(snapshot.iterdir()):
            return snapshot
    snapshots = sorted((folder / "snapshots").glob("*"), key=lambda path: path.stat().st_mtime, reverse=True)
    return next((path for path in snapshots if path.is_dir() and any(path.iterdir())), None)


def load_local_first(model_id: str, load_model: Callable[[str], Any]) -> Any:
    """Load a model without contacting Hugging Face when a local copy is there (book2audio).

    A first use downloads the model once. When the local copy is incomplete, the download is allowed.
    """
    if local_snapshot(model_id) is None:
        return load_model(model_id)
    try:
        import huggingface_hub.constants as hub
    except ImportError:
        return load_model(model_id)
    previous = hub.HF_HUB_OFFLINE
    hub.HF_HUB_OFFLINE = True
    try:
        return load_model(model_id)
    except Exception:  # noqa: BLE001 (local copy incomplete: let it download what is missing)
        hub.HF_HUB_OFFLINE = previous
        return load_model(model_id)
    finally:
        hub.HF_HUB_OFFLINE = previous


def mlx_seed(seed: int) -> None:
    """Seed MLX's random generator before a take, so the same seed gives the same take."""
    import mlx.core as mx

    mx.random.seed(int(seed))


def release_mlx_memory() -> None:
    """Free the memory of an unloaded model, so the next engine starts with free RAM."""
    gc.collect()
    try:
        import mlx.core as mx
    except ImportError:
        return
    for clear in (getattr(mx, "clear_cache", None), getattr(getattr(mx, "metal", None), "clear_cache", None)):
        if callable(clear):
            try:
                clear()
            except Exception:  # noqa: BLE001 (best effort only)
                pass
            return


def style_parameter(generate: Callable[..., Any]) -> str | None:
    """The name of a style input of a model's generate(), if it has one.

    Voxtral in mlx-audio takes a preset voice and no style or instruction, so the style is recorded in
    the asset key but not sent. A later version that adds such an input gets it automatically.
    """
    try:
        parameters = inspect.signature(generate).parameters
    except (TypeError, ValueError):
        return None
    return next((name for name in ("instruct", "instruction", "style") if name in parameters), None)


def speak(model: Any, text: str, kwargs: dict[str, Any]) -> Any:
    """Say a text chunk by chunk with an mlx-audio model. Returns 48 kHz float32 audio (frames, 1)."""
    import numpy as np

    parts: list[np.ndarray] = []
    rate = int(getattr(model, "sample_rate", 0) or MODEL_RATE)
    for index, chunk in enumerate(split_text(text)):
        pieces = []
        for result in model.generate(text=chunk, **kwargs):
            pieces.append(np.asarray(result.audio, dtype=np.float32).reshape(-1))
            rate = int(getattr(result, "sample_rate", 0) or rate)
        if index:
            parts.append(np.zeros(int(CHUNK_GAP * rate), dtype=np.float32))
        parts.extend(pieces)
    audio = np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)
    return to_48k(audio, rate)
