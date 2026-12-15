"""Engine interface (PRD 13.4.1), the generation request, and the registry that reads engines.yaml.

`engines.yaml` gives the order of engines per kind. The first available engine is used, unless a cue
or a cast member names one. `immerscore --engine fake` or `IMMERSCORE_ENGINE=fake` replaces every
engine by `fake`, so CI and development run without any model.

This module imports no audio library, so `immerscore check` stays fast.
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
}

# Implemented engines, imported only when used.
_FACTORIES = {"fake": "immerscore.engines.fake:FakeEngine"}

# Engines that engines.yaml may list before they exist, with the reason they are unavailable.
_PENDING = {
    "voxtral": "not implemented yet (M2)",
    "chatterbox": "not implemented yet (M2)",
    "file": "not implemented yet (M2)",
    "mlx-whisper": "not implemented yet (M2)",
    "library": "not implemented yet (M3)",
    "ollama": "not implemented yet (M3)",
    "woosh": "not installed, spike S2 pending",
    "stableaudio3": "not installed, spike S2 pending",
    "soulx": "not installed, spike S2 pending",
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
    license: str  # SPDX id or short text, copied into the lock and the manifest

    def available(self) -> tuple[bool, str]:
        """Installed? If not, why."""
        ...

    def load(self) -> None: ...

    def unload(self) -> None: ...

    def generate(self, request: Request, seed: int) -> Audio:
        """float32, 48 kHz, shape (frames, channels), mono or stereo."""
        ...


class UnavailableEngine:
    """Stands for an engine listed in engines.yaml that cannot run here. It says why."""

    version = "0"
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

    def __init__(self, config: Mapping[str, Any] | None = None, forced: str | None = None):
        self.config = dict(config or {})
        self.forced = forced

    @classmethod
    def from_root(cls, root: Path | None, forced: str | None = None) -> EngineRegistry:
        return cls(load_config(root), forced)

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

    def create(self, engine_id: str, kind: str) -> Engine:
        """An engine instance, or an UnavailableEngine that explains why it cannot run."""
        if engine_id in _FACTORIES:
            module_name, class_name = _FACTORIES[engine_id].split(":")
            engine_class = getattr(importlib.import_module(module_name), class_name)
            return engine_class(kind)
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
