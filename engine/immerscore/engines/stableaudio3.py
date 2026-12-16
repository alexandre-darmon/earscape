"""The `stableaudio3` engine: Stability AI's Stable Audio 3 small through mlx-audio (spike S2 desk research).

Read `docs/spikes/s2-desk-research.md` first. This adapter only makes the calls of mlx-audio's own
documentation (`docs/models/music/stable-audio-3.md`) and source (`mlx_audio/music/models/stable_audio_3/`,
release 0.6.11):

    from mlx_audio.music import load
    model = load("mlx-community/stable-audio-3-small-sfx")
    for result in model.generate(text=..., duration=..., steps=8, seed=...):
        result.audio, result.sample_rate   # (samples, 2) clipped to -1..1, 44.1 kHz

- Runtime: mlx-audio on the Mac's GPU, the library the Voxtral engine already uses. Apple Silicon
  only: `uv sync --project engine --extra stableaudio3`. Loaded local-first from the Hugging Face cache.
- Model by kind: `sfx` (sound effects and ambiences) uses `stable-audio-3-small-sfx`, `music` uses
  `stable-audio-3-small-music`. One engine instance serves one kind and loads one model, so
  generate.py loads, uses and unloads them one after the other (one model in memory at a time).
- Prompt: the English prompt only (`prompt_en`, from `en=` or the translation). Seed: the take seed,
  passed to the model (it draws its noise from it). Steps: 8, the documented default.
- Duration: the requested duration (continuous sources 30 s by default, at most 60 s). Small makes at
  most 120 s. A one-shot SFX without `dur` has no requested duration: it is generated at 5 s, then
  its leading and trailing silence is cut, so a `wait` cue does not wait for silence.
- Output: stereo 44.1 kHz, resampled to 48 kHz float32.

Changing STEPS, ONE_SHOT_SECONDS or the trim changes the audio: raise `version` so the asset keys change.

License of the weights: Stability AI Community License (free for non-commercial use, and for commercial
use below USD 1 million of annual revenue after registering with Stability); the text encoder T5Gemma
is under the Gemma Terms of Use. See docs/third-party.md.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base import MODEL_IDS, EngineError, Request
from .common import load_local_first, missing_modules, release_mlx_memory, to_48k

KINDS = ("sfx", "music")
STEPS = 8  # mlx-audio's default and documented value
MAX_SECONDS = 120.0  # Stable Audio 3 small (mlx-audio raises ValueError above it)
ONE_SHOT_SECONDS = 5.0  # a one-shot SFX without dur (spike S2 may tune it; the cue's dur= overrides it)
SAMPLE_RATE = 44_100  # Stable Audio 3's rate, when a result does not say
TRIM_THRESHOLD_DB = -60.0  # silence cut around a one-shot without dur (same threshold as spoken takes in the mix)
INSTALL_HINT = "uv sync --project engine --extra stableaudio3, Apple Silicon only"


class StableAudio3Engine:
    id = "stableaudio3"
    version = "1"
    license = "Stability AI Community License"
    loads_model = True  # the RAM guard of generate.py runs around load()
    needs_prompt_en = True

    def __init__(self, kind: str = "sfx", options: Mapping[str, Any] | None = None):
        if kind not in KINDS:
            raise EngineError(f"stableaudio3 makes {' and '.join(KINDS)}, not '{kind}'")
        self.kind = kind
        self.model = MODEL_IDS[f"stableaudio3-{kind}"]
        self._model: Any = None

    def available(self) -> tuple[bool, str]:
        if missing_modules(("mlx_audio",)):
            return False, f"mlx_audio not installed ({INSTALL_HINT})"
        return True, "mlx-audio installed"

    def load(self) -> None:
        try:
            from mlx_audio.music import load
        except ImportError as exc:
            raise EngineError(f"mlx-audio 0.6.11 or later is needed for Stable Audio 3 ({INSTALL_HINT})") from exc
        self._model = load_local_first(self.model, load)

    def unload(self) -> None:
        self._model = None
        release_mlx_memory()

    def generate(self, request: Request, seed: int) -> Any:
        if self._model is None:
            raise EngineError("stableaudio3: load() was not called")
        if request.kind != self.kind:
            raise EngineError(f"stableaudio3 loaded the {self.kind} model, not the {request.kind} one")
        prompt = (request.prompt_en or "").strip()
        if not prompt:
            raise EngineError('stableaudio3 needs an English prompt (en="..." on the cue)')
        one_shot = request.duration is None or request.duration <= 0
        seconds = ONE_SHOT_SECONDS if one_shot else float(request.duration)
        if seconds > MAX_SECONDS:
            raise EngineError(f"stableaudio3 makes at most {MAX_SECONDS:g} s of audio ({seconds:g} s asked)")
        result = next(iter(self._model.generate(text=prompt, duration=seconds, steps=STEPS, seed=int(seed))))
        rate = int(getattr(result, "sample_rate", 0) or SAMPLE_RATE)
        audio = to_48k(result.audio, rate)
        if one_shot:
            audio = _trim(audio)
        return audio


def _trim(audio: Any) -> Any:
    """Cut the leading and trailing silence of a one-shot. Silence everywhere is a failed generation."""
    from ..audio.io import trim_silence

    trimmed = trim_silence(audio, TRIM_THRESHOLD_DB)
    if trimmed.shape[0] == 0:
        raise EngineError("stableaudio3 returned silence")
    return trimmed
