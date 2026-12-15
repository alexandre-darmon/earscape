"""The `mlx-whisper` engine: local transcription of takes for the CER eval (PRD 16.1).

`engines.yaml` names it under `stt_eval`, with its model (for example
`mlx-community/whisper-large-v3-turbo`). The language is the story's `lang`. Apple Silicon only:
`uv sync --project engine --extra whisper`. The model is taken from the local Hugging Face cache when
a copy is there, so a render works offline after the first download.

Takes are 48 kHz; Whisper expects 16 kHz mono, so they are downmixed and resampled first.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import EngineError, Request
from .common import local_snapshot, missing_modules, release_mlx_memory, resample

WHISPER_RATE = 16_000


class MlxWhisperEngine:
    id = "mlx-whisper"
    version = "1"
    license = "MIT"
    loads_model = True

    def __init__(self, kind: str = "stt", options: Mapping[str, Any] | None = None):
        if kind != "stt":
            raise EngineError(f"mlx-whisper is an stt engine, it has no '{kind}' kind")
        self.kind = kind
        model = (options or {}).get("model")
        self.model: str | None = str(model) if model and model != "TODO" else None
        self._path: str | None = None

    def available(self) -> tuple[bool, str]:
        if missing_modules(("mlx_whisper",)):
            return False, "mlx_whisper not installed (uv sync --project engine --extra whisper, Apple Silicon only)"
        if not self.model:
            return False, "no model set: give stt_eval.model in engines.yaml"
        return True, "mlx-whisper installed"

    def load(self) -> None:
        import mlx_whisper  # noqa: F401 (fails early when the extra is missing)

        snapshot = local_snapshot(self.model or "")
        self._path = str(snapshot) if snapshot else self.model

    def unload(self) -> None:
        self._path = None
        try:
            from mlx_whisper.transcribe import ModelHolder

            ModelHolder.model = None
            ModelHolder.model_path = None
        except (ImportError, AttributeError):
            pass
        release_mlx_memory()

    def transcribe(self, audio: Any, lang: str, reference: str | None = None) -> str:
        """The words heard in a take. `reference` is ignored: the eval must not see the script."""
        import mlx_whisper
        import numpy as np

        if self._path is None:
            raise EngineError("mlx-whisper: load() was not called")
        from ..audio.io import SR

        data = np.asarray(audio, dtype=np.float32)
        mono = data.mean(axis=1) if data.ndim == 2 else data
        speech = resample(mono, SR, WHISPER_RATE).astype(np.float32)
        result = mlx_whisper.transcribe(
            speech,
            path_or_hf_repo=self._path,
            language=lang.split("-")[0],
            verbose=None,
            condition_on_previous_text=False,
        )
        return str(result.get("text", "")).strip()

    def generate(self, request: Request, seed: int) -> Any:
        raise EngineError("mlx-whisper transcribes audio, it does not generate any")
