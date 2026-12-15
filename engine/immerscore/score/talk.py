"""Turn algorithm of talk scenes (PRD 11.9).

The web player runs the same algorithm in web/lib/runtime/talk.ts. Both pass the vectors of
spec/talk-rules-cases.json. The engine uses it for reachable-state exploration and talk evals.

Steps for one input (an intent id, `off_topic` or `not_understood`):
1. `not_understood` is allowed once per talk and uses no turn. A second one becomes `off_topic`.
2. While the intent has a `requires` that is false, replace it with its `else` (default `off_topic`).
3. Play its reply and apply `set`, then `unset`.
4. If the intent has an `outcome`, the talk ends there, without counting a turn.
5. Otherwise count one turn. When turns reach `max_turns`, the first end rule that holds gives the outcome.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from . import expr

OFF_TOPIC = "off_topic"
NOT_UNDERSTOOD = "not_understood"


class TalkError(ValueError):
    """The talk definition or the input is invalid (unknown intent, `else` cycle, talk already ended)."""


@dataclass(frozen=True)
class IntentRule:
    id: str
    reply: str
    requires: str | None = None
    else_: str | None = None
    set: tuple[str, ...] = ()
    unset: tuple[str, ...] = ()
    outcome: str | None = None
    critical: bool = False


@dataclass(frozen=True)
class EndRuleSpec:
    outcome: str
    if_: str | None = None


@dataclass(frozen=True)
class TapRule:
    label: str
    intent: str
    if_: str | None = None


@dataclass(frozen=True)
class TalkState:
    flags: frozenset[str]
    turn: int = 0
    not_understood_used: bool = False
    ended: bool = False
    outcome: str | None = None
    next: str | None = None


@dataclass(frozen=True)
class Step:
    """The result of one input, in the shape of the steps of spec/talk-rules-cases.json."""

    input: str
    intent: str
    else_applied: bool
    reply: str
    outcome: str | None
    ended: bool
    next: str | None
    turn: int
    flags: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "input": self.input,
            "intent": self.intent,
            "else_applied": self.else_applied,
            "reply": self.reply,
            "outcome": self.outcome,
            "ended": self.ended,
            "next": self.next,
            "turn": self.turn,
            "flags": list(self.flags),
        }


class TalkRules:
    """The rules of one talk node, independent of where they were read from."""

    def __init__(
        self,
        *,
        max_turns: int,
        intents: Iterable[IntentRule],
        off_topic_reply: str,
        end_rules: Iterable[EndRuleSpec],
        outcomes: Mapping[str, str],
        tap_options: Iterable[TapRule] = (),
        flags: Iterable[str] | None = None,
    ):
        self.max_turns = max_turns
        self.intents = {intent.id: intent for intent in intents}
        self.off_topic_reply = off_topic_reply
        self.end_rules = list(end_rules)
        self.outcomes = dict(outcomes)
        self.tap_options = list(tap_options)
        self.flags = list(flags) if flags is not None else None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TalkRules:
        """Build from a manifest-like dict, as in spec/talk-rules-cases.json and manifest.json."""
        intents = [
            IntentRule(
                id=item["id"],
                reply=item["reply"],
                requires=item.get("requires"),
                else_=item.get("else"),
                set=tuple(item.get("set") or ()),
                unset=tuple(item.get("unset") or ()),
                outcome=item.get("outcome"),
                critical=bool(item.get("critical", False)),
            )
            for item in data["intents"]
        ]
        return cls(
            max_turns=int(data["max_turns"]),
            intents=intents,
            off_topic_reply=data["off_topic_reply"],
            end_rules=[EndRuleSpec(rule["outcome"], rule.get("if")) for rule in data["end_rules"]],
            outcomes=data["outcomes"],
            tap_options=[TapRule(opt["label"], opt["intent"], opt.get("if")) for opt in data.get("tap_options", [])],
            flags=data.get("flags"),
        )

    @classmethod
    def from_node(cls, talk: Any, flags: Iterable[str] | None = None) -> TalkRules:
        """Build from a parsed `model.Talk` node. `flags` are the flags declared in the front matter."""
        intents = [
            IntentRule(
                id=intent.id,
                reply=intent.reply,
                requires=intent.requires,
                else_=intent.else_,
                set=tuple(intent.set),
                unset=tuple(intent.unset),
                outcome=intent.outcome,
                critical=intent.critical,
            )
            for intent in talk.intents
        ]
        return cls(
            max_turns=talk.max_turns,
            intents=intents,
            off_topic_reply=talk.off_topic_reply,
            end_rules=[EndRuleSpec(rule.outcome, rule.if_) for rule in talk.end_rules],
            outcomes=talk.outcomes,
            tap_options=[TapRule(opt.label, opt.intent, opt.if_) for opt in talk.tap_options],
            flags=flags,
        )

    def start(self, flags: Iterable[str]) -> TalkState:
        return TalkState(flags=frozenset(flags))

    def holds(self, condition: str | None, flags: Iterable[str]) -> bool:
        """True when the condition is absent or evaluates to true."""
        return expr.is_true(condition, flags, self.flags)

    def resolve(self, intent_id: str, flags: Iterable[str]) -> tuple[str, bool]:
        """Apply `requires` and `else` (step 2). Returns the effective intent and whether `else` was applied."""
        current = intent_id
        else_applied = False
        seen: set[str] = set()
        while current != OFF_TOPIC:
            intent = self.intents.get(current)
            if intent is None:
                raise TalkError(f"unknown intent '{current}'")
            if intent.requires is None or self.holds(intent.requires, flags):
                break
            if current in seen:
                raise TalkError(f"'else' cycle through intent '{current}'")
            seen.add(current)
            current = intent.else_ or OFF_TOPIC
            else_applied = True
        return current, else_applied

    def step(self, state: TalkState, input_id: str) -> tuple[TalkState, Step]:
        """Apply one input to a state. Returns the new state and what happened."""
        if state.ended:
            raise TalkError("the talk has already ended")
        if input_id == NOT_UNDERSTOOD:
            if not state.not_understood_used:
                new = replace(state, not_understood_used=True)
                return new, self._step(input_id, NOT_UNDERSTOOD, False, NOT_UNDERSTOOD, new)
            input_effective = OFF_TOPIC
        else:
            input_effective = input_id
        intent_id, else_applied = self.resolve(input_effective, state.flags)
        flags = set(state.flags)
        if intent_id == OFF_TOPIC:
            reply, outcome = self.off_topic_reply, None
        else:
            intent = self.intents[intent_id]
            reply, outcome = intent.reply, intent.outcome
            flags |= set(intent.set)
            flags -= set(intent.unset)
        new = replace(state, flags=frozenset(flags))
        if outcome is not None:
            new = replace(new, ended=True, outcome=outcome, next=self.outcomes.get(outcome))
        else:
            new = replace(new, turn=state.turn + 1)
            if new.turn >= self.max_turns:
                final = self.end_outcome(new.flags)
                new = replace(new, ended=True, outcome=final, next=self.outcomes.get(final) if final else None)
        return new, self._step(input_id, intent_id, else_applied, reply, new)

    def end_outcome(self, flags: Iterable[str]) -> str | None:
        """Step 6: the first end rule whose `if` holds, or that has no `if`."""
        for rule in self.end_rules:
            if self.holds(rule.if_, flags):
                return rule.outcome
        return None

    def visible_tap_options(self, flags: Iterable[str]) -> list[TapRule]:
        """The tap options shown for this set of true flags."""
        return [option for option in self.tap_options if self.holds(option.if_, flags)]

    def inputs(self) -> list[str]:
        """Every input worth trying during exploration: each intent, then `off_topic`."""
        return [*self.intents, OFF_TOPIC]

    @staticmethod
    def _step(input_id: str, intent: str, else_applied: bool, reply: str, state: TalkState) -> Step:
        return Step(
            input=input_id,
            intent=intent,
            else_applied=else_applied,
            reply=reply,
            outcome=state.outcome,
            ended=state.ended,
            next=state.next,
            turn=state.turn,
            flags=tuple(sorted(state.flags)),
        )


def run(rules: TalkRules, flags: Iterable[str], inputs: Iterable[str]) -> list[Step]:
    """Apply a sequence of inputs from a fresh state."""
    state = rules.start(flags)
    steps: list[Step] = []
    for input_id in inputs:
        state, step = rules.step(state, input_id)
        steps.append(step)
    return steps
