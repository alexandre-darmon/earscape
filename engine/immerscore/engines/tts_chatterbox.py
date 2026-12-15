"""The `chatterbox` engine: voice cloning from a reference recording, as in book2audio.

A cast member with `reference: voices/bastien.wav` and `engine: chatterbox` is read in the voice of
that recording (`Request.reference`, an absolute path in `assets/`). Only synthetic voices or
recordings of people who agreed in writing (PRD 17.7). The model reads the first seconds of the
recording; book2audio uses about 10 seconds.

- Runtime: mlx-audio, model `mlx-community/chatterbox-fp16` (MIT), loaded local-first.
- The recording is analysed once while the model is loaded (`prepare_conditionals`), then reused.
- Long text is chunked like Voxtral (350 characters), seeded with `mlx.core.random.seed` per take.
- The language code comes from the story; the style is in the asset key but not sent (no style input).
- Chatterbox has no preset voices: `immerscore cast` offers the recordings of `assets/voices/`.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .base import MODEL_IDS, EngineError, Request
from .common import MODEL_RATE, load_local_first, missing_modules, mlx_seed, release_mlx_memory, speak


class ChatterboxEngine:
    id = "chatterbox"
    version = "1"
    model = MODEL_IDS["chatterbox"]
    license = "MIT"
    loads_model = True
    needs_prompt_en = False
    needs_reference = True
    uses_lang = True  # the story language is sent to the model, so it is part of the asset key

    def __init__(self, kind: str = "tts", options: Mapping[str, Any] | None = None):
        if kind != "tts":
            raise EngineError(f"chatterbox is a tts engine, it has no '{kind}' kind")
        self.kind = kind
        self._model: Any = None
        self._conds: dict[str, Any] = {}

    def available(self) -> tuple[bool, str]:
        missing = missing_modules(("mlx_audio",))
        if missing:
            return False, "mlx_audio not installed (uv sync --project engine --extra chatterbox, Apple Silicon only)"
        return True, "mlx-audio installed"

    def voices(self, lang: str) -> list[str]:
        """No preset voice: Chatterbox imitates a recording."""
        return []

    def load(self) -> None:
        from mlx_audio.tts.utils import load_model

        self._model = load_local_first(self.model, load_model)
        self._conds = {}

    def unload(self) -> None:
        self._model = None
        self._conds = {}
        release_mlx_memory()

    def generate(self, request: Request, seed: int) -> Any:
        if self._model is None:
            raise EngineError("chatterbox: load() was not called")
        text = (request.text or "").strip()
        if not text:
            raise EngineError("chatterbox: nothing to say (empty text)")
        if not request.reference or not Path(request.reference).is_file():
            raise EngineError("chatterbox needs a reference recording in assets/ (cast.yaml: reference)")
        kwargs: dict[str, Any] = {"lang_code": request.lang.split("-")[0], "verbose": False}
        reference = str(request.reference)
        if hasattr(self._model, "prepare_conditionals"):
            if reference not in self._conds:  # the recording is analysed once, not for every take
                self._conds[reference] = self._model.prepare_conditionals(reference, MODEL_RATE)
            kwargs["conds"] = self._conds[reference]
        else:  # another version of the library: hand it the recording each time
            kwargs["ref_audio"] = reference
        mlx_seed(seed)
        return speak(self._model, text, kwargs)
