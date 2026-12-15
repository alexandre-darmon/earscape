"""The `ollama` engine (kind `translate`): English prompts for cue descriptions, from a local model (PRD 13.4.2).

Sound and music models take English prompts (13.4.3), while the partition is written in French. The
plan (`plan.py`) asks this engine for the cues whose engine needs English and have no `en=`; the
result is stored in the lock as `prompt_en`, so a description is translated once.

Setup, in engines.yaml:

    translate: { engine: ollama, model: "qwen2.5:7b" }            # any model pulled with `ollama pull`
    translate: { engine: ollama, model: "...", url: "http://localhost:11434" }   # url is optional

It calls Ollama's HTTP API (`POST /api/generate`, temperature 0, fixed seed, no streaming), with the
standard library only. The engine is unavailable, with the reason, when the model is still `TODO`,
when Ollama does not answer, or when the model is not pulled. `unload()` asks Ollama to free the model
(`keep_alive: 0`), so it does not stay in memory while a sound model generates (owner rule, 17.3).
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlparse

from .base import EngineError, Request

DEFAULT_URL = "http://localhost:11434"
CHECK_TIMEOUT_S = 3.0
TRANSLATE_TIMEOUT_S = 120.0  # the first request also loads the model
MAX_PROMPT_CHARS = 300
LANGUAGES = {"fr": "French", "en": "English", "de": "German", "es": "Spanish", "it": "Italian"}

PROMPT = """Translate this {language} description of a sound into English, as a short prompt for a sound \
effect and music generator. Keep every sound detail. Add nothing. Answer with the English prompt only, \
on one line, without quotes.

{language}: {text}
English:"""

_LABEL = re.compile(r"^(english|prompt|translation)\s*:\s*", re.IGNORECASE)
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def request_json(method: str, url: str, payload: dict[str, Any] | None, timeout: float) -> dict[str, Any]:
    """One JSON request. Local URLs bypass any HTTP proxy. Raises OSError or ValueError (tests replace it)."""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    host = urlparse(url).hostname or ""
    handlers = [urllib.request.ProxyHandler({})] if host in _LOCAL_HOSTS else []
    with urllib.request.build_opener(*handlers).open(request, timeout=timeout) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not isinstance(body, dict):
        raise ValueError("Ollama answered with JSON that is not an object")
    return body


def clean_translation(text: str) -> str:
    """The first non-empty line, without a label such as "English:" and without surrounding quotes."""
    for line in str(text).splitlines():
        line = _LABEL.sub("", line.strip()).strip().strip("\"'“”«»").strip()
        if line:
            return " ".join(line.split())[:MAX_PROMPT_CHARS]
    return ""


def _reason(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code}"
    if isinstance(exc, urllib.error.URLError):
        return str(exc.reason)
    return str(exc) or type(exc).__name__


class OllamaTranslateEngine:
    kind = "translate"
    id = "ollama"
    version = "1"
    license = "license of the Ollama model, see docs/third-party.md"
    loads_model = True

    def __init__(self, kind: str = "translate", options: Mapping[str, Any] | None = None):
        if kind != "translate":
            raise EngineError(f"the ollama engine translates cue descriptions, it has no '{kind}' kind")
        options = dict(options or {})
        self.model = str(options.get("model") or "TODO").strip()
        self.url = str(options.get("url") or DEFAULT_URL).rstrip("/")

    def available(self) -> tuple[bool, str]:
        if not self.model or self.model == "TODO":
            return False, (
                "translate.model is TODO in engines.yaml: pull a model with Ollama (ollama pull <model>) and name it"
            )
        try:
            tags = request_json("GET", f"{self.url}/api/tags", None, CHECK_TIMEOUT_S)
        except (OSError, ValueError) as exc:
            return False, f"Ollama does not answer at {self.url} ({_reason(exc)}): start it with 'ollama serve'"
        names = set()
        for item in tags.get("models") or []:
            if isinstance(item, dict):
                names.update(str(item.get(field)) for field in ("name", "model") if item.get(field))
        wanted = {self.model, f"{self.model}:latest"}
        if not names & wanted:
            return False, f"model {self.model} is not in Ollama at {self.url}: run 'ollama pull {self.model}'"
        return True, f"model {self.model} at {self.url}"

    def load(self) -> None:
        """Nothing to do: Ollama loads the model with the first request."""
        return None

    def unload(self) -> None:
        """Ask Ollama to free the model now instead of keeping it for 5 minutes."""
        try:
            request_json("POST", f"{self.url}/api/generate", {"model": self.model, "keep_alive": 0}, CHECK_TIMEOUT_S)
        except (OSError, ValueError):
            pass

    def translate(self, text: str, lang: str = "fr") -> str:
        """The English prompt for a description in the story language. Raises EngineError."""
        language = LANGUAGES.get(lang.split("-")[0].lower(), lang)
        payload = {
            "model": self.model,
            "prompt": PROMPT.format(language=language, text=" ".join(text.split())),
            "stream": False,
            "options": {"temperature": 0, "seed": 0},
        }
        try:
            answer = request_json("POST", f"{self.url}/api/generate", payload, TRANSLATE_TIMEOUT_S)
        except (OSError, ValueError) as exc:
            raise EngineError(f"Ollama at {self.url} failed: {_reason(exc)}") from exc
        if answer.get("error"):
            raise EngineError(f"Ollama: {answer['error']}")
        english = clean_translation(str(answer.get("response") or ""))
        if not english:
            raise EngineError(f"Ollama model {self.model} returned an empty translation")
        return english

    def generate(self, request: Request, seed: int) -> Any:
        raise EngineError("the ollama engine translates text, it makes no audio")
