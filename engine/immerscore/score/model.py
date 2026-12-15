"""Data model of a partition (PRD 11) and of its cast file (PRD 12).

The parser fills these dataclasses and keeps a line number on everything, so the validator can
point the author to the exact line. Nothing here reads files or prints.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

from .units import Position

SCORE_FILE = "story.score.md"
CAST_FILE = "cast.yaml"
END = "END"
NARRATOR = "NARRATOR"
NODE_TYPES = ("scene", "choice", "talk")
CUE_TYPES = ("AMBIENCE", "MUSIC", "SFX", "SING", "PAUSE", "MOVE", "STOP")
OUTCOMES = ("success", "partial", "failure")
RESERVED_INTENTS = ("off_topic", "not_understood")


@dataclass
class Finding:
    """One message of `immerscore check`: `story.score.md:42: error: ...`."""

    file: str
    line: int | None
    level: str  # "error", "warning" or "info"
    message: str

    def format(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{where}: {self.level}: {self.message}"

    def to_dict(self) -> dict[str, Any]:
        return {"file": self.file, "line": self.line, "level": self.level, "message": self.message}


@dataclass
class FrontMatter:
    id: str = ""
    title: str = ""
    lang: str = ""
    version: str = ""
    status: str = ""
    start: str = ""
    flags: list[str] = field(default_factory=list)
    line_gap: float = 0.35
    room: str = "none"
    plain_voice: str = NARRATOR
    proper_nouns: list[str] = field(default_factory=list)
    line: int = 1
    field_lines: dict[str, int] = field(default_factory=dict)


@dataclass
class SpokenLine:
    """A dialogue line (`NAME: text`) or a narration paragraph spoken by NARRATOR."""

    line: int
    index: int  # 1-based among the spoken lines of its scene, used in asset refs `<node>:<n>`
    who: str
    text: str
    narration: bool = False
    direction: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    kind: str = "line"


@dataclass
class Cue:
    """A sound cue `[TYPE description | params]` (PRD 11.5)."""

    line: int
    index: int  # 1-based among the cues of its scene, used in asset refs `<node>:cue:<n>`
    type: str
    description: str
    params: dict[str, Any] = field(default_factory=dict)
    id: str | None = None
    who: str | None = None  # SING: the cast name that sings
    target: str | None = None  # MOVE: cue id or cast name; STOP: cue id, AMBIENCE or MUSIC
    kind: str = "cue"


@dataclass
class StateChange:
    """`@set flag ...` or `@unset flag ...`, applied when the scene ends."""

    line: int
    op: str  # "set" or "unset"
    flags: list[str]


@dataclass
class Transition:
    """`-> target` or `-> target if <expr>`."""

    line: int
    to: str
    if_: str | None = None


@dataclass
class Scene:
    id: str
    line: int
    items: list[SpokenLine | Cue] = field(default_factory=list)
    changes: list[StateChange] = field(default_factory=list)
    transitions: list[Transition] = field(default_factory=list)
    type: str = "scene"

    @property
    def lines(self) -> list[SpokenLine]:
        return [item for item in self.items if isinstance(item, SpokenLine)]

    @property
    def cues(self) -> list[Cue]:
        return [item for item in self.items if isinstance(item, Cue)]


@dataclass
class Clip:
    """A spoken talk clip: a reply, `thinking`, `not_understood`, `idle` or a choice reprompt."""

    text: str
    line: int
    style: str | None = None
    who: str | None = None
    after: float | None = None


@dataclass
class ChoiceOption:
    label: str
    to: str
    line: int
    set: list[str] = field(default_factory=list)
    unset: list[str] = field(default_factory=list)
    if_: str | None = None


@dataclass
class Choice:
    id: str
    line: int
    prompt: str = ""
    reprompt: Clip | None = None
    options: list[ChoiceOption] = field(default_factory=list)
    field_lines: dict[str, int] = field(default_factory=dict)
    type: str = "choice"


@dataclass
class Intent:
    id: str
    line: int
    description: str = ""
    examples: list[str] = field(default_factory=list)
    reply: str = ""
    requires: str | None = None
    else_: str | None = None
    set: list[str] = field(default_factory=list)
    unset: list[str] = field(default_factory=list)
    outcome: str | None = None
    critical: bool = False
    field_lines: dict[str, int] = field(default_factory=dict)


@dataclass
class EndRule:
    outcome: str
    line: int
    if_: str | None = None


@dataclass
class TapOption:
    label: str
    intent: str
    line: int
    if_: str | None = None


@dataclass
class Talk:
    id: str
    line: int
    character: str = ""
    goal: str = ""
    hidden_need: str = ""
    max_turns: int = 0
    intents: list[Intent] = field(default_factory=list)
    replies: dict[str, Clip] = field(default_factory=dict)
    off_topic_reply: str = ""
    thinking: Clip | None = None
    not_understood: Clip | None = None
    idle: Clip | None = None
    end_rules: list[EndRule] = field(default_factory=list)
    outcomes: dict[str, str] = field(default_factory=dict)
    tap_options: list[TapOption] = field(default_factory=list)
    debrief: dict[str, str] = field(default_factory=dict)
    field_lines: dict[str, int] = field(default_factory=dict)
    type: str = "talk"

    def intent(self, intent_id: str) -> Intent | None:
        for intent in self.intents:
            if intent.id == intent_id:
                return intent
        return None


Node = Scene | Choice | Talk


@dataclass
class CastMember:
    name: str
    line: int
    display: str = ""
    engine: str = ""
    voice: str | None = None
    reference: str | None = None
    style: str | None = None
    spatial: str = "world"
    pos: Position | None = None
    room: str | None = None
    occluded: bool = False
    vol: float = 0.0
    plain_prefix: str | None = None
    field_lines: dict[str, int] = field(default_factory=dict)


@dataclass
class Story:
    """A parsed partition with its cast."""

    front: FrontMatter
    nodes: dict[str, Node] = field(default_factory=dict)
    cast: dict[str, CastMember] = field(default_factory=dict)
    score_file: str = SCORE_FILE
    cast_file: str = CAST_FILE
    folder: str | None = None  # story folder, used to find assets/
    expected_id: str | None = None  # the front matter id must equal the folder name


def to_plain(value: Any) -> Any:
    """Convert model objects to JSON-ready values. `if_` becomes `if`, `else_` becomes `else`."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        result: dict[str, Any] = {}
        for item in dataclasses.fields(value):
            if item.name == "field_lines":
                continue
            key = item.name[:-1] if item.name.endswith("_") else item.name
            result[key] = to_plain(getattr(value, item.name))
        return result
    if isinstance(value, dict):
        return {str(key): to_plain(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [to_plain(item) for item in value]
    return value
