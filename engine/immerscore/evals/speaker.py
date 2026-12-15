"""Speaker consistency (PRD 16.1, warning, SHOULD): every take of one voice sounds like the same person.

Measure: for each cast name that speaks spoken lines or talk clips (plain or rich), the chosen take of
each of its lines goes through a speaker-embedding model. Each take is compared (cosine similarity) with
the mean embedding of the voice's other takes; the value of the voice is its lowest similarity, and
0.75 or more passes. A voice with a single take is not judged.

No speaker-embedding engine exists in this repository yet, so the row is reported as skipped with that
reason. It is a warning row: a skipped warning never stops a render. To add an engine:

1. write a class with `id`, `model`, `available() -> (bool, reason)`, `load()`, `unload()` and
   `embed(audio) -> 1-D vector` (audio: float32, (frames, channels), 48 kHz), and an `__init__(options)`
   that takes its settings from engines.yaml;
2. register it in `ENGINES` below (engine id -> factory);
3. name it in engines.yaml: `speaker_eval: { engine: <id>, model: <model id> }`.

The row then runs, with the RAM guard around the model load. Nothing else changes.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .report import EvalContext, EvalItem

MIN_SIMILARITY = 0.75
CONFIG_KEY = "speaker_eval"
NO_ENGINE = "there is no speaker-embedding engine yet (none is implemented, and engines.yaml has no speaker_eval entry)"

# Engine id -> factory taking the speaker_eval settings of engines.yaml. Empty until an engine exists.
ENGINES: dict[str, Callable[[dict[str, Any]], Any]] = {}


def select_engine(registry: Any) -> tuple[Any | None, str]:
    """The speaker-embedding engine named in engines.yaml (`speaker_eval`), or None and the reason."""
    config = getattr(registry, "config", {}) or {}
    settings = config.get(CONFIG_KEY)
    if not settings:
        return None, NO_ENGINE
    if not isinstance(settings, Mapping) or not settings.get("engine"):
        return None, "engines.yaml: speaker_eval must be a mapping with an engine id"
    engine_id = str(settings["engine"])
    factory = ENGINES.get(engine_id)
    if factory is None:
        return None, f"speaker_eval engine '{engine_id}' is not implemented"
    engine = factory(dict(settings))
    ok, why = engine.available()
    if not ok:
        return None, f"speaker_eval engine '{engine_id}' is not available: {why}"
    return engine, ""


def cosine(a: Any, b: Any) -> float:
    import numpy as np

    left, right = np.asarray(a, dtype=np.float64).ravel(), np.asarray(b, dtype=np.float64).ravel()
    norm = float(np.linalg.norm(left) * np.linalg.norm(right))
    return float(np.dot(left, right) / norm) if norm > 0 else 0.0


def lowest_similarity(vectors: list[Any]) -> tuple[float, int]:
    """(lowest similarity of a vector to the mean of the others, its index). Needs at least two vectors."""
    import numpy as np

    unit = [np.asarray(vector, dtype=np.float64).ravel() for vector in vectors]
    unit = [vector / (np.linalg.norm(vector) or 1.0) for vector in unit]
    scores = []
    for index, vector in enumerate(unit):
        others = np.mean([other for position, other in enumerate(unit) if position != index], axis=0)
        scores.append(cosine(vector, others))
    worst = min(range(len(scores)), key=scores.__getitem__)
    return scores[worst], worst


def speaker_consistency(context: EvalContext) -> list[EvalItem]:
    """One item per voice with two takes or more: its lowest similarity to its other takes."""
    from ..generate import chosen_take
    from .report import EvalItem, EvalSkipped
    from .transcripts import check_free_ram

    engine, reason = select_engine(context.engines)
    if engine is None:
        raise EvalSkipped(reason)
    voices: dict[str, list[tuple[Any, int]]] = {}
    for asset in context.plan.lines():
        take = chosen_take(asset, context.lock, context.cache)
        if take is not None:
            voices.setdefault(asset.who or "?", []).append((asset, take))
    voices = {who: takes for who, takes in voices.items() if len(takes) >= 2}
    if not voices:
        return []
    guarded = getattr(engine, "loads_model", True)
    try:
        if guarded:
            check_free_ram(engine.id, "before loading")
        engine.load()
        if guarded:
            check_free_ram(engine.id, "after loading")
        items = []
        for who, takes in voices.items():
            vectors = [engine.embed(context.cache.read_take(asset.kind, asset.key, take)) for asset, take in takes]
            value, index = lowest_similarity(vectors)
            asset, take = takes[index]
            detail = f"{len(takes)} takes, lowest {asset.ref} take {take}"
            items.append(EvalItem(who, value, value >= MIN_SIMILARITY, detail))
        return items
    finally:
        engine.unload()
