"""`immerscore doctor`: what is installed on this machine, one line per item.

A missing optional item (an engine extra, a model file, ffmpeg before M2) is reported and never
stops the command. Only a missing required item (Python 3.12, the base dependencies, engines.yaml)
gives exit code 1.
"""

from __future__ import annotations

import importlib.util
import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from . import paths
from .engines.base import AUDIO_KINDS, MODEL_IDS, EngineError, EngineRegistry, load_config

BASE_MODULES = (
    "numpy",
    "scipy",
    "soundfile",
    "pyloudnorm",
    "pedalboard",
    "h5py",
    "yaml",
    "jsonschema",
    "psutil",
    "num2words",
)
# Python module of each model extra (pyproject.toml), and the extra that installs it.
EXTRAS = (
    ("mlx_audio", "voxtral or chatterbox or stableaudio3"),
    ("mistral_common", "voxtral"),
    ("mlx_whisper", "whisper"),
)
# API engines and the environment variable that holds their key. None is configured in v0.
API_ENGINE_KEYS: dict[str, str] = {}
MIN_FREE_RAM = 0.20  # owner rule: keep at least 20% of RAM free (PRD 17.3)


@dataclass
class Item:
    status: str  # "OK", "MISSING", "WARN" or "INFO"
    name: str
    detail: str
    required: bool = False

    def format(self) -> str:
        return f"{self.status:<8} {self.name}: {self.detail}"


def run(root: Path | None = None, forced: str | None = None) -> list[Item]:
    """Every check, in the order they are printed. A check that fails becomes a WARN line, never a crash."""
    root = root or paths.find_root() or paths.package_root()
    config: dict = {}
    config_items: list[Item] = []
    try:
        config = load_config(root)
    except EngineError as exc:
        config_items.append(Item("WARN", "engines.yaml", f"cannot read it: {exc}"))
    checks: list[tuple[str, Callable[[], Item | list[Item]]]] = [
        ("python", _python),
        ("uv", _uv),
        ("repository", lambda: _root(root)),
        ("engines.yaml", lambda: config_items),
        ("base dependencies", _base_modules),
        ("ffmpeg", _ffmpeg),
        ("RAM", _ram),
        *((f"extra {module}", partial(_extra, module, extra)) for module, extra in EXTRAS),
        ("models", lambda: _models(config)),
        ("engines", lambda: _engine_order(config, forced, root)),
        ("SOFA file", lambda: _sofa(root, config)),
        ("API keys", lambda: _api_keys(config)),
    ]
    items: list[Item] = []
    for name, check in checks:
        items += _safe(name, check)
    if forced:
        items.append(Item("INFO", "forced engine", f"{forced} for every kind (--engine or IMMERSCORE_ENGINE)"))
    return items


def _safe(name: str, check: Callable[[], Item | list[Item]]) -> list[Item]:
    try:
        result = check()
    except Exception as exc:  # noqa: BLE001 (doctor reports a problem, it never stops on one)
        return [Item("WARN", name, f"check failed: {exc}")]
    return result if isinstance(result, list) else [result]


def _python() -> Item:
    version = platform.python_version()
    if sys.version_info[:2] == (3, 12):
        return Item("OK", "python", version, required=True)
    return Item("MISSING", "python", f"{version} found, 3.12 expected (uv python install 3.12)", required=True)


def _uv() -> Item:
    uv = shutil.which("uv")
    if not uv:
        return Item("MISSING", "uv", "not found (https://docs.astral.sh/uv/ to install it)")
    try:
        output = subprocess.run([uv, "--version"], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        return Item("WARN", "uv", f"found at {uv} but '--version' failed: {exc}")
    return Item("OK", "uv", output or uv)


def _root(root: Path | None) -> Item:
    if root is None:
        return Item("MISSING", "engines.yaml", "not found in this folder or its parents", required=True)
    return Item("OK", "repository", str(root), required=True)


def _base_modules() -> Item:
    missing = [name for name in BASE_MODULES if importlib.util.find_spec(name) is None]
    if missing:
        return Item(
            "MISSING", "base dependencies", f"{', '.join(missing)} (run uv sync --project engine)", required=True
        )
    return Item("OK", "base dependencies", "all importable")


def _ffmpeg() -> list[Item]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return [Item("MISSING", "ffmpeg", "not found; render needs it from M2 (brew install ffmpeg)")]
    items = [Item("OK", "ffmpeg", ffmpeg)]
    try:
        encoders = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        items.append(Item("WARN", "AAC encoder", f"cannot list ffmpeg encoders: {exc}"))
        return items
    if " aac_at " in encoders:
        items.append(Item("OK", "AAC encoder", "aac_at (Apple)"))
    elif " aac " in encoders:
        items.append(Item("OK", "AAC encoder", "aac (aac_at not available, ffmpeg's own encoder is used)"))
    else:
        items.append(Item("MISSING", "AAC encoder", "neither aac_at nor aac is in this ffmpeg"))
    return items


def _ram() -> Item:
    import psutil

    memory = psutil.virtual_memory()
    total, free = memory.total / 1e9, memory.available / 1e9
    share = memory.available / memory.total if memory.total else 0.0
    detail = f"{total:.1f} GB total, {free:.1f} GB free ({share:.0%})"
    if share < MIN_FREE_RAM:
        return Item("WARN", "RAM", f"{detail}: below the 20% rule, close apps before a render")
    return Item("OK", "RAM", f"{detail}: the 20% rule is met")


def _extra(module: str, extra: str) -> Item:
    if importlib.util.find_spec(module) is not None:
        return Item("OK", f"extra {module}", "installed")
    hint = f"not installed (uv sync --project engine --extra {extra.split(' or ')[0]}, Apple Silicon only)"
    return Item("MISSING", f"extra {module}", hint)


def _hf_cache() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def _models(config: dict) -> list[Item]:
    models = dict(MODEL_IDS)
    stt = config.get("stt_eval")
    if isinstance(stt, dict) and stt.get("model") and stt.get("model") != "TODO":
        models[str(stt.get("engine", "stt"))] = str(stt["model"])
    cache = _hf_cache()
    items = []
    for engine, model in models.items():
        folder = cache / f"models--{model.replace('/', '--')}" / "snapshots"
        if folder.is_dir() and any(folder.iterdir()):
            items.append(Item("OK", f"model {engine}", f"{model} in the Hugging Face cache"))
        else:
            items.append(Item("MISSING", f"model {engine}", f"{model} not downloaded yet (fetched on first use)"))
    return items


def _engine_order(config: dict, forced: str | None, root: Path | None = None) -> list[Item]:
    """The engine each kind uses, and why the others are skipped. `file` is never chosen from the list:
    it only serves cues with `file=` (docs/decisions.md, "The file engine is never chosen automatically")."""
    registry = EngineRegistry(config, forced, root)
    items = []
    for kind in AUDIO_KINDS:
        try:
            engines = registry.candidates(kind)
        except EngineError as exc:
            items.append(Item("WARN", f"engines {kind}", str(exc)))
            continue
        parts, chosen = [], None
        for engine in engines:
            if engine.id == "file":
                parts.append("file (only for cues with file=)")
                continue
            ok, reason = engine.available()
            parts.append(f"{engine.id} ({'ok' if ok else reason})")
            if ok and chosen is None:
                chosen = engine.id
        status = "OK" if chosen else "MISSING"
        items.append(Item(status, f"engines {kind}", f"uses {chosen or 'nothing'}; order: {', '.join(parts)}"))
    items.append(_translate(registry))
    return items


def _translate(registry: EngineRegistry) -> Item:
    """The cue translation engine (optional: without it, cues for sound models need en=)."""
    if registry.forced:
        return Item("INFO", "engines translate", f"not used: the {registry.forced} engine needs no English prompt")
    order = registry.order("translate")
    if not order:
        return Item("INFO", "engines translate", "none configured; cues for sound models need en=")
    engine = registry.create(order[0], "translate")
    ok, reason = engine.available()
    if ok:
        return Item("OK", "engines translate", f"{engine.id}: {reason}")
    return Item("INFO", "engines translate", f"{engine.id} unavailable: {reason}; cues for sound models need en=")


def _sofa(root: Path | None, config: dict) -> Item:
    from .hrtf import find_sofa

    status, _, detail = find_sofa(root, config)
    return Item(status, "SOFA file", detail)


def _api_keys(config: dict) -> list[Item]:
    listed = set()
    for value in config.values():
        if isinstance(value, list):
            listed.update(str(item) for item in value)
        elif isinstance(value, dict) and value.get("engine"):
            listed.add(str(value["engine"]))
    items = []
    for engine, variable in API_ENGINE_KEYS.items():
        if engine in listed:
            status = "OK" if os.environ.get(variable) else "MISSING"
            items.append(
                Item(status, f"API key {engine}", f"{variable} {'is set' if status == 'OK' else 'is not set'}")
            )
    if not items:
        items.append(Item("INFO", "API keys", "no API engine is configured in engines.yaml"))
    return items


def fetch_assets(root: Path | None = None, say: Callable[[str], None] = print) -> int:
    """`doctor --fetch-assets`: download the SOFA file of the hrtf spatializer into .cache/ (hrtf.py).

    Prints the line to put in engines.yaml. Returns the exit code: 0, or 1 when the download or the
    check fails.
    """
    from .hrtf import DATASET, LICENSE, HrtfError, engines_yaml_value
    from .hrtf import fetch_assets as fetch

    root = root or paths.find_root() or paths.package_root()
    if root is None:
        say("fetch-assets: engines.yaml not found in this folder or its parents: run it from the repository")
        return 1
    try:
        path = fetch(root, say=say)
    except HrtfError as exc:
        say(f"fetch-assets: {exc}")
        return 1
    value = engines_yaml_value(root, path)
    say(f"fetch-assets: {DATASET}, license {LICENSE} (docs/third-party.md)")
    say("fetch-assets: to use it, set in engines.yaml:")
    say(f"  spatial: {{ mode: hrtf, sofa: {value} }}")
    return 0
