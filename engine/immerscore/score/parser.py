"""Parser for `story.score.md` (PRD 11.2 to 11.9) and `cast.yaml` (PRD 12).

The parser reports what it can see on one line: malformed headings, cues, parameters, YAML fields.
Checks that need the whole story (unknown nodes, cast names, flags, reachability) live in
validate.py. Every finding carries the line number of the file it comes from.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from . import units
from .model import (
    CAST_FILE,
    CUE_TYPES,
    NARRATOR,
    NODE_TYPES,
    OUTCOMES,
    SCORE_FILE,
    CastMember,
    Choice,
    ChoiceOption,
    Clip,
    Cue,
    EndRule,
    Finding,
    FrontMatter,
    Intent,
    Node,
    Scene,
    SpokenLine,
    StateChange,
    Story,
    Talk,
    TapOption,
    Transition,
)

NODE_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
CAST_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")
SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")
CUE_ID = re.compile(r"^[a-z][a-z0-9_-]*$")
ENGINE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
LANG = re.compile(r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
SEMVER = re.compile(r"^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$")

_DIALOGUE = re.compile(r"^([A-Z][A-Z0-9_]*)\s*(?:\(([^)]*)\))?\s*:\s*(.*)$")
# A line that looks like dialogue but has parentheses inside its direction: an error, never narration.
_DIALOGUE_LIKE = re.compile(r"^[A-Z][A-Z0-9_]*\s*\(.*\)\s*:")
_HEADING = re.compile(r"^(#+)(\s+.*)?$")
_BAD_HEADING = re.compile(r"^(#{2,})[^#\s]")  # `##scene intro`: no space after the '#' signs
_TRANSITION = re.compile(r"^->\s*(\S+)\s*(.*)$")
_DIRECTIVE = re.compile(r"^@(\S+)\s*(.*)$")
_DIGITS = re.compile(r"[0-9]+")

STATUSES = ("draft", "review", "published")
FRONT_FIELDS = ("id", "title", "lang", "version", "status", "start", "flags", "defaults", "variants", "proper_nouns")
MAX_LABEL = 60
MAX_DEBRIEF = 200

# Parameters allowed per cue type (PRD 11.5) and on spoken lines (PRD 11.4).
_GENERATED = frozenset({"id", "at", "vol", "fade", "dur", "en", "seed", "file", "engine"})
_PLACED = frozenset({"pos", "az", "el", "dist", "room", "occluded"})
CUE_PARAMS: dict[str, frozenset[str]] = {
    "AMBIENCE": _GENERATED,
    "MUSIC": _GENERATED | {"wait"},
    "SFX": _GENERATED | _PLACED | {"loop", "wait", "from", "to"},
    "SING": _GENERATED | _PLACED | {"wait"},
    "PAUSE": frozenset(),
    "MOVE": frozenset({"at", "dur", "pos", "az", "el", "dist", "from", "to"}),
    "STOP": frozenset({"at", "fade"}),
}
LINE_PARAMS = frozenset({"pos", "az", "el", "dist", "room", "occluded", "vol"})
BOOL_PARAMS = frozenset({"loop", "wait", "occluded"})
MAX_ONE_SHOT_SFX = 10.0

CAST_FIELDS = (
    "display",
    "engine",
    "voice",
    "reference",
    "style",
    "spatial",
    "pos",
    "room",
    "occluded",
    "vol",
    "plain_prefix",
)


class Reporter:
    """Collects findings for one file."""

    def __init__(self, file: str, findings: list[Finding] | None = None):
        self.file = file
        self.findings = findings if findings is not None else []

    def error(self, line: int | None, message: str) -> None:
        self.findings.append(Finding(self.file, line, "error", message))

    def warning(self, line: int | None, message: str) -> None:
        self.findings.append(Finding(self.file, line, "warning", message))


# YAML with line numbers ---------------------------------------------------------------------------------------

_BaseLoader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class LineDict(dict):
    """A YAML mapping that remembers its own line and the line of each key (1-based in the YAML text)."""

    line: int = 1
    key_lines: dict[Any, int]
    duplicates: list[tuple[Any, int]]


class _LineLoader(_BaseLoader):  # type: ignore[misc,valid-type]
    pass


def _construct_map(loader: Any, node: Any):
    data = LineDict()
    data.line = node.start_mark.line + 1
    data.key_lines = {}
    data.duplicates = []
    yield data
    data.update(loader.construct_mapping(node))
    for key_node, _ in node.value:
        key = loader.construct_object(key_node)
        try:
            hash(key)
        except TypeError:
            continue
        if key in data.key_lines:
            data.duplicates.append((key, key_node.start_mark.line + 1))
        else:
            data.key_lines[key] = key_node.start_mark.line + 1


_LineLoader.add_constructor("tag:yaml.org,2002:map", _construct_map)


def load_yaml(text: str) -> Any:
    """Load YAML whose mappings are LineDict. Raises yaml.YAMLError."""
    return yaml.load(text, Loader=_LineLoader)  # noqa: S506 (safe loader subclass)


def _yaml_error_line(exc: yaml.YAMLError) -> int | None:
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    return mark.line + 1 if mark is not None else None


def _yaml_error_text(exc: yaml.YAMLError) -> str:
    problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
    message = f"invalid YAML: {problem}"
    if "tag" in str(problem) and "!" in str(exc):
        message += " (put expressions that start with '!' in quotes)"
    return message


class _Block:
    """Field access on a YAML mapping, with file line numbers and error reporting."""

    def __init__(self, data: LineDict, offset: int, report: Reporter, context: str, anchor: int | None = None):
        self.data = data
        self.offset = offset
        self.report = report
        self.context = context
        self.anchor = anchor  # line used for a missing field, for example the node heading

    @property
    def line(self) -> int:
        return getattr(self.data, "line", 1) + self.offset

    def line_of(self, key: str) -> int:
        lines = getattr(self.data, "key_lines", {})
        return lines[key] + self.offset if key in lines else self.line

    def lines(self) -> dict[str, int]:
        return {str(key): line + self.offset for key, line in getattr(self.data, "key_lines", {}).items()}

    def error(self, key: str | None, message: str) -> None:
        line = self.line_of(key) if key else (self.anchor or self.line)
        self.report.error(line, f"{self.context}: {message}")

    def check_fields(self, allowed: tuple[str, ...] | frozenset[str], required: tuple[str, ...] = ()) -> None:
        for key, line in getattr(self.data, "duplicates", []):
            self.report.error(line + self.offset, f"{self.context}: duplicate field '{key}'")
        for key in self.data:
            if key not in allowed:
                self.error(str(key), f"unknown field '{key}'")
        for key in required:
            if key not in self.data or self.data[key] is None:
                self.error(None, f"missing field '{key}'")

    def text(self, key: str, required: bool = False, max_len: int | None = None) -> str | None:
        value = self.data.get(key)
        if value is None:
            if required and key in self.data:
                self.error(key, f"field '{key}' is empty")
            return None
        if isinstance(value, bool) or not isinstance(value, str | int | float):
            self.error(key, f"field '{key}' must be text")
            return None
        value = str(value).strip()
        if required and not value:
            self.error(key, f"field '{key}' is empty")
            return None
        if max_len is not None and len(value) > max_len:
            self.error(key, f"field '{key}' is longer than {max_len} characters ({len(value)})")
        return value

    def expr(self, key: str) -> str | None:
        """An expression field. YAML booleans become `true` or `false`."""
        value = self.data.get(key)
        if value is None:
            return None
        if isinstance(value, bool):
            return "true" if value else "false"
        if not isinstance(value, str):
            self.error(key, f"field '{key}' must be an expression in quotes")
            return None
        return value

    def flags(self, key: str) -> list[str]:
        value = self.data.get(key)
        if value is None:
            return []
        if isinstance(value, str):
            return [part for part in re.split(r"[\s,]+", value) if part]
        if isinstance(value, list) and all(isinstance(item, str) for item in value):
            return list(value)
        self.error(key, f"field '{key}' must be a list of flags")
        return []

    def duration(self, key: str) -> float | None:
        value = self.data.get(key)
        if value is None:
            return None
        seconds = units.parse_duration(value)
        if seconds is None or seconds <= 0:
            self.error(key, f"invalid duration '{value}' for '{key}' (use 30s or 500ms)")
            return None
        return seconds

    def mapping(self, key: str) -> _Block | None:
        value = self.data.get(key)
        if value is None:
            return None
        if not isinstance(value, dict):
            self.error(key, f"field '{key}' must be a mapping")
            return None
        return _Block(value, self.offset, self.report, f"{self.context}: {key}")

    def items(self, key: str) -> list[Any]:
        value = self.data.get(key)
        if value is None:
            return []
        if not isinstance(value, list):
            self.error(key, f"field '{key}' must be a list")
            return []
        return value


# Partition ----------------------------------------------------------------------------------------------------


@dataclass
class _Entry:
    line: int
    kind: str  # "blank", "text" or "fence"
    text: str = ""
    fence: list[tuple[int, str]] = field(default_factory=list)
    info: str = ""
    closed: bool = True


@dataclass
class _RawNode:
    type: str
    id: str
    line: int
    entries: list[_Entry] = field(default_factory=list)


def parse_score(text: str, file: str = SCORE_FILE) -> tuple[FrontMatter, dict[str, Node], list[Finding]]:
    """Parse a partition. Returns the front matter, the nodes in file order and the findings."""
    report = Reporter(file)
    lines = text.removeprefix("\ufeff").splitlines()
    front, body_start = _parse_front_matter(lines, report)
    nodes: dict[str, Node] = {}
    for raw in _split_nodes(lines, body_start, report):
        if raw.id in nodes:
            report.error(raw.line, f"duplicate node id '{raw.id}' (first defined on line {nodes[raw.id].line})")
            continue
        if raw.type == "scene":
            nodes[raw.id] = _parse_scene(raw, report)
        elif raw.type == "choice":
            nodes[raw.id] = _parse_choice(raw, report)
        else:
            nodes[raw.id] = _parse_talk(raw, report)
    return front, nodes, report.findings


def _parse_front_matter(lines: list[str], report: Reporter) -> tuple[FrontMatter, int]:
    front = FrontMatter()
    if not lines or lines[0].strip() != "---":
        report.error(1, "front matter missing: the file must start with a line '---'")
        return front, 0
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        report.error(1, "front matter not closed: add a line '---' after it")
        return front, len(lines)
    try:
        data = load_yaml("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        line = _yaml_error_line(exc)
        report.error(line + 1 if line else 1, f"front matter: {_yaml_error_text(exc)}")
        return front, end + 1
    if data is None:
        data = LineDict()
    if not isinstance(data, dict):
        report.error(1, "front matter must be a YAML mapping")
        return front, end + 1
    block = _Block(data, 1, report, "front matter", anchor=1)
    block.check_fields(FRONT_FIELDS, ("id", "title", "lang", "version", "status", "start"))
    if "flags" not in data:
        block.error(None, "missing field 'flags' (use 'flags: []' when the story has none)")
    front.field_lines = block.lines()
    front.id = block.text("id", required=True) or ""
    if front.id and not NODE_ID.match(front.id):
        block.error("id", f"invalid id '{front.id}' (use kebab-case, for example ep00-la-crue)")
    front.title = block.text("title", required=True) or ""
    front.lang = block.text("lang", required=True) or ""
    if front.lang and not LANG.match(front.lang):
        block.error("lang", f"invalid lang '{front.lang}' (use a BCP 47 code such as fr)")
    front.version = block.text("version", required=True) or ""
    if front.version and not SEMVER.match(front.version):
        block.error("version", f"invalid version '{front.version}' (use a semantic version such as 0.1.0)")
    front.status = block.text("status", required=True) or ""
    if front.status and front.status not in STATUSES:
        block.error("status", f"invalid status '{front.status}' (use draft, review or published)")
    front.start = block.text("start", required=True) or ""
    front.flags = _front_flags(block)
    front.proper_nouns = _string_list(block, "proper_nouns")
    defaults = block.mapping("defaults")
    if defaults:
        defaults.check_fields(("line_gap", "room"))
        if "line_gap" in defaults.data:
            gap = units.parse_duration(defaults.data["line_gap"])
            if gap is None:
                defaults.error("line_gap", f"invalid duration '{defaults.data['line_gap']}' (use 0.35s or 350ms)")
            else:
                front.line_gap = gap
        room = defaults.data.get("room")
        if room is not None:
            if room in units.ROOMS:
                front.room = room
            else:
                defaults.error("room", f"invalid room '{room}' (use {', '.join(units.ROOMS)})")
    variants = block.mapping("variants")
    if variants:
        variants.check_fields(("plain",))
        plain = variants.mapping("plain")
        if plain:
            plain.check_fields(("voice",))
            voice = plain.text("voice")
            if voice:
                front.plain_voice = voice
    return front, end + 1


def _front_flags(block: _Block) -> list[str]:
    value = block.data.get("flags")
    if value is None:
        return []
    if not isinstance(value, list):
        block.error("flags", "field 'flags' must be a list, for example [clue_lantern, need_found]")
        return []
    flags: list[str] = []
    for item in value:
        if not isinstance(item, str) or not SNAKE.match(item):
            block.error("flags", f"invalid flag '{item}' (use snake_case)")
        elif item in flags:
            block.error("flags", f"flag '{item}' is declared twice")
        else:
            flags.append(item)
    return flags


def _string_list(block: _Block, key: str) -> list[str]:
    value = block.data.get(key)
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        block.error(key, f"field '{key}' must be a list of text")
        return []
    return list(value)


def _split_nodes(lines: list[str], start: int, report: Reporter) -> list[_RawNode]:
    """Cut the body into nodes.

    Removes author notes everywhere: HTML comments (also on several lines) and `//` lines, also inside
    YAML blocks, where they become empty lines so YAML line numbers still match the file. Headings of
    level 3 or more and text before the first node are notes too.
    """
    nodes: list[_RawNode] = []
    current: _RawNode | None = None
    comment_line: int | None = None  # line where an HTML comment that is still open started
    fence: _Entry | None = None
    for index in range(start, len(lines)):
        lineno = index + 1
        text, comment_line, had_comment = _strip_html_comments(lines[index], comment_line, lineno)
        stripped = text.strip()
        if fence is not None:
            if stripped.startswith("```"):
                fence = None
            else:
                fence.fence.append((lineno, "" if stripped.startswith("//") else text))
            continue
        if not stripped:
            if current is not None and not had_comment:
                current.entries.append(_Entry(lineno, "blank"))
            continue
        if stripped.startswith("//"):
            continue
        heading = _HEADING.match(stripped)
        bad_heading = _BAD_HEADING.match(stripped)
        if bad_heading:
            report.error(lineno, "malformed heading: put a space after the '#' signs, for example '## scene intro'")
        if (heading and len(heading.group(1)) >= 3) or (bad_heading and len(bad_heading.group(1)) >= 3):
            continue
        if (heading and len(heading.group(1)) == 2) or bad_heading:
            current = _start_node(stripped, lineno, report)
            if current is None:
                current = _RawNode("", "", lineno)  # invalid heading: its body is skipped, not given to another node
            else:
                nodes.append(current)
            continue
        if current is None:
            continue  # text before the first node is an author note
        if heading:
            report.error(
                lineno, "heading of level 1 inside a node: use '## <type> <id>' for a node or '###' for a note"
            )
            continue
        if stripped.startswith("```"):
            fence = _Entry(lineno, "fence", info=stripped[3:].strip())
            current.entries.append(fence)
            continue
        current.entries.append(_Entry(lineno, "text", stripped))
    if comment_line is not None:
        report.error(comment_line, "HTML comment not closed: add '-->' after the note")
    if fence is not None:
        fence.closed = False
        report.error(fence.line, "fenced block not closed: add a line '```'")
    return nodes


def _strip_html_comments(text: str, open_line: int | None, lineno: int) -> tuple[str, int | None, bool]:
    """Remove HTML comments from one line.

    `open_line` is the line where a comment still open started, or None. Returns the text left, the
    new `open_line` and whether the line held a comment (a comment-only line does not end a paragraph).
    """
    had_comment = open_line is not None
    if open_line is not None:
        end = text.find("-->")
        if end < 0:
            return "", open_line, True
        text = text[end + 3 :]
    while (begin := text.find("<!--")) >= 0:
        had_comment = True
        end = text.find("-->", begin + 4)
        if end < 0:
            return text[:begin], lineno, True
        text = text[:begin] + text[end + 3 :]
    return text, None, had_comment


def _start_node(heading: str, lineno: int, report: Reporter) -> _RawNode | None:
    """A node from its `## <type> <id>` heading, or None after reporting why the heading is invalid."""
    if _BAD_HEADING.match(heading):
        return None  # already reported
    parts = heading[2:].split()
    if len(parts) < 2:
        report.error(lineno, "malformed node heading: use '## <type> <id>', for example '## scene intro'")
        return None
    node_type, node_id = parts[0], parts[1]
    if node_type not in NODE_TYPES:
        report.error(lineno, f"unknown node type '{node_type}' (use scene, choice or talk)")
        return None
    if len(parts) > 2 or not NODE_ID.match(node_id):
        report.error(lineno, f"invalid node id '{' '.join(parts[1:])}' (use kebab-case, for example end-success)")
        return None
    return _RawNode(node_type, node_id, lineno)


# Scenes -------------------------------------------------------------------------------------------------------


def _parse_scene(raw: _RawNode, report: Reporter) -> Scene:
    scene = Scene(id=raw.id, line=raw.line)
    paragraph: list[str] = []
    paragraph_line = 0
    counters = {"line": 0, "cue": 0}

    def flush() -> None:
        nonlocal paragraph
        if paragraph:
            counters["line"] += 1
            text = " ".join(paragraph)
            scene.items.append(SpokenLine(paragraph_line, counters["line"], NARRATOR, text, narration=True))
            paragraph = []

    for entry in raw.entries:
        if entry.kind == "blank":
            flush()
            continue
        if entry.kind == "fence":
            flush()
            report.error(entry.line, "a fenced block is only allowed in choice and talk nodes")
            continue
        text = entry.text
        if scene.transitions and not text.startswith("->"):
            report.error(entry.line, "transitions must be the last lines of the scene")
            continue
        if text.startswith("->"):
            flush()
            transition = _parse_transition(entry.line, text, report)
            if transition:
                scene.transitions.append(transition)
        elif text.startswith("@"):
            flush()
            change = _parse_change(entry.line, text, report)
            if change:
                scene.changes.append(change)
        elif text.startswith("["):
            flush()
            counters["cue"] += 1
            cue = parse_cue(entry.line, text, counters["cue"], report)
            if cue:
                scene.items.append(cue)
        elif dialogue := _DIALOGUE.match(text):
            flush()
            counters["line"] += 1
            scene.items.append(_parse_dialogue(entry.line, dialogue, counters["line"], report))
        elif _DIALOGUE_LIKE.match(text):
            flush()
            report.error(
                entry.line,
                "malformed spoken line: write 'NAME (direction): text', without parentheses inside the direction",
            )
        else:
            if not paragraph:
                paragraph_line = entry.line
            paragraph.append(text)
    flush()
    if not scene.transitions or scene.transitions[-1].if_ is not None:
        line = scene.transitions[-1].line if scene.transitions else raw.line
        report.error(
            line, f"scene '{scene.id}' has no final unconditional transition: end it with '-> <node>' or '-> END'"
        )
    return scene


def _parse_transition(lineno: int, text: str, report: Reporter) -> Transition | None:
    match = _TRANSITION.match(text)
    rest = match.group(2).strip() if match else ""
    if not match or (rest and rest != "if" and not rest.startswith("if ")):
        report.error(lineno, "malformed transition: use '-> <node>', '-> <node> if <expression>' or '-> END'")
        return None
    condition = rest[2:].strip() if rest else None
    return Transition(lineno, match.group(1), condition)


def _parse_change(lineno: int, text: str, report: Reporter) -> StateChange | None:
    match = _DIRECTIVE.match(text)
    op = match.group(1) if match else ""
    if op not in ("set", "unset"):
        report.error(lineno, f"unknown directive '@{op}' (use @set or @unset)")
        return None
    flags = [part for part in re.split(r"[\s,]+", match.group(2)) if part]
    if not flags:
        report.error(lineno, f"@{op} needs at least one flag")
        return None
    return StateChange(lineno, op, flags)


def _parse_dialogue(lineno: int, match: re.Match[str], index: int, report: Reporter) -> SpokenLine:
    who, inside, text = match.group(1), match.group(2), match.group(3).strip()
    direction: str | None = None
    params: dict[str, Any] = {}
    if inside is not None:
        head, sep, param_text = inside.partition("|")
        direction = head.strip() or None
        if sep:
            params = _typed_params(lineno, param_text, LINE_PARAMS, "a spoken line", report)
    if not text:
        report.error(lineno, f"spoken line of {who} without text")
    return SpokenLine(lineno, index, who, text, direction=direction, params=params)


# Cues ---------------------------------------------------------------------------------------------------------


class _ParamError(ValueError):
    pass


def split_params(text: str) -> list[tuple[str, str | bool]]:
    """Split `key=value, flag, key="a, b"` into pairs. A bare word is True. Raises ValueError.

    Outside double quotes, `|`, `[` and `]` are not allowed: they would end the cue or the parameters.
    """
    items: list[str] = []
    current: list[str] = []
    in_quotes = False
    escaped = False
    for char in text:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\" and in_quotes:
            current.append(char)
            escaped = True
        elif char == '"':
            in_quotes = not in_quotes
            current.append(char)
        elif char == "," and not in_quotes:
            items.append("".join(current))
            current = []
        elif char in "|[]" and not in_quotes:
            raise _ParamError(f"'{char}' in a value: put the value in double quotes")
        else:
            current.append(char)
    if in_quotes:
        raise _ParamError("unclosed quote")
    items.append("".join(current))
    if len(items) == 1 and not items[0].strip():
        return []
    pairs: list[tuple[str, str | bool]] = []
    for item in items:
        item = item.strip()
        if not item:
            raise _ParamError("empty parameter (check the commas)")
        key, sep, value = item.partition("=")
        key = key.strip()
        if not re.match(r"^[a-z][a-z_]*$", key):
            raise _ParamError(f"invalid parameter '{item}'")
        if not sep:
            pairs.append((key, True))
            continue
        value = value.strip()
        if value.startswith('"'):
            if len(value) < 2 or not value.endswith('"'):
                raise _ParamError(f"invalid quoted value for '{key}'")
            value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        elif '"' in value:
            raise _ParamError(f"invalid quoted value for '{key}'")
        elif not value:
            raise _ParamError(f"parameter '{key}' has no value")
        pairs.append((key, value))
    return pairs


def _typed_params(lineno: int, text: str, allowed: frozenset[str], owner: str, report: Reporter) -> dict[str, Any]:
    try:
        pairs = split_params(text)
    except _ParamError as exc:
        report.error(lineno, f"malformed cue: {exc}" if owner != "a spoken line" else f"malformed parameters: {exc}")
        return {}
    params: dict[str, Any] = {}
    for key, value in pairs:
        if key in params:
            report.error(lineno, f"duplicate parameter '{key}'")
            continue
        if key not in allowed:
            report.error(lineno, f"unknown parameter '{key}' for {owner}")
            continue
        parsed = _parse_param(key, value)
        if isinstance(parsed, _Invalid):
            report.error(lineno, parsed.message)
            continue
        params[key] = parsed
    return params


@dataclass
class _Invalid:
    message: str


_PARAM_PARSERS: dict[str, tuple[Callable[[Any], Any], str]] = {
    "at": (units.parse_offset, "invalid offset '{v}' for 'at' (use +0.4s, -0.5s or 500ms)"),
    "vol": (units.parse_gain, "invalid gain '{v}' for 'vol' (use -20dB)"),
    "fade": (units.parse_duration, "invalid duration '{v}' for 'fade' (use 2s or 500ms)"),
    "dur": (units.parse_duration, "invalid duration '{v}' for 'dur' (use 4s or 500ms)"),
    "pos": (
        units.parse_position,
        "invalid position '{v}' for 'pos' (use <direction>-<distance>, for example left-far)",
    ),
    "from": (
        units.parse_position,
        "invalid position '{v}' for 'from' (use <direction>-<distance>, for example left-mid)",
    ),
    "to": (units.parse_position, "invalid position '{v}' for 'to' (use <direction>-<distance>, for example right-mid)"),
    "az": (units.parse_azimuth, "invalid position: az='{v}' must be a number of degrees from -180 to 180"),
    "el": (units.parse_elevation, "invalid position: el='{v}' must be a number of degrees from -90 to 90"),
    "dist": (units.parse_distance, "invalid position: dist='{v}' must be a number of metres, at least 0.5"),
}


def _parse_param(key: str, value: str | bool) -> Any:
    if key in BOOL_PARAMS:
        if value is True or value == "true":
            return True
        if value == "false":
            return False
        return _Invalid(f"invalid value '{value}' for '{key}' (write '{key}' alone, or {key}=false)")
    if value is True:
        return _Invalid(f"parameter '{key}' needs a value, for example {key}=...")
    if key in _PARAM_PARSERS:
        parser, message = _PARAM_PARSERS[key]
        parsed = parser(value)
        if parsed is None or (key == "dur" and parsed <= 0):
            return _Invalid(message.format(v=value))
        return parsed
    if key == "room":
        return value if value in units.ROOMS else _Invalid(f"invalid room '{value}' (use {', '.join(units.ROOMS)})")
    if key == "id":
        return value if CUE_ID.match(value) else _Invalid(f"invalid cue id '{value}' (use lowercase, digits, - or _)")
    if key == "engine":
        return value if ENGINE_ID.match(value) else _Invalid(f"invalid engine id '{value}'")
    if key == "seed":
        # ASCII digits only: str.isdigit() accepts '²', which int() refuses.
        return int(value) if _DIGITS.fullmatch(value) else _Invalid(f"invalid seed '{value}' (use a whole number)")
    if key == "file":
        path = Path(value)
        if path.is_absolute() or ".." in path.parts:
            return _Invalid(f"invalid file '{value}': give a path inside the story's assets/ folder")
        return value
    if key == "en":
        return value if value.strip() else _Invalid("parameter 'en' is empty")
    return value


def parse_cue(lineno: int, text: str, index: int, report: Reporter) -> Cue | None:
    """Parse `[TYPE description | key=value, flag]` (PRD 11.5)."""
    if not text.endswith("]"):
        report.error(lineno, "malformed cue: a cue starts with '[' and ends with ']' on the same line")
        return None
    head, sep, param_text = text[1:-1].partition("|")
    if "[" in head or "]" in head:
        report.error(lineno, "malformed cue: '[' and ']' are not allowed in the description")
        return None
    words = head.split(None, 1)
    if not words:
        report.error(lineno, "malformed cue: missing cue type, for example [SFX door slam]")
        return None
    cue_type = words[0]
    description = words[1].strip() if len(words) > 1 else ""
    if cue_type not in CUE_TYPES:
        report.error(lineno, f"unknown cue type '{cue_type}' (use {', '.join(CUE_TYPES)})")
        return None
    params = _typed_params(lineno, param_text, CUE_PARAMS[cue_type], cue_type, report) if sep else {}
    cue = Cue(lineno, index, cue_type, description, params=params, id=params.get("id"))
    if cue_type == "PAUSE":
        seconds = units.parse_duration(description)
        if seconds is None or seconds <= 0:
            report.error(lineno, f"invalid duration '{description}' in PAUSE (use 2s or 500ms)")
        else:
            cue.params["dur"] = seconds
    elif cue_type == "SING":
        name = description.split(None, 1)[0] if description else ""
        if not CAST_NAME.match(name):
            report.error(lineno, "SING without a cast name: write [SING NAME description]")
        else:
            cue.who = name
    elif cue_type in ("MOVE", "STOP"):
        _parse_target(cue, report)
    elif not description and "file" not in params:
        report.error(lineno, f"malformed cue: {cue_type} needs a description (the generation prompt) or file=")
    if cue_type == "SFX" and not params.get("loop") and params.get("dur", 0) > MAX_ONE_SHOT_SFX:
        report.error(lineno, f"invalid duration for 'dur': a one-shot SFX lasts at most {MAX_ONE_SHOT_SFX:g}s")
    return cue


def _parse_target(cue: Cue, report: Reporter) -> None:
    target = cue.description
    allowed = "a cue id or a cast name" if cue.type == "MOVE" else "a cue id, AMBIENCE or MUSIC"
    if not target or len(target.split()) > 1 or not (CUE_ID.match(target) or CAST_NAME.match(target)):
        report.error(cue.line, f"malformed cue: {cue.type} takes {allowed}, for example [{cue.type} rain]")
        return
    cue.target = target
    if cue.type == "MOVE" and not any(key in cue.params for key in ("to", "pos", "az")):
        report.error(cue.line, "malformed cue: MOVE needs a destination (to=, pos= or az=)")


# Choice and talk ----------------------------------------------------------------------------------------------


def _yaml_block(raw: _RawNode, report: Reporter) -> _Block | None:
    fences = [entry for entry in raw.entries if entry.kind == "fence"]
    for entry in raw.entries:
        if entry.kind == "text":
            report.error(entry.line, f"text outside the YAML block: a {raw.type} node holds one fenced YAML block")
    if not fences:
        report.error(raw.line, f"{raw.type} '{raw.id}' has no fenced YAML block")
        return None
    for extra in fences[1:]:
        report.error(extra.line, f"{raw.type} '{raw.id}' has more than one YAML block")
    fence = fences[0]
    if not fence.closed:
        return None  # already reported by _split_nodes
    if fence.info not in ("", "yaml", "yml"):
        report.error(fence.line, f"the block of a {raw.type} node must be YAML (found '{fence.info}')")
    offset = fence.line
    try:
        data = load_yaml("\n".join(text for _, text in fence.fence))
    except yaml.YAMLError as exc:
        line = _yaml_error_line(exc)
        report.error(line + offset if line else fence.line, f"{raw.type} '{raw.id}': {_yaml_error_text(exc)}")
        return None
    if not isinstance(data, dict):
        report.error(fence.line, f"{raw.type} '{raw.id}': the YAML block must be a mapping of fields")
        return None
    return _Block(data, offset, report, f"{raw.type} '{raw.id}'", anchor=raw.line)


def _sub(parent: _Block, value: Any, context: str, key: str) -> _Block | None:
    if not isinstance(value, dict):
        parent.error(key, f"each entry of '{key}' must be a mapping")
        return None
    return _Block(value, parent.offset, parent.report, f"{parent.context}: {context}")


def _clip(block: _Block, key: str, allowed: tuple[str, ...] = ("text", "style")) -> Clip | None:
    value = block.data.get(key)
    if value is None:
        return None
    if isinstance(value, str):
        return Clip(text=value.strip(), line=block.line_of(key))
    sub = block.mapping(key)
    if sub is None:
        return None
    sub.check_fields(allowed, ("text",))
    return Clip(text=sub.text("text", required=True) or "", line=sub.line, style=sub.text("style"))


def _parse_choice(raw: _RawNode, report: Reporter) -> Choice:
    choice = Choice(id=raw.id, line=raw.line)
    block = _yaml_block(raw, report)
    if block is None:
        return choice
    block.check_fields(("prompt", "reprompt", "reprompt_after", "options"), ("prompt", "options"))
    choice.field_lines = block.lines()
    choice.prompt = block.text("prompt", required=True) or ""
    reprompt = block.mapping("reprompt")
    if reprompt:
        reprompt.check_fields(("who", "text", "style"), ("text",))
        choice.reprompt = Clip(
            text=reprompt.text("text", required=True) or "",
            line=reprompt.line,
            style=reprompt.text("style"),
            who=reprompt.text("who") or NARRATOR,
            after=block.duration("reprompt_after"),
        )
        if "reprompt_after" not in block.data:
            block.error("reprompt", "a reprompt needs 'reprompt_after', for example 30s")
    elif "reprompt_after" in block.data:
        block.error("reprompt_after", "'reprompt_after' without 'reprompt'")
    for index, value in enumerate(block.items("options"), start=1):
        option = _sub(block, value, f"option {index}", "options")
        if option is None:
            continue
        option.check_fields(("label", "to", "set", "unset", "if"), ("label", "to"))
        choice.options.append(
            ChoiceOption(
                label=option.text("label", required=True, max_len=MAX_LABEL) or "",
                to=option.text("to", required=True) or "",
                line=option.line,
                set=option.flags("set"),
                unset=option.flags("unset"),
                if_=option.expr("if"),
            )
        )
    return choice


TALK_FIELDS = (
    "character",
    "goal",
    "hidden_need",
    "max_turns",
    "intents",
    "replies",
    "off_topic_reply",
    "thinking",
    "not_understood",
    "idle",
    "end_rules",
    "outcomes",
    "tap_options",
    "debrief",
)
TALK_REQUIRED = tuple(name for name in TALK_FIELDS if name != "idle")
INTENT_FIELDS = ("id", "description", "examples", "reply", "requires", "else", "set", "unset", "outcome", "critical")


def _parse_talk(raw: _RawNode, report: Reporter) -> Talk:
    talk = Talk(id=raw.id, line=raw.line)
    block = _yaml_block(raw, report)
    if block is None:
        return talk
    block.check_fields(TALK_FIELDS, TALK_REQUIRED)
    talk.field_lines = block.lines()
    talk.character = block.text("character", required=True) or ""
    talk.goal = block.text("goal", required=True) or ""
    talk.hidden_need = block.text("hidden_need", required=True) or ""
    turns = block.data.get("max_turns")
    if turns is not None:
        if isinstance(turns, int) and not isinstance(turns, bool) and 1 <= turns <= 5:
            talk.max_turns = turns
        else:
            block.error("max_turns", f"max_turns must be a whole number from 1 to 5 (found {turns})")
    intents = block.items("intents")
    if "intents" in block.data and not 3 <= len(intents) <= 8:
        block.error("intents", f"a talk needs 3 to 8 intents (found {len(intents)})")
    for index, value in enumerate(intents, start=1):
        intent = _parse_intent(block, value, index)
        if intent is not None:
            talk.intents.append(intent)
    replies = block.mapping("replies")
    if replies:
        for reply_id in replies.data:
            if not SNAKE.match(str(reply_id)):  # the manifest schema needs snake_case reply ids
                replies.error(reply_id, f"invalid reply id '{reply_id}' (use snake_case)")
            clip = _clip(replies, str(reply_id))
            if clip is not None:
                talk.replies[str(reply_id)] = clip
    talk.off_topic_reply = block.text("off_topic_reply", required=True) or ""
    talk.thinking = _clip(block, "thinking")
    talk.not_understood = _clip(block, "not_understood")
    if "idle" in block.data:
        talk.idle = _clip(block, "idle", ("text", "style", "after"))
        idle = block.mapping("idle")
        if talk.idle is not None and idle is not None:
            talk.idle.after = idle.duration("after")
            if "after" not in idle.data:
                idle.error(None, "missing field 'after' (for example 25s)")
    for index, value in enumerate(block.items("end_rules"), start=1):
        rule = _sub(block, value, f"end rule {index}", "end_rules")
        if rule is None:
            continue
        rule.check_fields(("if", "outcome"), ("outcome",))
        outcome = rule.text("outcome", required=True) or ""
        if outcome and outcome not in OUTCOMES:
            rule.error("outcome", f"unknown outcome '{outcome}' (use success, partial or failure)")
        talk.end_rules.append(EndRule(outcome=outcome, line=rule.line, if_=rule.expr("if")))
    outcomes = block.mapping("outcomes")
    if outcomes:
        outcomes.check_fields(OUTCOMES)
        talk.field_lines.update({f"outcomes.{key}": line for key, line in outcomes.lines().items()})
        for name in OUTCOMES:
            target = outcomes.text(name)
            if target:
                talk.outcomes[name] = target
    for index, value in enumerate(block.items("tap_options"), start=1):
        option = _sub(block, value, f"tap option {index}", "tap_options")
        if option is None:
            continue
        option.check_fields(("label", "intent", "if"), ("label", "intent"))
        talk.tap_options.append(
            TapOption(
                label=option.text("label", required=True) or "",
                intent=option.text("intent", required=True) or "",
                line=option.line,
                if_=option.expr("if"),
            )
        )
    debrief = block.mapping("debrief")
    if debrief:
        debrief.check_fields(OUTCOMES)
        talk.field_lines.update({f"debrief.{key}": line for key, line in debrief.lines().items()})
        for name in OUTCOMES:
            text = debrief.text(name, max_len=MAX_DEBRIEF)
            if text:
                talk.debrief[name] = text
    return talk


def _parse_intent(block: _Block, value: Any, index: int) -> Intent | None:
    sub = _sub(block, value, f"intent {index}", "intents")
    if sub is None:
        return None
    intent_id = sub.data.get("id")
    if isinstance(intent_id, str):
        sub.context = f"{block.context}: intent '{intent_id}'"
    sub.check_fields(INTENT_FIELDS, ("id", "description", "examples", "reply"))
    intent = Intent(id=sub.text("id", required=True) or "", line=sub.line, field_lines=sub.lines())
    if intent.id and not SNAKE.match(intent.id):
        sub.error("id", f"invalid intent id '{intent.id}' (use snake_case)")
    intent.description = sub.text("description", required=True) or ""
    examples = sub.data.get("examples")
    if examples is not None:
        if not isinstance(examples, list) or not all(isinstance(item, str) for item in examples):
            sub.error("examples", "field 'examples' must be a list of sentences")
        else:
            intent.examples = list(examples)
            if not 2 <= len(examples) <= 5:
                sub.error("examples", f"an intent needs 2 to 5 examples (found {len(examples)})")
    intent.reply = sub.text("reply", required=True) or ""
    intent.requires = sub.expr("requires")
    intent.else_ = sub.text("else")
    intent.set = sub.flags("set")
    intent.unset = sub.flags("unset")
    outcome = sub.text("outcome")
    if outcome and outcome not in OUTCOMES:
        sub.error("outcome", f"unknown outcome '{outcome}' (use success, partial or failure)")
    intent.outcome = outcome
    critical = sub.data.get("critical", False)
    if not isinstance(critical, bool):
        sub.error("critical", "field 'critical' must be true or false")
    intent.critical = critical is True
    return intent


# Cast ---------------------------------------------------------------------------------------------------------


def parse_cast(text: str, file: str = CAST_FILE) -> tuple[dict[str, CastMember], list[Finding]]:
    """Parse `cast.yaml` (PRD 12). Engine ids and reference files are checked by the validator."""
    report = Reporter(file)
    cast: dict[str, CastMember] = {}
    try:
        data = load_yaml(text.removeprefix("\ufeff"))
    except yaml.YAMLError as exc:
        report.error(_yaml_error_line(exc) or 1, _yaml_error_text(exc))
        return cast, report.findings
    if not isinstance(data, dict) or not data:
        report.error(1, "the cast file must map each cast name to its voice settings")
        return cast, report.findings
    root = _Block(data, 0, report, "cast")
    for key, line in getattr(data, "duplicates", []):
        report.error(line, f"cast name '{key}' is defined twice")
    for name, value in data.items():
        line = root.line_of(name)
        if not isinstance(name, str) or not CAST_NAME.match(name):
            report.error(line, f"invalid cast name '{name}' (use uppercase, for example BASTIEN)")
            continue
        if not isinstance(value, dict):
            report.error(line, f"cast {name}: settings must be a mapping")
            continue
        cast[name] = _parse_member(name, _Block(value, 0, report, f"cast {name}", anchor=line), line)
    return cast, report.findings


def _parse_member(name: str, block: _Block, line: int) -> CastMember:
    block.check_fields(CAST_FIELDS, ("display", "engine"))
    member = CastMember(name=name, line=line, field_lines=block.lines())
    member.display = block.text("display", required=True) or ""
    member.engine = block.text("engine", required=True) or ""
    member.voice = block.text("voice")
    member.reference = block.text("reference")
    if member.reference:
        path = Path(member.reference)
        if path.is_absolute() or ".." in path.parts:
            block.error("reference", f"invalid reference '{member.reference}': give a path inside assets/")
    if not member.voice and not member.reference:
        block.error(None, "missing field 'voice' (or 'reference' to clone a recording)")
    member.style = block.text("style")
    spatial = block.data.get("spatial")
    if spatial is not None:
        if spatial in ("world", "head"):
            member.spatial = spatial
        else:
            block.error("spatial", f"invalid spatial '{spatial}' (use world or head)")
    if "pos" in block.data:
        member.pos = units.parse_position(block.data["pos"])
        if member.pos is None:
            block.error(
                "pos", f"invalid position '{block.data['pos']}' (use <direction>-<distance>, for example front-mid)"
            )
    room = block.data.get("room")
    if room is not None:
        if room in units.ROOMS:
            member.room = room
        else:
            block.error("room", f"invalid room '{room}' (use {', '.join(units.ROOMS)})")
    occluded = block.data.get("occluded")
    if occluded is not None:
        if isinstance(occluded, bool):
            member.occluded = occluded
        else:
            block.error("occluded", "field 'occluded' must be true or false")
    if "vol" in block.data:
        gain = units.parse_gain(block.data["vol"])
        if gain is None:
            block.error("vol", f"invalid gain '{block.data['vol']}' (use -3dB)")
        else:
            member.vol = gain
    member.plain_prefix = block.text("plain_prefix")
    return member


# Files --------------------------------------------------------------------------------------------------------


def load_story(folder: Path) -> tuple[Story, list[Finding]]:
    """Read `story.score.md` and `cast.yaml` from a story folder."""
    return load_files(folder / SCORE_FILE, folder / CAST_FILE, expected_id=folder.resolve().name)


def load_files(score_path: Path, cast_path: Path, expected_id: str | None = None) -> tuple[Story, list[Finding]]:
    """Read a partition and a cast file. `expected_id` defaults to the file name without `.score.md`."""
    findings: list[Finding] = []
    score_name = score_path.name
    if expected_id is None and score_name.endswith(".score.md") and score_name != SCORE_FILE:
        expected_id = score_name[: -len(".score.md")]
    story = Story(front=FrontMatter(), score_file=score_name, cast_file=cast_path.name)
    story.folder = str(score_path.parent)
    story.expected_id = expected_id
    score_text = _read(score_path, findings)
    if score_text is not None:
        story.front, story.nodes, score_findings = parse_score(score_text, score_name)
        findings.extend(score_findings)
    cast_text = _read(cast_path, findings)
    if cast_text is not None:
        story.cast, cast_findings = parse_cast(cast_text, cast_path.name)
        findings.extend(cast_findings)
    return story, findings


def _read(path: Path, findings: list[Finding]) -> str | None:
    """The text of a UTF-8 file, or None with an error finding."""
    if not path.is_file():
        findings.append(Finding(path.name, None, "error", f"file not found: {path}"))
        return None
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        findings.append(Finding(path.name, None, "error", f"cannot read {path}: {exc}"))
        return None
