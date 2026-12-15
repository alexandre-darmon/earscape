"""`immerscore eval <story> --talk`: the golden set of the talk scenes against /api/talk (PRD 16.2).

Usage (the command line does this):

    from immerscore.evals.talk import TalkEvalOptions, run_talk_eval
    run = run_talk_eval(Path("stories/ep00-la-crue"), TalkEvalOptions(endpoint="http://localhost:3000"))
    run.exit_code      # 0, or 1 with strict=True when the thresholds are missed

Without an endpoint, the golden set is only validated against the story, so the owner can check a
file while labeling it.

**Golden set.** `stories/<id>/talk-golden.jsonl`, one JSON object per line, in the format of
spec/talk-golden.example.jsonl: `id`, `talk` (a talk node), `flags`, `history`, `input`, `expected`.

- `flags` are the true flags at the moment the player says `input`: the flags the player sends to
  /api/talk and the flags that decide `requires` and `else` for this input.
- `history` lists the intents of the earlier turns of the same talk. Each one becomes an input (the
  first example of that intent) and the id of the reply it plays (the server reads the reply's text
  in the published manifest, web/lib/server/contract.ts). The history is replayed with score/talk.py
  from `flags`, so a history intent whose `requires` is false plays its `else` reply.
  The history must agree with `flags`: an intent of the history that sets a flag needs that flag in
  `flags` (open_question sets need_found), and it must not end the talk. `off_topic` and
  `not_understood` cannot be in a history, because they have no example to say.
- `expected` is the intent after `requires` and `else`, as the runner compares it: an intent id of
  the talk, `off_topic` or `not_understood`. The loader refuses a value that these flags make
  impossible (fit_proposal with no flag becomes generic_proposal).

**Run.** One session is opened with POST /api/session and an EVAL token (dry-run testers, outside the
A/B balance). Each case is one POST /api/talk, multipart with `text` and `meta` (JSON: story_id, node,
turn, flags, history), sent one after the other with a small delay. The answer's intent goes through
the turn algorithm of score/talk.py (`requires`, `else`, `not_understood` once per talk) and the result
is compared with `expected`. A call that fails, an answer that cannot be read, an unknown intent and an
answer with `fallback: true` (the provider failed, the player shows the tap options) are not measured:
they count as wrong in the accuracy and the run cannot pass.

**Metrics.** Accuracy over every case; confusion matrix per talk (rows expected, columns predicted
after requires and else); critical errors: a measured case whose expected or predicted intent has
`critical: true` and the two differ. `off_topic` and `not_understood` are built in and never critical
themselves, so off_topic predicted for fit_proposal is critical (fit_proposal is), not_understood
predicted for off_topic is not. Fallback count; latency p50 and p95 (nearest rank) of the server's
`latency_ms.total` and `latency_ms.llm` and of the client round trip; estimated cost per 100 turns
from the answers' `usage` and the prices given per million tokens (chat model only: a text input uses
no speech-to-text). Thresholds: accuracy at least 90% for the whole set and for each talk, and 0
critical errors. The report goes to docs/tests/talk-eval-<YYYY-MM-DD>[-<label>].md when the golden file
is under stories/ (committed), else to .cache/immerscore/talk-eval/ (not committed): it quotes the input
of every failed case, and real transcripts stay out of git (PRD 21 Q38).
"""

from __future__ import annotations

import json
import math
import re
import secrets
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .. import paths
from ..score.model import Story, Talk
from ..score.talk import NOT_UNDERSTOOD, OFF_TOPIC, TalkError, TalkRules, TalkState

GOLDEN_FILE = "talk-golden.jsonl"
FIELDS = ("id", "talk", "flags", "history", "input", "expected")
ACCURACY_THRESHOLD = 0.90
MIN_CASES_PER_TALK = 40
MIN_CASES_PER_INTENT = 4
MIN_OFF_TOPIC = 5
MIN_WORDS = 2
MAX_INPUT_CHARS = 500  # TALK_MAX_TEXT_CHARS of web/lib/server/contract.ts
DEFAULT_DELAY_S = 0.5
TIMEOUT_S = 20.0
RETRIES_ON_429 = 3
MAX_RETRY_WAIT_S = 70.0
DEFAULT_RETRY_WAIT_S = 10.0  # a 429 without Retry-After
MAX_ERROR_TEXT = 200
BYPASS_VARIABLE = "VERCEL_AUTOMATION_BYPASS_SECRET"
BYPASS_HEADER = "x-vercel-protection-bypass"
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
_LABEL = re.compile(r"[^a-z0-9]+")

Say = Callable[[str], None]


class TalkEvalError(RuntimeError):
    """The talk eval cannot run. The message says why and what to do."""


# Golden set ---------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class GoldenCase:
    id: str
    talk: str
    flags: tuple[str, ...]
    history: tuple[str, ...]
    input: str
    expected: str
    line: int


@dataclass(frozen=True)
class GoldenFinding:
    """One problem of the golden file, printed as `talk-golden.jsonl:12: error: ...`."""

    file: str
    line: int | None
    level: str  # "error" or "warning"
    message: str

    def format(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{where}: {self.level}: {self.message}"


@dataclass
class GoldenSet:
    file: str
    cases: list[GoldenCase] = field(default_factory=list)
    findings: list[GoldenFinding] = field(default_factory=list)

    @property
    def errors(self) -> list[GoldenFinding]:
        return [item for item in self.findings if item.level == "error"]

    @property
    def warnings(self) -> list[GoldenFinding]:
        return [item for item in self.findings if item.level == "warning"]


def talk_nodes(story: Story) -> dict[str, Talk]:
    return {node_id: node for node_id, node in story.nodes.items() if isinstance(node, Talk)}


def rules_for(story: Story, talk: Talk) -> TalkRules:
    return TalkRules.from_node(talk, story.front.flags)


def load_golden(path: Path, story: Story) -> GoldenSet:
    """Read and validate a golden file. Raises TalkEvalError when it cannot be read."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise TalkEvalError(f"cannot read the golden set {path}: {exc}") from exc
    return parse_golden(text, story, path.name)


def parse_golden(text: str, story: Story, file: str = GOLDEN_FILE) -> GoldenSet:
    """Validate every line against the story, then check the coverage that PRD 16.2 asks for."""
    golden = GoldenSet(file=file)
    talks = talk_nodes(story)
    first_line_of_id: dict[str, int] = {}
    first_line_of_input: dict[tuple[str, str], int] = {}
    examples = {
        (talk_id, normalize_text(example)): intent.id
        for talk_id, talk in talks.items()
        for intent in talk.intents
        for example in intent.examples
    }
    for number, raw in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        if not raw.strip():
            continue
        problems: list[tuple[str, str]] = []
        case = _read_case(raw, story, talks, problems)
        for level, message in problems:
            golden.findings.append(GoldenFinding(file, number, level, message))
        if case is None:
            continue
        case = replace(case, line=number)
        if case.id in first_line_of_id:
            golden.findings.append(
                GoldenFinding(
                    file, number, "error", f"duplicate id '{case.id}' (first on line {first_line_of_id[case.id]})"
                )
            )
            continue
        first_line_of_id[case.id] = number
        key = (case.talk, normalize_text(case.input))
        if key in examples:
            golden.findings.append(
                GoldenFinding(
                    file,
                    number,
                    "warning",
                    f"input copies an example of intent {examples[key]}: the golden set should test new phrasings",
                )
            )
        if key in first_line_of_input:
            golden.findings.append(
                GoldenFinding(file, number, "warning", f"same input as line {first_line_of_input[key]}")
            )
        first_line_of_input.setdefault(key, number)
        golden.cases.append(case)
    if not golden.cases and not golden.errors:
        golden.findings.append(GoldenFinding(file, None, "error", "the golden set has no case"))
    if not golden.errors:
        golden.findings.extend(_coverage_warnings(file, talks, golden.cases))
    return golden


def _read_case(raw: str, story: Story, talks: Mapping[str, Talk], problems: list[tuple[str, str]]) -> GoldenCase | None:
    """One line as a GoldenCase (line 0, set by the caller), or None. Problems are appended."""

    def error(message: str) -> None:
        problems.append(("error", message))

    try:
        data = json.loads(raw)
    except ValueError as exc:
        error(f"not valid JSON: {getattr(exc, 'msg', exc)} (column {getattr(exc, 'colno', '?')})")
        return None
    if not isinstance(data, dict):
        error("a case must be a JSON object")
        return None
    for name in data:
        if name not in FIELDS:
            error(f"unknown field '{name}' (fields: {', '.join(FIELDS)})")
    missing = [name for name in FIELDS if name not in data]
    if missing:
        error(f"missing field {', '.join(repr(name) for name in missing)}")
        return None
    case_id, talk_id, flags, history = data["id"], data["talk"], data["flags"], data["history"]
    text, expected = data["input"], data["expected"]
    if not isinstance(case_id, str) or not case_id.strip():
        error("'id' must be a non-empty string")
    if not isinstance(text, str) or not text.strip():
        error("'input' must be a non-empty string")
    elif word_count(text) < MIN_WORDS:
        problems.append(("warning", "input has fewer than 2 words: /api/talk answers not_understood (PRD 15.1)"))
    elif len(text.strip()) > MAX_INPUT_CHARS:
        problems.append(("warning", f"input has more than {MAX_INPUT_CHARS} characters: /api/talk refuses it"))
    if not _is_string_list(flags):
        error("'flags' must be a list of flag names")
    if not _is_string_list(history):
        error("'history' must be a list of intent ids")
    if not isinstance(expected, str):
        error("'expected' must be an intent id, off_topic or not_understood")
    talk = talks.get(talk_id) if isinstance(talk_id, str) else None
    if talk is None:
        known = ", ".join(sorted(talks)) or "none"
        error(f"unknown talk '{talk_id}' (talk nodes of the story: {known})")
    if problems and any(level == "error" for level, _ in problems):
        return None
    assert talk is not None
    declared = set(story.front.flags)
    for flag in flags:
        if flag not in declared:
            error(f"unknown flag '{flag}' (declared: {', '.join(story.front.flags) or 'none'})")
    if len(set(flags)) != len(flags):
        error("a flag is listed twice in 'flags'")
    intent_ids = [intent.id for intent in talk.intents]
    for intent_id in history:
        if intent_id in (OFF_TOPIC, NOT_UNDERSTOOD):
            error(f"history: {intent_id} cannot be replayed (it has no example); use the intents of talk {talk.id}")
        elif intent_id not in intent_ids:
            error(f"history: '{intent_id}' is not an intent of talk {talk.id} ({', '.join(intent_ids)})")
    if expected not in (*intent_ids, OFF_TOPIC, NOT_UNDERSTOOD):
        error(f"expected '{expected}' is not an intent of talk {talk.id}, off_topic or not_understood")
    if any(level == "error" for level, _ in problems):
        return None
    case = GoldenCase(case_id, talk.id, tuple(flags), tuple(history), text, expected, 0)
    rules = rules_for(story, talk)
    try:
        _, state = build_history(talk, rules, case)
        possible = possible_intents(rules, case.flags)
    except (TalkError, ValueError) as exc:
        error(f"history cannot be replayed: {exc}")
        return None
    if state.ended:
        error(f"history ends the talk ({_end_reason(state, rules)}): the input would never be sent")
        return None
    added = sorted(set(state.flags) - set(case.flags))
    removed = sorted(set(case.flags) - set(state.flags))
    if added:
        error(f"history sets {', '.join(added)}: add it to 'flags', the flags when the player says the input")
    if removed:
        error(f"history unsets {', '.join(removed)}: remove it from 'flags'")
    if expected not in possible:
        intent = talk.intent(expected)
        becomes = rules.resolve(expected, case.flags)[0]
        requires = intent.requires if intent else ""
        error(
            f"expected {expected} cannot happen with these flags: "
            f"its requires ({requires}) is false, so it becomes {becomes}"
        )
    if any(level == "error" for level, _ in problems):
        return None
    return case


def _end_reason(state: TalkState, rules: TalkRules) -> str:
    if state.turn >= rules.max_turns:
        return f"max_turns {rules.max_turns} reached, outcome {state.outcome}"
    return f"outcome {state.outcome}"


def _is_string_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _coverage_warnings(file: str, talks: Mapping[str, Talk], cases: list[GoldenCase]) -> list[GoldenFinding]:
    """PRD 16.2: at least 40 cases per talk scene, every intent at least 4 times, 5 off_topic inputs."""
    findings = []
    for talk_id, talk in talks.items():
        expected = Counter(case.expected for case in cases if case.talk == talk_id)
        total = sum(expected.values())
        if total == 0:
            findings.append(GoldenFinding(file, None, "warning", f"talk {talk_id} has no case"))
            continue
        if total < MIN_CASES_PER_TALK:
            findings.append(
                GoldenFinding(
                    file, None, "warning", f"talk {talk_id} has {_cases(total)}, PRD 16.2 asks for at least 40"
                )
            )
        for intent in talk.intents:
            if expected[intent.id] < MIN_CASES_PER_INTENT:
                findings.append(
                    GoldenFinding(
                        file,
                        None,
                        "warning",
                        f"talk {talk_id}: {intent.id} is expected in {_cases(expected[intent.id])}, "
                        f"PRD 16.2 asks for at least 4",
                    )
                )
        if expected[OFF_TOPIC] < MIN_OFF_TOPIC:
            findings.append(
                GoldenFinding(
                    file,
                    None,
                    "warning",
                    f"talk {talk_id}: off_topic is expected in {_cases(expected[OFF_TOPIC])}, "
                    "PRD 16.2 asks for at least 5",
                )
            )
    return findings


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def _cases(count: int) -> str:
    return _plural(count, "case")


def possible_intents(rules: TalkRules, flags: Iterable[str]) -> set[str]:
    """Every intent the runner can end with for these flags: each intent after `requires` and `else`."""
    flags = list(flags)
    return {rules.resolve(intent_id, flags)[0] for intent_id in rules.intents} | {OFF_TOPIC, NOT_UNDERSTOOD}


def normalize_text(text: str) -> str:
    """Lowercase, typographic apostrophes made straight, punctuation removed: to spot copied examples."""
    text = unicodedata.normalize("NFC", text).casefold().replace("\u2019", "'")
    text = "".join(char if char.isalnum() or char == "'" else " " for char in text)
    return " ".join(text.split())


def word_count(text: str) -> int:
    return sum(1 for word in text.split() if any(char.isalnum() for char in word))


def build_history(talk: Talk, rules: TalkRules, case: GoldenCase) -> tuple[list[dict[str, str]], TalkState]:
    """The conversation before the input: one {input, reply} per history intent, and the state after it.

    The input is the first example of the intent; the reply is the id of the reply the turn algorithm
    plays for it with the case's flags (its `else` reply when its `requires` is false), as the player
    sends it (TalkHistoryItem in web/lib/server/contract.ts).
    """
    state = rules.start(case.flags)
    history = []
    for intent_id in case.history:
        intent = talk.intent(intent_id)
        if intent is None or not intent.examples:
            raise ValueError(f"intent '{intent_id}' has no example to say")
        state, step = rules.step(state, intent_id)
        history.append({"input": intent.examples[0], "reply": step.reply})
    return history, state


# HTTP client --------------------------------------------------------------------------------------------------


class TalkApiError(Exception):
    """A call to the web app failed. The message is short and never holds a token."""


def encode_multipart(fields: Mapping[str, str]) -> tuple[bytes, str]:
    """A multipart/form-data body of text fields, as a browser's FormData sends them (no file, no type)."""
    while True:
        boundary = "----immerscore" + secrets.token_hex(12)
        if not any(boundary in value for value in fields.values()):
            break
    body = b""
    for name, value in fields.items():
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += value.encode("utf-8") + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def display_url(url: str) -> str:
    """The endpoint without user, password, query or fragment, which can hold secrets."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parts.port}" if parts.port else host
    return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))


def check_endpoint(url: str) -> str:
    """The base URL of the web app. `.../api/talk` is accepted. Plain http only for this machine."""
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise TalkEvalError(f"--endpoint must be an http or https URL, for example http://localhost:3000 (got '{url}')")
    if parts.scheme == "http" and parts.hostname not in _LOCAL_HOSTS:
        raise TalkEvalError("--endpoint must use https unless it is this machine: the test token would travel in clear")
    path = parts.path.rstrip("/")
    for suffix in ("/api/talk", "/api/session", "/api"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
            break
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, ""))


class TalkClient:
    """POST /api/session and /api/talk with the standard library. Never prints the token."""

    def __init__(
        self,
        endpoint: str,
        token: str,
        *,
        bypass: str | None = None,
        timeout: float = TIMEOUT_S,
        sleep: Callable[[float], None] = time.sleep,
        say: Say | None = None,
    ):
        self.endpoint = check_endpoint(endpoint)
        self.token = token
        self.bypass = bypass
        self.timeout = timeout
        self.sleep = sleep
        self.say = say
        self.session_id: str | None = None
        host = urlsplit(self.endpoint).hostname or ""
        handlers = [urllib.request.ProxyHandler({})] if host in _LOCAL_HOSTS else []
        self.opener = urllib.request.build_opener(*handlers)

    def url(self, route: str) -> str:
        parts = urlsplit(self.endpoint)
        return urlunsplit((parts.scheme, parts.netloc, parts.path + route, parts.query, ""))

    def create_session(self) -> str:
        body = json.dumps({"platform": "desktop"}).encode("utf-8")
        data, _ = self._post("/api/session", body, "application/json")
        session_id = data.get("session_id")
        if not isinstance(session_id, str) or not session_id:
            raise TalkApiError("POST /api/session answered without a session_id")
        self.session_id = session_id
        return session_id

    def talk(self, text: str, meta: Mapping[str, Any]) -> tuple[dict[str, Any], float]:
        """One turn as text. Returns the JSON answer and the round trip in milliseconds."""
        body, content_type = encode_multipart({"text": text, "meta": json.dumps(meta, ensure_ascii=False)})
        return self._post("/api/talk", body, content_type)

    def _headers(self, content_type: str) -> dict[str, str]:
        headers = {
            "Content-Type": content_type,
            "Accept": "application/json",
            "User-Agent": "immerscore-talk-eval",
            "x-earscape-token": self.token,
        }
        if self.session_id:
            headers["x-earscape-session"] = self.session_id
        if self.bypass:
            headers[BYPASS_HEADER] = self.bypass
        return headers

    def _post(self, route: str, body: bytes, content_type: str) -> tuple[dict[str, Any], float]:
        for attempt in range(RETRIES_ON_429 + 1):
            request = urllib.request.Request(
                self.url(route), data=body, method="POST", headers=self._headers(content_type)
            )
            start = time.perf_counter()
            try:
                with self.opener.open(request, timeout=self.timeout) as response:
                    raw = response.read()
                elapsed = (time.perf_counter() - start) * 1000
            except urllib.error.HTTPError as exc:
                wait = _retry_after(exc)
                if exc.code == 429 and wait is not None and attempt < RETRIES_ON_429:
                    if self.say:
                        self.say(f"talk eval: {route} is rate limited, waiting {wait:g} s")
                    self.sleep(wait)
                    continue
                raise TalkApiError(f"POST {route}: HTTP {exc.code}{_error_detail(exc)}") from None
            except TimeoutError:
                raise TalkApiError(f"POST {route}: no answer within {self.timeout:g} s") from None
            except urllib.error.URLError as exc:
                raise TalkApiError(f"POST {route}: cannot connect ({_short(str(exc.reason))})") from None
            except OSError as exc:
                raise TalkApiError(f"POST {route}: {_short(str(exc) or type(exc).__name__)}") from None
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise TalkApiError(f"POST {route}: the answer is not JSON") from None
            if not isinstance(data, dict):
                raise TalkApiError(f"POST {route}: the answer is not a JSON object")
            return data, elapsed
        raise TalkApiError(f"POST {route}: still rate limited after {RETRIES_ON_429} waits")  # pragma: no cover


def _retry_after(exc: urllib.error.HTTPError) -> float | None:
    """Seconds to wait from a Retry-After header (seconds only), when it is short enough to wait."""
    value = (exc.headers.get("Retry-After") or "").strip() if exc.headers else ""
    try:
        seconds = float(value) if value else DEFAULT_RETRY_WAIT_S
    except ValueError:
        return None
    return seconds if 0 <= seconds <= MAX_RETRY_WAIT_S else None


def _error_detail(exc: urllib.error.HTTPError) -> str:
    """`: <error> (<message>)` from the JSON error body of the web app, cut short."""
    try:
        data = json.loads(exc.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    code, message = data.get("error"), data.get("message")
    detail = str(code) if code else ""
    if message:
        detail = f"{detail} ({message})" if detail else str(message)
    return f": {_short(detail)}" if detail else ""


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_ERROR_TEXT else text[: MAX_ERROR_TEXT - 3] + "..."


# Running the cases --------------------------------------------------------------------------------------------


@dataclass
class CaseResult:
    case: GoldenCase
    raw: str | None = None  # the intent /api/talk returned
    predicted: str | None = None  # after requires and else (score/talk.py)
    else_applied: bool = False
    critical: bool = False
    error: str | None = None  # the call failed or the answer cannot be used
    fallback: bool = False
    reason: str | None = None  # `reason` of the answer, for example llm_failed on a fallback
    transcript: str | None = None
    quote: str | None = None
    confidence: float | None = None
    latency_total: float | None = None
    latency_llm: float | None = None
    round_trip: float | None = None
    usage: dict[str, Any] | None = None

    @property
    def measured(self) -> bool:
        return self.error is None and not self.fallback and self.predicted is not None

    @property
    def correct(self) -> bool:
        return self.measured and self.predicted == self.case.expected

    @property
    def column(self) -> str:
        """Column of the confusion matrix."""
        if self.fallback:
            return "(fallback)"
        if self.error is not None or self.predicted is None:
            return "(error)"
        return self.predicted


def meta_for(story: Story, case: GoldenCase, history: list[dict[str, str]], state: TalkState) -> dict[str, Any]:
    """The `meta` field of /api/talk (PRD 14.7): what the player would send at this turn."""
    return {
        "story_id": story.front.id,
        "node": case.talk,
        "turn": state.turn,
        "flags": sorted(case.flags),
        "history": history,
    }


def classify_case(story: Story, case: GoldenCase, client: TalkClient) -> CaseResult:
    """Send one case and apply the turn algorithm to the answer."""
    talk = talk_nodes(story)[case.talk]
    rules = rules_for(story, talk)
    history, state = build_history(talk, rules, case)
    result = CaseResult(case=case)
    try:
        data, result.round_trip = client.talk(case.input, meta_for(story, case, history, state))
    except TalkApiError as exc:
        result.error = str(exc)
        return result
    _read_answer(data, result)
    if result.error is not None or result.fallback:
        return result
    assert result.raw is not None
    valid = {*rules.intents, OFF_TOPIC, NOT_UNDERSTOOD}
    if result.raw not in valid:
        result.error = f"unknown intent '{_short(result.raw)}' (the server should map it to off_topic)"
        return result
    _, step = rules.step(state, result.raw)
    result.predicted, result.else_applied = step.intent, step.else_applied
    critical = {intent.id for intent in talk.intents if intent.critical}
    result.critical = result.predicted != case.expected and bool({result.predicted, case.expected} & critical)
    return result


def _read_answer(data: Mapping[str, Any], result: CaseResult) -> None:
    """Fill the result from the JSON answer of /api/talk; a missing intent is an error."""
    result.fallback = data.get("fallback") is True
    intent = data.get("intent")
    if isinstance(intent, str) and intent:
        result.raw = intent
    elif not result.fallback:
        result.error = "the answer has no intent"
    for name in ("transcript", "quote", "reason"):
        value = data.get(name)
        if isinstance(value, str):
            setattr(result, name, value)
    result.confidence = _number(data.get("confidence"))
    latency = data.get("latency_ms")
    if isinstance(latency, Mapping):
        result.latency_total = _number(latency.get("total"))
        result.latency_llm = _number(latency.get("llm"))
    usage = data.get("usage")
    if isinstance(usage, Mapping):
        result.usage = {
            "model": usage.get("model") if isinstance(usage.get("model"), str) else None,
            "prompt_tokens": _count(usage.get("prompt_tokens")),
            "completion_tokens": _count(usage.get("completion_tokens")),
        }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def _count(value: Any) -> int | None:
    number = _number(value)
    return int(number) if number is not None and number >= 0 else None


# Metrics ------------------------------------------------------------------------------------------------------


@dataclass
class Latency:
    count: int
    p50: float | None
    p95: float | None


@dataclass
class TalkAccuracy:
    talk: str
    cases: int
    correct: int

    @property
    def accuracy(self) -> float:
        return self.correct / self.cases if self.cases else 0.0


@dataclass
class TalkMetrics:
    cases: int
    correct: int
    critical: list[CaseResult]
    not_measured: list[CaseResult]
    fallbacks: int
    per_talk: list[TalkAccuracy]
    latency: dict[str, Latency]
    cost_per_100: float | None
    cost_note: str
    tokens_per_turn: tuple[float, float] | None
    models: list[str]

    @property
    def accuracy(self) -> float:
        return self.correct / self.cases if self.cases else 0.0

    @property
    def accuracy_ok(self) -> bool:
        return self.accuracy >= ACCURACY_THRESHOLD and all(
            item.accuracy >= ACCURACY_THRESHOLD for item in self.per_talk
        )

    @property
    def verdict(self) -> str:
        """FAIL below a threshold; INCOMPLETE when every threshold holds but a case was not measured."""
        if not self.accuracy_ok or self.critical:
            return "FAIL"
        if self.not_measured:
            return "INCOMPLETE"
        return "PASS"

    @property
    def passed(self) -> bool:
        return self.verdict == "PASS"


def percentile(values: Iterable[float], share: float) -> float | None:
    """Nearest-rank percentile, as the web report computes it. None for no value."""
    ordered = sorted(values)
    if not ordered:
        return None
    rank = max(1, math.ceil(share / 100 * len(ordered)))
    return ordered[rank - 1]


def _latency(values: list[float | None]) -> Latency:
    known = [value for value in values if value is not None]
    return Latency(len(known), percentile(known, 50), percentile(known, 95))


def compute_metrics(
    results: list[CaseResult], price_in: float | None = None, price_out: float | None = None
) -> TalkMetrics:
    talks = list(dict.fromkeys(result.case.talk for result in results))
    per_talk = [
        TalkAccuracy(
            talk,
            sum(1 for result in results if result.case.talk == talk),
            sum(1 for result in results if result.case.talk == talk and result.correct),
        )
        for talk in talks
    ]
    answered = [result for result in results if result.error is None]
    latency = {
        "total": _latency([result.latency_total for result in answered]),
        "llm": _latency([result.latency_llm for result in answered]),
        "round_trip": _latency([result.round_trip for result in answered]),
    }
    usages = [
        result.usage
        for result in results
        if result.usage and result.usage["prompt_tokens"] is not None and result.usage["completion_tokens"] is not None
    ]
    models = sorted({usage["model"] for usage in usages if usage.get("model")})
    tokens = None
    if usages:
        tokens = (
            sum(usage["prompt_tokens"] for usage in usages) / len(usages),
            sum(usage["completion_tokens"] for usage in usages) / len(usages),
        )
    cost, note = None, ""
    if tokens is None:
        note = "unknown: /api/talk returned no usage"
    elif price_in is None or price_out is None:
        note = "unknown: give --price-in and --price-out (price of one million tokens)"
    else:
        cost = 100 * (tokens[0] * price_in + tokens[1] * price_out) / 1_000_000
        note = f"mean tokens of {len(usages)} of {len(results)} answers, chat model only"
    return TalkMetrics(
        cases=len(results),
        correct=sum(1 for result in results if result.correct),
        critical=[result for result in results if result.critical],
        not_measured=[result for result in results if not result.measured],
        fallbacks=sum(1 for result in results if result.fallback),
        per_talk=per_talk,
        latency=latency,
        cost_per_100=cost,
        cost_note=note,
        tokens_per_turn=tokens,
        models=models,
    )


def confusion_matrix(story: Story, talk_id: str, results: list[CaseResult]) -> tuple[list[str], list[str], dict]:
    """Rows (expected), columns (predicted after requires and else) and counts {(row, column): n}.

    Rows and columns list the talk's intents in story order, then off_topic, then not_understood,
    error and fallback columns when a case needs them.
    """
    talk = talk_nodes(story)[talk_id]
    labels = [intent.id for intent in talk.intents] + [OFF_TOPIC]
    chosen = [result for result in results if result.case.talk == talk_id]
    counts = Counter((result.case.expected, result.column) for result in chosen)
    rows = labels + ([NOT_UNDERSTOOD] if any(r.case.expected == NOT_UNDERSTOOD for r in chosen) else [])
    columns = labels + ([NOT_UNDERSTOOD] if any(r.column == NOT_UNDERSTOOD for r in chosen) else [])
    columns += [extra for extra in ("(error)", "(fallback)") if any(r.column == extra for r in chosen)]
    return rows, columns, dict(counts)


# Report -------------------------------------------------------------------------------------------------------


@dataclass
class TalkEvalOptions:
    endpoint: str | None = None
    golden: Path | None = None
    token: str | None = None
    label: str | None = None
    price_in: float | None = None
    price_out: float | None = None
    strict: bool = False
    delay: float = DEFAULT_DELAY_S


@dataclass
class TalkEvalRun:
    golden: GoldenSet
    results: list[CaseResult] = field(default_factory=list)
    metrics: TalkMetrics | None = None
    report_path: Path | None = None
    exit_code: int = 0


def report_folder(root: Path, golden_path: Path) -> Path:
    """docs/tests/ for a golden set under stories/, which is committed; .cache/immerscore/talk-eval/ otherwise.

    The report quotes the input of every failed case. Real transcripts stay out of git (PRD 21 Q38), so
    a report made from a golden file kept elsewhere, for example under .cache/, stays out of git too.
    """
    try:
        golden_path.resolve().relative_to((root / "stories").resolve())
    except ValueError:
        return root / ".cache" / "immerscore" / "talk-eval"
    return root / "docs" / "tests"


def report_name(day: datetime, label: str | None) -> str:
    """talk-eval-<YYYY-MM-DD>[-<label>].md, the label lowercased with other characters as hyphens."""
    suffix = f"-{clean_label(label)}" if label else ""
    return f"talk-eval-{day.strftime('%Y-%m-%d')}{suffix}.md"


def clean_label(label: str) -> str:
    cleaned = _LABEL.sub("-", unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode().lower())
    cleaned = cleaned.strip("-")
    if not cleaned:
        raise TalkEvalError(f"--label '{label}' has no letter or digit")
    return cleaned


def _cell(text: Any) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.0f} ms"


def _percent(value: float) -> str:
    return f"{100 * value:.1f}%"


def _status(ok: bool) -> str:
    return "pass" if ok else "fail"


def _quoted(text: str | None) -> str:
    return "none" if text is None else f"« {' '.join(text.split())} »"


def render_report(
    story: Story,
    run: TalkEvalRun,
    settings: Mapping[str, str],
    started: datetime,
) -> str:
    """The Markdown report: settings, metrics, confusion matrices and every case that is not correct."""
    metrics = run.metrics
    assert metrics is not None
    lines = [f"# Talk eval, {started.strftime('%Y-%m-%d')}", ""]
    lines += [
        f"Golden set of `{story.front.id}` sent to `/api/talk` by `immerscore eval --talk` (PRD 16.2).",
        "",
        "## Settings",
        "",
        "| Setting | Value |",
        "| --- | --- |",
    ]
    lines += [f"| {_cell(name)} | {_cell(value)} |" for name, value in settings.items()]
    lat = metrics.latency
    tokens = metrics.tokens_per_turn
    lines += [
        "",
        "## Result",
        "",
        f"Verdict: **{metrics.verdict}**. {_verdict_sentence(metrics)}",
        "",
        "| Metric | Value | Threshold | Status |",
        "| --- | --- | --- | --- |",
        f"| Accuracy | {_percent(metrics.accuracy)} ({metrics.correct} of {metrics.cases}) | at least 90% "
        f"| {_status(metrics.accuracy_ok)} |",
        f"| Critical errors | {len(metrics.critical)} | 0 | {_status(not metrics.critical)} |",
        f"| Cases not measured | {len(metrics.not_measured)} | 0 | {_status(not metrics.not_measured)} |",
        f"| Fallbacks | {metrics.fallbacks} | | |",
        f"| Latency total (server), p50 / p95 | {_ms(lat['total'].p50)} / {_ms(lat['total'].p95)} "
        f"({lat['total'].count} answers) | | |",
        f"| Latency llm (server), p50 / p95 | {_ms(lat['llm'].p50)} / {_ms(lat['llm'].p95)} "
        f"({lat['llm'].count} answers) | | |",
        f"| Round trip (this machine), p50 / p95 | {_ms(lat['round_trip'].p50)} / {_ms(lat['round_trip'].p95)} | | |",
        "| Tokens per turn, prompt / completion | "
        + (f"{tokens[0]:.0f} / {tokens[1]:.0f}" if tokens else "unknown")
        + " | | |",
        "| Estimated cost per 100 turns | "
        + (
            f"{metrics.cost_per_100:.4f} ({_cell(metrics.cost_note)})"
            if metrics.cost_per_100 is not None
            else _cell(metrics.cost_note)
        )
        + " | | |",
        "",
        "| Talk | Cases | Correct | Accuracy |",
        "| --- | --- | --- | --- |",
    ]
    lines += [
        f"| {item.talk} | {item.cases} | {item.correct} | {_percent(item.accuracy)} |" for item in metrics.per_talk
    ]
    for item in metrics.per_talk:
        rows, columns, counts = confusion_matrix(story, item.talk, run.results)
        lines += [
            "",
            f"## Confusion matrix: {item.talk}",
            "",
            "Rows: expected intent. Columns: predicted intent after `requires` and `else`.",
            "",
            "| expected \\ predicted | " + " | ".join(columns) + " | total |",
            "| --- |" + " --- |" * (len(columns) + 1),
        ]
        for row in rows:
            cells = [str(counts.get((row, column), 0) or ".") for column in columns]
            total = sum(counts.get((row, column), 0) for column in columns)
            lines.append(f"| {row} | " + " | ".join(cells) + f" | {total} |")
    failed = [result for result in run.results if result.measured and not result.correct]
    lines += ["", "## Failed cases", ""]
    if not failed:
        lines.append("None.")
    for result in failed:
        lines += _case_block(result)
    lines += ["", "## Cases not measured", ""]
    if not metrics.not_measured:
        lines.append("None.")
    for result in metrics.not_measured:
        reason = (
            f"fallback ({result.reason or 'no reason given'}): the server could not classify"
            if result.fallback
            else result.error
        )
        lines.append(
            f"- `{result.case.id}` (line {result.case.line}): {_cell(reason)}. Input: {_quoted(result.case.input)}"
        )
    lines += [
        "",
        "## How to read this report",
        "",
        "- `flags` are the flags when the player says the input. `history` was replayed with the first example "
        "of each intent and the reply it plays.",
        "- The predicted intent is the answer of `/api/talk` after `requires` and `else` (score/talk.py), "
        "the intent the player would act on.",
        "- A critical error is a case whose expected or predicted intent has `critical: true`, when the two differ. "
        "`off_topic` and `not_understood` are never critical themselves.",
        "- A case not measured (failed call, unreadable answer, unknown intent, fallback) counts as wrong in the "
        "accuracy, and a run with one cannot pass.",
        "- Latency comes from `latency_ms` of the answers; the round trip is measured on the machine that ran "
        "the eval. Percentiles use the nearest rank.",
        "",
    ]
    return "\n".join(lines)


def _verdict_sentence(metrics: TalkMetrics) -> str:
    if metrics.verdict == "PASS":
        return "Accuracy is at least 90% and there is no critical error."
    if metrics.verdict == "INCOMPLETE":
        return f"The thresholds hold, but {_cases(len(metrics.not_measured))} could not be measured: run it again."
    reasons = []
    if not metrics.accuracy_ok:
        reasons.append("accuracy is below 90%")
    if metrics.critical:
        reasons.append(_plural(len(metrics.critical), "critical error"))
    return "Not passed: " + ", ".join(reasons) + "."


def _case_block(result: CaseResult) -> list[str]:
    case = result.case
    predicted = result.predicted or ""
    if result.else_applied:
        predicted += f" (classifier: {result.raw}, else applied)"
    confidence = "n/a" if result.confidence is None else f"{result.confidence:.2f}"
    return [
        f"### {case.id} (line {case.line}){', critical' if result.critical else ''}",
        "",
        f"- Input: {_quoted(case.input)}",
        f"- Flags: {', '.join(case.flags) or 'none'}. History: {', '.join(case.history) or 'none'}",
        f"- Expected: {case.expected}. Predicted: {predicted}",
        f"- Quote: {_quoted(result.quote)}. Confidence: {confidence}",
        "",
    ]


# Command ------------------------------------------------------------------------------------------------------


def choose_token(settings: Mapping[str, str], token: str | None) -> tuple[str, str]:
    """(token, tester label) of an EVAL tester: --token, else the first EVAL label of TEST_TOKENS.

    A token given with --token is refused when TEST_TOKENS here maps it to a label that is not EVAL,
    so a talk eval never counts as a real tester's session. Its value is never printed.
    """
    from ..publish import is_dry_run_label

    raw = (settings.get("TEST_TOKENS") or "").strip()
    tokens: dict[str, str] = {}
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict) or not all(isinstance(value, str) for value in data.values()):
            raise TalkEvalError("TEST_TOKENS must be a JSON object from token to tester label")
        tokens = data
    if token:
        label = tokens.get(token)
        if label is not None and not is_dry_run_label(label):
            raise TalkEvalError(
                f"the --token is the link of tester {label}: use a token whose label starts with EVAL (a dry run)"
            )
        return token, label or "given with --token"
    evals = sorted((label, key) for key, label in tokens.items() if is_dry_run_label(label))
    if not evals:
        where = "has no label that starts with EVAL" if tokens else "is not set"
        raise TalkEvalError(
            f"TEST_TOKENS {where} (environment, .env or web/.env.local): give --token TOKEN of an EVAL tester"
        )
    label, key = evals[0]
    return key, label


def run_talk_eval(
    folder: Path,
    options: TalkEvalOptions,
    say: Say = print,
    environ: Mapping[str, str] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: datetime | None = None,
) -> TalkEvalRun:
    """Validate the golden set, then, with an endpoint, run it and write the report. Raises TalkEvalError."""
    from ..publish import read_settings
    from ..score.parser import load_story

    story, findings = load_story(folder)
    story_errors = [item for item in findings if item.level == "error"]
    if story_errors:
        raise TalkEvalError(f"the story has {_plural(len(story_errors), 'error')}: run immerscore check {folder}")
    if not talk_nodes(story):
        raise TalkEvalError("the story has no talk node")
    golden_path = options.golden or folder / GOLDEN_FILE
    if not golden_path.is_file():
        raise TalkEvalError(f"golden set not found: {golden_path} (give --golden FILE)")
    golden = load_golden(golden_path, story)
    for finding in golden.findings:
        say(finding.format())
    if golden.errors:
        raise TalkEvalError(f"the golden set has {_plural(len(golden.errors), 'error')}, fix them first")
    run = TalkEvalRun(golden=golden)
    counts = Counter(case.talk for case in golden.cases)
    summary = ", ".join(f"{count} for {talk}" for talk, count in counts.items())
    if not options.endpoint:
        say(f"talk eval: {golden_path.name} is valid: {_cases(len(golden.cases))} ({summary})")
        say("talk eval: give --endpoint URL to send them to /api/talk")
        return run
    if (options.price_in is None) != (options.price_out is None):
        raise TalkEvalError("give both --price-in and --price-out, or neither")
    if options.delay < 0:
        raise TalkEvalError("--delay must be 0 or more seconds")
    root = paths.find_root(folder)
    if root is None:
        raise TalkEvalError(f"engines.yaml not found in {folder} or its parents")
    started = (now or datetime.now()).astimezone()
    out = report_folder(root, golden_path) / report_name(started, options.label)
    settings = read_settings(root, environ)
    token, tester = choose_token(settings, options.token)
    client = TalkClient(options.endpoint, token, bypass=settings.get(BYPASS_VARIABLE), sleep=sleep, say=say)
    endpoint = display_url(client.endpoint)
    try:
        client.create_session()
    except TalkApiError as exc:
        raise TalkEvalError(f"cannot open a session at {endpoint}: {exc}") from None
    say(f"talk eval: {_cases(len(golden.cases))} ({summary}) to {endpoint}, tester {tester}")
    for index, case in enumerate(golden.cases, 1):
        if index > 1 and options.delay:
            sleep(options.delay)
        result = classify_case(story, case, client)
        run.results.append(result)
        say(_progress(index, len(golden.cases), result))
    run.metrics = compute_metrics(run.results, options.price_in, options.price_out)
    report_settings = {
        "Date": started.isoformat(timespec="seconds"),
        "Story": f"{story.front.id} {story.front.version}",
        "Golden set": f"{_relative(golden_path, root)} ({len(golden.cases)} cases)",
        "Endpoint": endpoint,
        "Tester": tester,
        "Model (from usage)": ", ".join(run.metrics.models) or "unknown",
        "Prices per million tokens": (
            f"prompt {options.price_in:g}, completion {options.price_out:g}"
            if options.price_in is not None and options.price_out is not None
            else "not given"
        ),
        "Delay between calls": f"{options.delay:g} s",
    }
    if options.label:
        report_settings["Label"] = options.label
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_report(story, run, report_settings, started), encoding="utf-8")
    run.report_path = out
    for line in summary_lines(run.metrics):
        say(line)
    say(f"wrote {_relative(out, Path.cwd())}")
    if out.parent.name != "tests":
        say("talk eval: the golden file is not under stories/, so its report is kept out of docs/tests/ (git)")
    say(f"talk eval: {run.metrics.verdict}")
    run.exit_code = 1 if options.strict and not run.metrics.passed else 0
    return run


def summary_lines(metrics: TalkMetrics) -> list[str]:
    lat = metrics.latency
    cost = (
        f"{metrics.cost_per_100:.4f} ({metrics.cost_note})" if metrics.cost_per_100 is not None else metrics.cost_note
    )
    lines = [
        f"accuracy: {_percent(metrics.accuracy)} ({metrics.correct} of {metrics.cases}), at least 90%: "
        f"{_status(metrics.accuracy_ok)}",
    ]
    lines += [
        f"accuracy {item.talk}: {_percent(item.accuracy)} ({item.correct} of {item.cases})" for item in metrics.per_talk
    ]
    lines += [
        f"critical errors: {len(metrics.critical)}, 0 allowed: {_status(not metrics.critical)}"
        + (f" ({', '.join(result.case.id for result in metrics.critical)})" if metrics.critical else ""),
        f"not measured: {len(metrics.not_measured)}, fallbacks: {metrics.fallbacks}",
        f"latency total p50 {_ms(lat['total'].p50)}, p95 {_ms(lat['total'].p95)}; "
        f"llm p50 {_ms(lat['llm'].p50)}, p95 {_ms(lat['llm'].p95)}",
        f"cost per 100 turns: {cost}",
    ]
    return lines


def _progress(index: int, total: int, result: CaseResult) -> str:
    case = result.case
    head = f"[{index}/{total}] {case.id}:"
    if result.fallback:
        return f"{head} not measured (fallback, {result.reason or 'no reason given'}), expected {case.expected}"
    if result.error is not None:
        return f"{head} not measured, expected {case.expected}: {result.error}"
    got = result.predicted or ""
    if result.else_applied:
        got += f" (from {result.raw})"
    state = "ok" if result.correct else ("CRITICAL" if result.critical else "wrong")
    return f"{head} {state}, expected {case.expected}, got {got} ({_ms(result.round_trip)})"


def _relative(path: Path, base: Path) -> str:
    try:
        return str(path.resolve().relative_to(base.resolve()))
    except ValueError:
        return str(path)
