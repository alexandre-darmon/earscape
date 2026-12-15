"""Validation of a story (PRD 11.11) and of its cast file (PRD 12).

`check_story(folder)` parses, validates and computes the stats. Reachable states are explored
depth-first with the set of true flags as the state, at most 10,000 states. In a talk node, every
intent and `off_topic` is tried at each turn, because voice input can produce any of them.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import expr, graph
from .model import (
    END,
    NARRATOR,
    OUTCOMES,
    RESERVED_INTENTS,
    Choice,
    Cue,
    Finding,
    Node,
    Scene,
    SpokenLine,
    Story,
    Talk,
    to_plain,
)
from .parser import Reporter, load_files, load_story
from .stats import Stats, scene_seconds, speech_seconds, static_stats
from .talk import TalkError, TalkRules, TalkState

MAX_STATES = 10_000
MAX_PATHS = 10_000
# Steps of the path enumeration. A story with many loops between choices has more simple paths than
# anyone can list; counting stops here so `check` stays under a second.
MAX_PATH_STEPS = 200_000
MAX_LINE_CHARS = 300
MAX_SCENE_SECONDS = 90.0
VISIBLE_MIN, VISIBLE_MAX = 2, 3
DEFAULT_TTS_ENGINES = ("voxtral", "chatterbox", "file", "fake")

State = tuple[str, frozenset[str]]


@dataclass
class CheckResult:
    story: Story
    findings: list[Finding]
    stats: Stats | None = None

    @property
    def errors(self) -> list[Finding]:
        return [item for item in self.findings if item.level == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [item for item in self.findings if item.level == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "counts": {"error": len(self.errors), "warning": len(self.warnings)},
            "findings": [item.to_dict() for item in self.findings],
            "stats": self.stats.to_dict() if self.stats else None,
            "story": to_plain(self.story),
            "graph": {
                "start": self.story.front.start,
                "nodes": {node.id: {"type": node.type, "line": node.line} for node in self.story.nodes.values()},
                "edges": [to_plain(edge) for edge in graph.edges(self.story)],
            },
        }


def check_story(folder: Path, tts_engines: Iterable[str] | None = None) -> CheckResult:
    """Parse and validate a story folder (`story.score.md` and `cast.yaml`)."""
    story, findings = load_story(folder)
    return _finish(story, findings, tts_engines)


def check_files(
    score_path: Path, cast_path: Path, expected_id: str | None = None, tts_engines: Iterable[str] | None = None
) -> CheckResult:
    """Same as check_story, for a partition and a cast file anywhere (used by the test fixtures)."""
    story, findings = load_files(score_path, cast_path, expected_id)
    return _finish(story, findings, tts_engines)


def _finish(story: Story, findings: list[Finding], tts_engines: Iterable[str] | None) -> CheckResult:
    validator = Validator(story, findings, tts_engines)
    stats = validator.run()
    unique: dict[tuple[str, int | None, str, str], Finding] = {}
    for item in validator.findings:
        unique.setdefault((item.file, item.line, item.level, item.message), item)
    files = {story.score_file: 0, story.cast_file: 1}
    ordered = sorted(unique.values(), key=lambda f: (files.get(f.file, 2), f.line or 0, f.level != "error"))
    return CheckResult(story, ordered, stats)


@dataclass
class _Exploration:
    """What the depth-first search over (node, flags) found."""

    visited: set[str] = field(default_factory=set)
    end_reached: bool = False
    truncated: bool = False  # stopped at MAX_STATES
    unreadable: bool = False  # reached a choice or talk whose YAML block could not be read (already reported)
    states: int = 0
    # Outgoing edges per state: (next state or None for END, min seconds, max seconds).
    edges: dict[State, list[tuple[State | None, float, float]]] = field(default_factory=dict)


class Validator:
    def __init__(self, story: Story, findings: list[Finding], tts_engines: Iterable[str] | None = None):
        self.story = story
        self.findings = findings
        self.score = Reporter(story.score_file, findings)
        self.cast_report = Reporter(story.cast_file, findings)
        self.tts_engines = tuple(tts_engines) if tts_engines else DEFAULT_TTS_ENGINES
        self.declared = set(story.front.flags)
        self.flags_set: dict[str, int] = {}
        self.flags_read: dict[str, int] = {}
        self.reported_choice: set[str] = set()
        self.reported_talk: set[str] = set()
        self.talk_rules: dict[str, TalkRules] = {}
        self.talk_memo: dict[tuple[str, frozenset[str]], dict[State | None, tuple[float, float]]] = {}

    # Entry point -----------------------------------------------------------------------------------------------

    def run(self) -> Stats:
        self.check_front_matter()
        for node in self.story.nodes.values():
            if isinstance(node, Scene):
                self.check_scene(node)
            elif isinstance(node, Choice):
                self.check_choice(node)
            else:
                self.check_talk(node)
        self.check_cast()
        self.check_predecessors()
        self.check_scene_cycles()
        exploration = self.explore()
        self.check_flag_usage()
        stats = static_stats(self.story)
        for scene_id, seconds in stats.scene_seconds.items():
            if seconds > MAX_SCENE_SECONDS:
                node = self.story.nodes[scene_id]
                self.score.warning(
                    node.line, f"scene '{scene_id}' is estimated at {round(seconds)} seconds, over 90: split it"
                )
        self.path_stats(exploration, stats)
        return stats

    # Helpers ---------------------------------------------------------------------------------------------------

    def is_node(self, target: str) -> bool:
        return target in self.story.nodes

    def check_target(self, line: int, target: str, what: str, prefix: str = "") -> None:
        if target and target != END and not self.is_node(target):
            self.score.error(line, f"{prefix}{what} to unknown node '{target}'")

    def check_expr(self, line: int, text: str | None, prefix: str = "") -> None:
        if text is None:
            return
        try:
            parsed = expr.parse(text)
        except expr.ExprError as exc:
            self.score.error(line, f"{prefix}expression syntax error in '{text}': {exc.message}")
            return
        for flag in sorted(expr.flags_of(parsed)):
            self.flags_read.setdefault(flag, line)
            if flag not in self.declared:
                self.score.error(line, f"{prefix}unknown flag '{flag}' in '{text}'")

    def check_flags(self, line: int, flags: Iterable[str], prefix: str = "", sets: bool = True) -> None:
        for flag in flags:
            if flag not in self.declared:
                self.score.error(line, f"{prefix}unknown flag '{flag}'")
            elif sets:
                self.flags_set.setdefault(flag, line)

    def check_cast_name(self, line: int, name: str, prefix: str = "") -> None:
        if name and name not in self.story.cast:
            self.score.error(line, f"{prefix}unknown cast name '{name}'")

    def check_spoken_length(self, line: int, text: str, prefix: str = "") -> None:
        if len(text) > MAX_LINE_CHARS:
            self.score.warning(
                line,
                f"{prefix}spoken line of {len(text)} characters, over {MAX_LINE_CHARS}: split it (TTS quality drops)",
            )

    def holds(self, condition: str | None, flags: frozenset[str]) -> bool:
        """Evaluate a condition during exploration. An invalid expression counts as false (already reported)."""
        if condition is None:
            return True
        try:
            return expr.evaluate(expr.parse(condition), flags)
        except expr.ExprError:
            return False

    # Front matter ----------------------------------------------------------------------------------------------

    def check_front_matter(self) -> None:
        front = self.story.front
        lines = front.field_lines
        expected = self.story.expected_id
        if front.id and expected and front.id != expected:
            self.score.error(
                lines.get("id", 1), f"front matter: id '{front.id}' must equal the folder name '{expected}'"
            )
        if front.start and not self.is_node(front.start):
            self.score.error(lines.get("start", 1), f"front matter: start '{front.start}' is not a node")
        if self.story.cast and front.plain_voice not in self.story.cast:
            self.score.error(
                lines.get("variants", 1),
                f"front matter: unknown cast name '{front.plain_voice}' in variants.plain.voice",
            )

    # Scenes ----------------------------------------------------------------------------------------------------

    def check_scene(self, scene: Scene) -> None:
        narrator_reported = False
        cue_ids: dict[str, Cue] = {}
        has_ambience = has_music = False
        for item in scene.items:
            if isinstance(item, SpokenLine):
                if item.narration:
                    if not narrator_reported and self.story.cast and NARRATOR not in self.story.cast:
                        self.score.error(
                            item.line, f"unknown cast name '{NARRATOR}' (narration is spoken by {NARRATOR})"
                        )
                        narrator_reported = True
                else:
                    self.check_cast_name(item.line, item.who)
                self.check_spoken_length(item.line, item.text)
                continue
            self.check_cue(item, cue_ids, has_ambience, has_music)
            if item.type == "AMBIENCE":
                has_ambience = True
            elif item.type == "MUSIC":
                has_music = True
            if item.id:
                cue_ids[item.id] = item
        for change in scene.changes:
            self.check_flags(change.line, change.flags, sets=change.op == "set")
        for transition in scene.transitions:
            self.check_target(transition.line, transition.to, "transition")
            self.check_expr(transition.line, transition.if_)
        if not has_ambience:
            self.score.warning(
                scene.line, f"scene '{scene.id}' has no AMBIENCE: the rich variant would have a silent bed"
            )
        if not any(isinstance(item, SpokenLine) for item in scene.items):
            self.score.warning(
                scene.line,
                f"scene '{scene.id}' has no spoken line: its plain segment would be silent, "
                "and the blocking loudness evals of the render would fail",
            )

    def check_cue(self, cue: Cue, cue_ids: dict[str, Cue], has_ambience: bool, has_music: bool) -> None:
        if cue.type == "SING" and cue.who:
            self.check_cast_name(cue.line, cue.who)
        if cue.type == "STOP" and cue.target:
            playing = {"AMBIENCE": has_ambience, "MUSIC": has_music}
            if cue.target in playing:
                if not playing[cue.target]:
                    self.score.error(cue.line, f"STOP on an unknown id: no {cue.target} plays earlier in this scene")
            elif cue.target not in cue_ids:
                self.score.error(
                    cue.line,
                    f"STOP on an unknown id '{cue.target}' (no cue with id={cue.target} earlier in this scene)",
                )
        if cue.type == "MOVE" and cue.target:
            if cue.target.isupper():
                if cue.target not in self.story.cast:
                    self.score.error(cue.line, f"MOVE on an unknown id '{cue.target}' (not a cast name)")
            elif cue.target not in cue_ids:
                self.score.error(
                    cue.line,
                    f"MOVE on an unknown id '{cue.target}' (no cue with id={cue.target} earlier in this scene)",
                )
            elif cue_ids[cue.target].type not in ("SFX", "SING"):
                self.score.error(cue.line, f"MOVE on '{cue.target}': only SFX and SING cues have a position")
        if "file" in cue.params and self.story.folder:
            path = Path(self.story.folder) / "assets" / cue.params["file"]
            if not path.is_file():
                self.score.error(cue.line, f"file not found: assets/{cue.params['file']}")

    # Choice ----------------------------------------------------------------------------------------------------

    def check_choice(self, choice: Choice) -> None:
        prefix = f"choice '{choice.id}': "
        if "options" in choice.field_lines and len(choice.options) < VISIBLE_MIN:
            # The manifest schema needs 2 options on every choice, reachable or not (render fails at export).
            self.reported_choice.add(choice.id)
            self.score.error(
                choice.line,
                f"choice '{choice.id}' has {_count(len(choice.options), 'option')}: "
                f"a choice needs at least {VISIBLE_MIN} options",
            )
        for option in choice.options:
            self.check_target(option.line, option.to, "option", prefix)
            self.check_flags(option.line, option.set, prefix)
            self.check_flags(option.line, option.unset, prefix, sets=False)
            self.check_expr(option.line, option.if_, prefix)
        if choice.reprompt:
            self.check_cast_name(choice.reprompt.line, choice.reprompt.who or NARRATOR, prefix + "reprompt: ")
            self.check_spoken_length(choice.reprompt.line, choice.reprompt.text, prefix)

    # Talk ------------------------------------------------------------------------------------------------------

    def check_talk(self, talk: Talk) -> None:
        prefix = f"talk '{talk.id}': "
        lines = talk.field_lines
        self.check_cast_name(lines.get("character", talk.line), talk.character, prefix)
        intent_ids: set[str] = set()
        for intent in talk.intents:
            if intent.id in RESERVED_INTENTS:
                self.score.error(intent.line, f"{prefix}intent id '{intent.id}' is reserved")
            elif intent.id in intent_ids:
                self.score.error(intent.line, f"{prefix}duplicate intent id '{intent.id}'")
            intent_ids.add(intent.id)
        for intent in talk.intents:
            ilines = intent.field_lines
            if intent.reply and intent.reply not in talk.replies:
                self.score.error(ilines.get("reply", intent.line), f"{prefix}unknown reply id '{intent.reply}'")
            if intent.else_ and intent.else_ != "off_topic" and intent.else_ not in intent_ids:
                self.score.error(ilines.get("else", intent.line), f"{prefix}else uses unknown intent '{intent.else_}'")
            self.check_expr(ilines.get("requires", intent.line), intent.requires, prefix)
            self.check_flags(ilines.get("set", intent.line), intent.set, prefix)
            self.check_flags(ilines.get("unset", intent.line), intent.unset, prefix, sets=False)
            if intent.outcome and intent.outcome in OUTCOMES and intent.outcome not in talk.outcomes:
                self.score.error(
                    ilines.get("outcome", intent.line), f"{prefix}outcome '{intent.outcome}' has no node in 'outcomes'"
                )
        self.check_else_cycles(talk, prefix)
        if talk.off_topic_reply and talk.off_topic_reply not in talk.replies:
            self.score.error(
                lines.get("off_topic_reply", talk.line), f"{prefix}unknown reply id '{talk.off_topic_reply}'"
            )
        if "end_rules" in lines and (not talk.end_rules or talk.end_rules[-1].if_ is not None):
            line = talk.end_rules[-1].line if talk.end_rules else lines["end_rules"]
            self.score.error(line, f"{prefix}end_rules without a final unconditional rule (the last rule has no 'if')")
        for rule in talk.end_rules:
            self.check_expr(rule.line, rule.if_, prefix)
            if rule.outcome in OUTCOMES and rule.outcome not in talk.outcomes:
                self.score.error(rule.line, f"{prefix}outcome '{rule.outcome}' has no node in 'outcomes'")
        for outcome, target in talk.outcomes.items():
            if target != END and not self.is_node(target):
                line = lines.get(f"outcomes.{outcome}", lines.get("outcomes", talk.line))
                self.score.error(line, f"{prefix}unknown outcome node '{target}' for {outcome}")
            if "debrief" in lines and outcome not in talk.debrief:
                self.score.error(lines["debrief"], f"{prefix}debrief missing for outcome '{outcome}'")
        if "tap_options" in lines and len(talk.tap_options) < VISIBLE_MIN:
            # The manifest schema needs 2 tap options on every talk, reachable or not.
            self.reported_talk.add(talk.id)
            self.score.error(
                lines["tap_options"],
                f"talk '{talk.id}' has {_count(len(talk.tap_options), 'tap option')}: "
                f"a talk needs at least {VISIBLE_MIN} tap options",
            )
        for option in talk.tap_options:
            if option.intent and option.intent not in intent_ids:
                self.score.error(option.line, f"{prefix}tap option uses unknown intent '{option.intent}'")
            self.check_expr(option.line, option.if_, prefix)
        for reply_id, clip in talk.replies.items():
            self.check_spoken_length(clip.line, clip.text, f"{prefix}reply '{reply_id}': ")
        for name in ("thinking", "not_understood", "idle"):
            clip = getattr(talk, name)
            if clip is not None:
                self.check_spoken_length(clip.line, clip.text, f"{prefix}{name}: ")

    def check_else_cycles(self, talk: Talk, prefix: str) -> None:
        by_id = {intent.id: intent for intent in talk.intents}
        reported: set[frozenset[str]] = set()
        for intent in talk.intents:
            chain = [intent.id]
            current = intent
            while current.requires is not None and current.else_ in by_id:
                next_id = current.else_
                if next_id in chain:
                    cycle = chain[chain.index(next_id) :] + [next_id]
                    key = frozenset(cycle)
                    if key not in reported:
                        reported.add(key)
                        first = by_id[cycle[0]]
                        line = first.field_lines.get("else", first.line)
                        self.score.error(line, f"{prefix}'else' cycle: {' -> '.join(cycle)}")
                    break
                chain.append(next_id)
                current = by_id[next_id]

    # Cast ------------------------------------------------------------------------------------------------------

    def check_cast(self) -> None:
        for member in self.story.cast.values():
            lines = member.field_lines
            prefix = f"cast {member.name}: "
            if member.engine and member.engine not in self.tts_engines:
                known = ", ".join(self.tts_engines)
                self.cast_report.error(
                    lines.get("engine", member.line), f"{prefix}unknown TTS engine '{member.engine}' (known: {known})"
                )
            if member.voice == "TODO":
                self.cast_report.warning(
                    lines.get("voice", member.line),
                    f"{prefix}voice is still TODO (render with a real engine will stop)",
                )
            if member.reference and self.story.folder:
                path = Path(self.story.folder) / "assets" / member.reference
                if not path.is_file():
                    self.cast_report.error(
                        lines.get("reference", member.line), f"{prefix}file not found: assets/{member.reference}"
                    )

    # Graph structure -------------------------------------------------------------------------------------------

    def check_predecessors(self) -> None:
        predecessors: dict[str, list[str]] = {node_id: [] for node_id in self.story.nodes}
        for edge in graph.edges(self.story):
            if edge.target in predecessors and edge.source not in predecessors[edge.target]:
                predecessors[edge.target].append(edge.source)
        for node in self.story.nodes.values():
            if isinstance(node, Scene):
                continue
            sources = predecessors[node.id]
            if len(sources) == 1 and isinstance(self.story.nodes[sources[0]], Scene):
                continue
            found = ", ".join(sources) if sources else "none"
            self.score.error(
                node.line, f"{node.type} '{node.id}' must have exactly one predecessor, a scene (found: {found})"
            )

    def check_scene_cycles(self) -> None:
        """A cycle made only of scenes would loop forever without the listener."""
        scenes = {node_id for node_id, node in self.story.nodes.items() if isinstance(node, Scene)}
        successors: dict[str, list[str]] = {node_id: [] for node_id in scenes}
        for edge in graph.edges(self.story):
            if edge.source in scenes and edge.target in scenes and edge.target not in successors[edge.source]:
                successors[edge.source].append(edge.target)
        order = list(self.story.nodes)
        for component in _strongly_connected(successors):
            if len(component) == 1 and component[0] not in successors[component[0]]:
                continue
            members = sorted(component, key=order.index)
            first = self.story.nodes[members[0]]
            cycle = " -> ".join([*members, members[0]])
            self.score.error(first.line, f"cycle without a choice or talk node: {cycle}")

    # Reachable states ------------------------------------------------------------------------------------------

    def explore(self) -> _Exploration:
        found = _Exploration()
        start = self.story.front.start
        if not self.is_node(start):
            return found
        stack: list[State] = [(start, frozenset())]
        seen: set[State] = set()
        while stack:
            state = stack.pop()
            if state in seen:
                continue
            if found.states >= MAX_STATES:
                found.truncated = True
                break
            seen.add(state)
            found.states += 1
            node_id, flags = state
            found.visited.add(node_id)
            out = self.successors(self.story.nodes[node_id], flags, found)
            found.edges[state] = out
            for target, _, _ in out:
                if target is None:
                    found.end_reached = True
                elif target not in seen:
                    stack.append(target)
        if found.truncated:
            self.score.warning(
                None, f"reachable-state exploration stopped after {MAX_STATES} states: some checks are incomplete"
            )
        if found.truncated or found.unreadable:
            return found
        if not found.end_reached:
            self.score.error(self.story.front.field_lines.get("start", 1), "no path from start reaches END")
        for node in self.story.nodes.values():
            if node.id not in found.visited:
                self.score.warning(node.line, f"{node.type} '{node.id}' is unreachable from start")
        return found

    def _target(self, target: str, flags: frozenset[str]) -> State | None | bool:
        """None for END, a state for a known node, False for an unknown node (already reported)."""
        if target == END:
            return None
        return (target, flags) if self.is_node(target) else False

    def successors(
        self, node: Node, flags: frozenset[str], found: _Exploration
    ) -> list[tuple[State | None, float, float]]:
        if _unreadable(node):
            found.unreadable = True  # what follows this node is unknown
            return []
        if isinstance(node, Scene):
            seconds = scene_seconds(node, self.story.front.line_gap)
            after = set(flags)
            for change in node.changes:
                if change.op == "set":
                    after |= set(change.flags)
                else:
                    after -= set(change.flags)
            new_flags = frozenset(after)
            for transition in node.transitions:
                if self.holds(transition.if_, new_flags):
                    target = self._target(transition.to, new_flags)
                    return [] if target is False else [(target, seconds, seconds)]
            return []
        if isinstance(node, Choice):
            visible = [option for option in node.options if self.holds(option.if_, flags)]
            if not VISIBLE_MIN <= len(visible) <= VISIBLE_MAX and node.id not in self.reported_choice:
                self.reported_choice.add(node.id)
                self.score.error(
                    node.line,
                    f"choice '{node.id}' has {_count(len(visible), 'visible option')} when the true flags are "
                    f"{_flag_list(flags)}: "
                    f"a choice needs {VISIBLE_MIN} or {VISIBLE_MAX} visible options",
                )
            out: list[tuple[State | None, float, float]] = []
            for option in visible:
                new_flags = frozenset((set(flags) | set(option.set)) - set(option.unset))
                target = self._target(option.to, new_flags)
                if target is not False:
                    out.append((target, 0.0, 0.0))
            return out
        endings = self.talk_endings(node, flags, found)
        return [(target, low, high) for target, (low, high) in endings.items()]

    def talk_endings(
        self, talk: Talk, flags: frozenset[str], found: _Exploration
    ) -> dict[State | None, tuple[float, float]]:
        """Every way out of a talk entered with these flags, with the min and max seconds of replies played."""
        key = (talk.id, flags)
        if key in self.talk_memo:
            return self.talk_memo[key]
        rules = self.talk_rules.get(talk.id)
        if rules is None:
            rules = self.talk_rules[talk.id] = TalkRules.from_node(talk)
        reply_seconds = {reply_id: speech_seconds(clip.text) for reply_id, clip in talk.replies.items()}
        memo: dict[tuple[int, frozenset[str]], dict[State | None, tuple[float, float]]] = {}

        def visit(turn: int, current: frozenset[str]) -> dict[State | None, tuple[float, float]]:
            if (turn, current) in memo:
                return memo[(turn, current)]
            memo[(turn, current)] = {}
            found.states += 1
            self.check_tap_options(talk, current)
            result: dict[State | None, tuple[float, float]] = {}
            for input_id in rules.inputs():
                try:
                    state, step = rules.step(TalkState(flags=current, turn=turn), input_id)
                except (TalkError, expr.ExprError, KeyError):
                    continue
                seconds = reply_seconds.get(step.reply, 0.0)
                if state.ended:
                    if state.next is None:
                        continue
                    target = self._target(state.next, state.flags)
                    if target is not False:
                        _merge(result, target, seconds, seconds)
                elif found.states < MAX_STATES:
                    for target, (low, high) in visit(state.turn, state.flags).items():
                        _merge(result, target, seconds + low, seconds + high)
                else:
                    found.truncated = True
            memo[(turn, current)] = result
            return result

        endings = visit(0, flags)
        self.talk_memo[key] = endings
        return endings

    def check_tap_options(self, talk: Talk, flags: frozenset[str]) -> None:
        if talk.id in self.reported_talk or "tap_options" not in talk.field_lines:
            return  # a missing field is reported by the parser
        visible = [option for option in talk.tap_options if self.holds(option.if_, flags)]
        if not VISIBLE_MIN <= len(visible) <= VISIBLE_MAX:
            self.reported_talk.add(talk.id)
            self.score.error(
                talk.field_lines.get("tap_options", talk.line),
                f"talk '{talk.id}' has {_count(len(visible), 'visible tap option')} when the true flags are "
                f"{_flag_list(flags)}: "
                f"a talk needs {VISIBLE_MIN} or {VISIBLE_MAX} visible tap options",
            )

    # Flags -----------------------------------------------------------------------------------------------------

    def check_flag_usage(self) -> None:
        if any(_unreadable(node) for node in self.story.nodes.values()):
            return  # the flags of the unreadable block are unknown
        for flag, line in self.flags_set.items():
            if flag not in self.flags_read:
                self.score.warning(line, f"flag '{flag}' is set but never read")
        for flag, line in self.flags_read.items():
            if flag in self.declared and flag not in self.flags_set:
                self.score.warning(line, f"flag '{flag}' is read but never set (it is always false)")

    # Paths -----------------------------------------------------------------------------------------------------

    def path_stats(self, found: _Exploration, stats: Stats) -> None:
        """Distinct node sequences from start to END, and their shortest and longest estimated durations.

        A path never visits the same state twice. Counting stops after MAX_PATHS paths or
        MAX_PATH_STEPS steps; the stats then say "more than".
        """
        start = self.story.front.start
        if not found.edges or not self.is_node(start):
            return
        paths: dict[tuple[str, ...], tuple[float, float]] = {}
        stack: list[tuple[State, tuple[str, ...], float, float, frozenset[State]]] = [
            ((start, frozenset()), (start,), 0.0, 0.0, frozenset({(start, frozenset())}))
        ]
        steps = 0
        while stack and steps < MAX_PATH_STEPS and len(paths) < MAX_PATHS:
            steps += 1
            state, nodes, low, high, on_path = stack.pop()
            for target, add_low, add_high in found.edges.get(state, []):
                if target is None:
                    old = paths.get(nodes)
                    new_low, new_high = low + add_low, high + add_high
                    paths[nodes] = (min(old[0], new_low), max(old[1], new_high)) if old else (new_low, new_high)
                elif target not in on_path:
                    stack.append((target, (*nodes, target[0]), low + add_low, high + add_high, on_path | {target}))
        stats.paths = len(paths)
        stats.paths_capped = bool(stack)
        if paths:
            stats.shortest = min(low for low, _ in paths.values())
            stats.longest = max(high for _, high in paths.values())


def _unreadable(node: Node) -> bool:
    """A choice or talk node whose YAML block is missing or invalid (already reported by the parser)."""
    return not isinstance(node, Scene) and not node.field_lines


def _merge(result: dict[State | None, tuple[float, float]], key: State | None, low: float, high: float) -> None:
    if key in result:
        old_low, old_high = result[key]
        result[key] = (min(old_low, low), max(old_high, high))
    else:
        result[key] = (low, high)


def _count(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def _flag_list(flags: frozenset[str]) -> str:
    return "{" + ", ".join(sorted(flags)) + "}" if flags else "{} (none)"


def _strongly_connected(successors: dict[str, list[str]]) -> list[list[str]]:
    """Tarjan's algorithm, iterative, so long chains of scenes do not hit the recursion limit."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[list[str]] = []
    counter = 0
    for root in successors:
        if root in index:
            continue
        work: list[tuple[str, int]] = [(root, 0)]
        while work:
            node, child = work.pop()
            if child == 0:
                index[node] = low[node] = counter
                counter += 1
                stack.append(node)
                on_stack.add(node)
            children = successors[node]
            if child < len(children):
                work.append((node, child + 1))
                nxt = children[child]
                if nxt not in index:
                    work.append((nxt, 0))
                elif nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
                continue
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                component: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    component.append(member)
                    if member == node:
                        break
                components.append(component)
    return components
