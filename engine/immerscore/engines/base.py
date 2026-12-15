"""Engine interface (PRD 13.4.1), the generation request, and the registry that reads engines.yaml.

`engines.yaml` gives the order of engines per kind. The first available engine is used, unless a cue
or a cast member names one. `immerscore --engine fake` or `IMMERSCORE_ENGINE=fake` replaces every
engine by `fake`, so CI and development run without any model.

Every engine has the attributes of `Engine` below, `model` included (its model id, part of the asset
key, or None). Optional attributes, read with getattr by `generate.py`:

- `loads_model` (default True): the RAM guard runs before and after `load()`. False for fake and file.
- `needs_prompt_en` (default True for sfx, music and sing): the engine needs an English prompt (`en=`).
- `needs_reference` (default False): the engine clones a recording (`Request.reference`), as Chatterbox.
- `uses_lang` (default False): the engine sends `Request.lang` to its model, so the asset key holds it.
- `voices(lang) -> list[str]`: preset voice ids for a language, used by `immerscore cast`.

Speech-to-text engines (kind `stt`) have `transcribe(audio, lang, reference=None) -> str` instead of
`generate`. `reference` is the script; only the fake engine uses it (it returns it, so CER is 0 in CI).

This module imports no audio library, so `immerscore check` stays fast. Model libraries are imported
inside `load()`, so importing an engine never needs them; `available()` says what is missing.
"""

from __future__ import annotations

import importlib
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    import numpy as np

    Audio = np.ndarray  # float32, 48 kHz, shape (frames, channels), 1 or 2 channels

KINDS = ("tts", "sfx", "music", "sing", "translate", "stt")
AUDIO_KINDS = ("tts", "sfx", "music", "sing")
CONFIG_KEYS = {"stt": "stt_eval"}  # kind -> key in engines.yaml when they differ
ENV_ENGINE = "IMMERSCORE_ENGINE"
FORCEABLE_ENGINES = ("fake",)

# Model ids of the local engines (docs/decisions.md, spike S3). `doctor` looks for them in the Hugging Face cache.
MODEL_IDS = {
    "voxtral": "mlx-community/Voxtral-4B-TTS-2603-mlx-4bit",
    "chatterbox": "mlx-community/chatterbox-fp16",
    # Stable Audio 3 small, one model per kind (docs/spikes/s2-desk-research.md).
    "stableaudio3-sfx": "mlx-community/stable-audio-3-small-sfx",
    "stableaudio3-music": "mlx-community/stable-audio-3-small-music",
}

# Implemented engines, imported only when used.
_FACTORIES = {
    "fake": "immerscore.engines.fake:FakeEngine",
    "file": "immerscore.engines.file:FileEngine",
    "voxtral": "immerscore.engines.tts_voxtral:VoxtralEngine",
    "chatterbox": "immerscore.engines.tts_chatterbox:ChatterboxEngine",
    "mlx-whisper": "immerscore.engines.stt_mlx_whisper:MlxWhisperEngine",
    "library": "immerscore.engines.library:LibraryEngine",
    "ollama": "immerscore.engines.translate_ollama:OllamaTranslateEngine",
    "stableaudio3": "immerscore.engines.stableaudio3:StableAudio3Engine",
}

# Engines that engines.yaml lists without an adapter yet, with the reason they are unavailable.
# The S2 desk research (docs/spikes/s2-desk-research.md) found no high-confidence Python call for them.
_PENDING = {
    "woosh": "no adapter yet: Woosh runs in its own PyTorch environment, spike S2 on the Mac decides",
    "soulx": "no adapter yet: SoulX-Singer needs a reference voice, lyrics and notes, not a text prompt; "
    "record the humming and use file=",
}


class EngineError(RuntimeError):
    """No engine can serve a request, or the engine configuration is invalid."""


@dataclass(frozen=True)
class Request:
    """Everything an engine needs to generate one asset.

    `kind` is one of KINDS. Spoken lines use `text`, `voice`, `reference` and `style`. Cues use
    `prompt` (story language), `prompt_en` (English prompt for sound and music models) and `duration`.
    `params` holds engine-specific settings, for example `{"cue": "AMBIENCE"}`.
    """

    kind: str
    text: str | None = None
    prompt: str | None = None
    prompt_en: str | None = None
    voice: str | None = None
    reference: str | None = None
    style: str | None = None
    duration: float | None = None
    lang: str = "fr"
    params: Mapping[str, Any] = field(default_factory=dict)


@runtime_checkable
class Engine(Protocol):
    kind: str  # one of KINDS
    id: str  # "voxtral", "woosh", "library", "fake", ...
    version: str  # part of the asset key
    model: str | None  # model id, part of the asset key (None when the engine has no model)
    license: str  # SPDX id or short text, copied into the lock and the manifest

    def available(self) -> tuple[bool, str]:
        """Installed? If not, why."""
        ...

    def load(self) -> None: ...

    def unload(self) -> None: ...

    def generate(self, request: Request, seed: int) -> Audio:
        """float32, 48 kHz, shape (frames, channels), mono or stereo."""
        ...


@runtime_checkable
class SpeechToText(Protocol):
    """A local transcription engine (kind `stt`), used to score takes (PRD 16.1)."""

    kind: str
    id: str
    version: str
    model: str | None
    license: str

    def available(self) -> tuple[bool, str]: ...

    def load(self) -> None: ...

    def unload(self) -> None: ...

    def transcribe(self, audio: Audio, lang: str, reference: str | None = None) -> str:
        """The text heard in 48 kHz audio. `reference` is the script (only the fake engine reads it)."""
        ...


def request_to_dict(request: Request) -> dict[str, Any]:
    """A request as JSON-ready values, for meta.json."""
    return {
        "kind": request.kind,
        "text": request.text,
        "prompt": request.prompt,
        "prompt_en": request.prompt_en,
        "voice": request.voice,
        "reference": request.reference,
        "style": request.style,
        "duration": request.duration,
        "lang": request.lang,
        "params": dict(request.params),
    }


class UnavailableEngine:
    """Stands for an engine listed in engines.yaml that cannot run here. It says why."""

    version = "0"
    model = None
    license = "unknown"

    def __init__(self, engine_id: str, kind: str, reason: str):
        self.id = engine_id
        self.kind = kind
        self.reason = reason

    def available(self) -> tuple[bool, str]:
        return False, self.reason

    def load(self) -> None:
        raise EngineError(f"engine '{self.id}' is unavailable: {self.reason}")

    def unload(self) -> None:
        return None

    def generate(self, request: Request, seed: int) -> Audio:
        raise EngineError(f"engine '{self.id}' is unavailable: {self.reason}")


def load_config(root: Path | None) -> dict[str, Any]:
    """Read engines.yaml from the repository root. Missing file: empty config. Invalid file: EngineError."""
    if root is None or not (root / "engines.yaml").is_file():
        return {}
    import yaml

    try:
        data = yaml.safe_load((root / "engines.yaml").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise EngineError(f"engines.yaml is not valid YAML: {str(exc).splitlines()[0]}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise EngineError("engines.yaml must be a mapping of kinds to engine lists")
    return data


def forced_engine(cli_value: str | None, environ: Mapping[str, str] | None = None) -> str | None:
    """The engine forced for every kind by `--engine` or IMMERSCORE_ENGINE, or None."""
    environ = os.environ if environ is None else environ
    value = cli_value or environ.get(ENV_ENGINE) or None
    if value is not None and value not in FORCEABLE_ENGINES:
        raise EngineError(f"{ENV_ENGINE} or --engine must be one of: {', '.join(FORCEABLE_ENGINES)} (got '{value}')")
    return value


class EngineRegistry:
    """Creates engines in the order of engines.yaml."""

    def __init__(self, config: Mapping[str, Any] | None = None, forced: str | None = None, root: Path | None = None):
        self.config = dict(config or {})
        self.forced = forced
        self.root = Path(root) if root is not None else None  # repository root: engines read paths relative to it

    @classmethod
    def from_root(cls, root: Path | None, forced: str | None = None) -> EngineRegistry:
        return cls(load_config(root), forced, root)

    def order(self, kind: str) -> list[str]:
        """Engine ids for a kind, in the order of engines.yaml. `translate` and `stt` hold one engine."""
        if kind not in KINDS:
            raise EngineError(f"unknown engine kind '{kind}'")
        value = self.config.get(CONFIG_KEYS.get(kind, kind))
        if value is None:
            return ["fake"] if kind in AUDIO_KINDS else []
        if isinstance(value, Mapping):
            engine = value.get("engine")
            return [str(engine)] if engine else []
        if isinstance(value, list):
            return [str(item) for item in value]
        raise EngineError(f"engines.yaml: '{kind}' must be a list of engine ids")

    def options(self, kind: str) -> dict[str, Any]:
        """Settings of a one-engine kind in engines.yaml, for example `{engine: mlx-whisper, model: ...}`."""
        value = self.config.get(CONFIG_KEYS.get(kind, kind))
        return dict(value) if isinstance(value, Mapping) else {}

    def engine_options(self, engine_id: str, kind: str) -> dict[str, Any]:
        """Settings given to an engine: the engine's own section of engines.yaml when it has one (for example
        `library: { path: ... }`), then the kind's settings, plus `root` (the repository root, or None)."""
        own = self.config.get(engine_id)
        options = dict(own) if isinstance(own, Mapping) else {}
        options.update(self.options(kind))
        options["root"] = self.root
        return options

    def create(self, engine_id: str, kind: str) -> Engine:
        """An engine instance, or an UnavailableEngine that explains why it cannot run."""
        if engine_id in _FACTORIES:
            module_name, class_name = _FACTORIES[engine_id].split(":")
            engine_class = getattr(importlib.import_module(module_name), class_name)
            try:
                return engine_class(kind, self.engine_options(engine_id, kind))
            except EngineError as exc:
                return UnavailableEngine(engine_id, kind, str(exc))
        reason = _PENDING.get(engine_id, "unknown engine id")
        return UnavailableEngine(engine_id, kind, reason)

    def candidates(self, kind: str, engine_id: str | None = None) -> list[Engine]:
        """Engines to try in order: the forced one, the named one, or the list of engines.yaml."""
        if self.forced:
            return [self.create(self.forced, kind)]
        ids = [engine_id] if engine_id else self.order(kind)
        return [self.create(item, kind) for item in ids]

    def select(self, kind: str, engine_id: str | None = None) -> Engine:
        """The first available engine for a kind. Raises EngineError with every reason when none is."""
        reasons: list[str] = []
        for engine in self.candidates(kind, engine_id):
            ok, reason = engine.available()
            if ok:
                return engine
            reasons.append(f"{engine.id}: {reason}")
        raise EngineError(f"no available engine for {kind} ({'; '.join(reasons) or 'none configured'})")
