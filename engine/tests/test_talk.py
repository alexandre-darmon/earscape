"""Turn algorithm vectors shared with the web player (spec/talk-rules-cases.json)."""

from __future__ import annotations

import json

import pytest

from immerscore.score import talk
from immerscore.score.parser import load_story

from .conftest import REFERENCE_STORY, SPEC

CASES = json.loads((SPEC / "talk-rules-cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["cases"], ids=lambda case: case["id"])
def test_turn_algorithm_vectors(case):
    rules = talk.TalkRules.from_dict(CASES["talks"][case["talk"]])
    steps = [step.to_dict() for step in talk.run(rules, case["flags"], case["inputs"])]
    assert steps == case["steps"]


def _bastien() -> talk.TalkRules:
    story, findings = load_story(REFERENCE_STORY)
    assert not [item for item in findings if item.level == "error"]
    return talk.TalkRules.from_node(story.nodes["bastien"], story.front.flags)


def test_parsed_talk_node_gives_the_same_results_as_the_vectors():
    rules = _bastien()
    for case in CASES["cases"]:
        if case["talk"] != "bastien":
            continue
        steps = [step.to_dict() for step in talk.run(rules, case["flags"], case["inputs"])]
        assert steps == case["steps"], case["id"]


def test_visible_tap_options_follow_the_flags():
    rules = _bastien()
    labels = [option.intent for option in rules.visible_tap_options({"clue_lantern"})]
    assert labels == ["order", "open_question", "clue"]
    labels = [option.intent for option in rules.visible_tap_options({"clue_lullaby", "need_found"})]
    assert labels == ["order", "generic_proposal", "fit_proposal"]


def test_unknown_intent_is_rejected():
    rules = _bastien()
    with pytest.raises(talk.TalkError):
        rules.step(rules.start([]), "dance")


def test_no_input_after_the_end():
    rules = _bastien()
    state, _ = rules.step(rules.start(["need_found"]), "fit_proposal")
    assert state.ended
    with pytest.raises(talk.TalkError):
        rules.step(state, "order")


def test_else_cycle_raises_instead_of_looping():
    rules = talk.TalkRules(
        max_turns=2,
        intents=[
            talk.IntentRule("a", "ra", requires="x", else_="b"),
            talk.IntentRule("b", "rb", requires="x", else_="a"),
        ],
        off_topic_reply="r_off",
        end_rules=[talk.EndRuleSpec("failure")],
        outcomes={"failure": "end"},
        flags=["x"],
    )
    with pytest.raises(talk.TalkError):
        rules.step(rules.start([]), "a")
