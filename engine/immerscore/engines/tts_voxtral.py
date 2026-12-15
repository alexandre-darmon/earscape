"""The `voxtral` engine: Mistral's Voxtral TTS through mlx-audio, as in book2audio (spike S3).

- Runtime: `mlx_audio.tts.utils.load_model`, loaded from the local Hugging Face cache when a copy is
  there (`load_local_first`). Apple Silicon only: `uv sync --project engine --extra voxtral`.
- Model: `mlx-community/Voxtral-4B-TTS-2603-mlx-4bit` (about 3.5 GB of RAM).
- Voices: preset ids such as `fr_female` and `fr_male`. The voice also sets the language, so the cast
  voice must match the story language. `voices("fr")` lists them for `immerscore cast`.
- Long text is cut into chunks of at most 350 characters, on sentence ends then commas, joined with
  0.15 s of silence. `mlx.core.random.seed` is set once per take, before the first chunk.
- The model returns 24 kHz audio, resampled to 48 kHz.
- Style: Voxtral in mlx-audio has no style or instruction input. The style (cast style plus line
  direction) is part of the asset key, so changing it makes a new take, but it is not sent to the
  model. If a later mlx-audio version adds an `instruct` or `style` parameter, it is sent.

License of the weights: CC BY-NC 4.0 (non-commercial, PRD 17.7).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import MODEL_IDS, EngineError, Request
from .common import load_local_first, missing_modules, mlx_seed, release_mlx_memory, speak, style_parameter

# Preset voices per language (book2audio voice catalog).
VOICES: dict[str, tuple[str, ...]] = {
    "fr": ("fr_female", "fr_male"),
    "en": ("neutral_female", "neutral_male", "casual_female", "casual_male", "cheerful_female"),
    "es": ("es_female", "es_male"),
    "de": ("de_female", "de_male"),
    "it": ("it_female", "it_male"),
    "pt": ("pt_female", "pt_male"),
    "nl": ("nl_female", "nl_male"),
    "hi": ("hi_female", "hi_male"),
    "ar": ("ar_male",),
}
MODULES = ("mlx_audio", "mistral_common")


class VoxtralEngine:
    id = "voxtral"
    version = "1"
    model = MODEL_IDS["voxtral"]
    license = "CC-BY-NC-4.0"
    loads_model = True
    needs_prompt_en = False

    def __init__(self, kind: str = "tts", options: Mapping[str, Any] | None = None):
        if kind != "tts":
            raise EngineError(f"voxtral is a tts engine, it has no '{kind}' kind")
        self.kind = kind
        self._model: Any = None
        self._style_param: str | None = None

    def available(self) -> tuple[bool, str]:
        missing = missing_modules(MODULES)
        if missing:
            return False, (
                f"{', '.join(missing)} not installed (uv sync --project engine --extra voxtral, Apple Silicon only)"
            )
        return True, "mlx-audio installed"

    def voices(self, lang: str) -> list[str]:
        return list(VOICES.get(lang.split("-")[0].lower(), ()))

    def load(self) -> None:
        from mlx_audio.tts.utils import load_model

        self._model = load_local_first(self.model, load_model)
        self._style_param = style_parameter(self._model.generate)

    def unload(self) -> None:
        self._model = None
        release_mlx_memory()

    def generate(self, request: Request, seed: int) -> Any:
        if self._model is None:
            raise EngineError("voxtral: load() was not called")
        text = (request.text or "").strip()
        if not text:
            raise EngineError("voxtral: nothing to say (empty text)")
        if not request.voice or request.voice == "TODO":
            raise EngineError("voxtral needs a voice id in cast.yaml (for example fr_female)")
        kwargs: dict[str, Any] = {"voice": request.voice}
        if request.style and self._style_param:
            kwargs[self._style_param] = request.style
        mlx_seed(seed)
        return speak(self._model, text, kwargs)
