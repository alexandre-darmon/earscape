"""Expression vectors shared with the web player (spec/expr-cases.json)."""

from __future__ import annotations

import json

import pytest

from immerscore.score import expr

from .conftest import SPEC

CASES = json.loads((SPEC / "expr-cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES["valid"], ids=lambda case: f"{case['expr']!r}-{case['true_flags']}")
def test_valid_expressions(case):
    parsed = expr.compile_expr(case["expr"], CASES["flags"])
    assert expr.evaluate(parsed, case["true_flags"]) is case["expected"]


@pytest.mark.parametrize("case", CASES["invalid"], ids=lambda case: repr(case["expr"]))
def test_invalid_expressions(case):
    with pytest.raises(expr.ExprError) as error:
        expr.compile_expr(case["expr"], CASES["flags"])
    assert error.value.code == case["error"]


def test_syntax_error_wins_over_unknown_flag():
    with pytest.raises(expr.ExprError) as error:
        expr.compile_expr("zz &&", ["a"])
    assert error.value.code == "syntax"


def test_flags_of_lists_every_flag():
    assert expr.flags_of(expr.parse("!(a && b) || c")) == {"a", "b", "c"}


def test_is_true_treats_none_as_always_true():
    assert expr.is_true(None, [])
    assert not expr.is_true("a", [], ["a"])


def test_nesting_limit_matches_the_web_runtime():
    assert expr.evaluate(expr.compile_expr("!" * 100 + "a", ["a"]), []) is False  # an even number of negations
    assert expr.evaluate(expr.compile_expr("(" * 100 + "a" + ")" * 100, ["a"]), ["a"]) is True
    for text in ("!" * 101 + "a", "(" * 101 + "a" + ")" * 101, "(" * 5000 + "a" + ")" * 5000):
        with pytest.raises(expr.ExprError) as error:
            expr.compile_expr(text, ["a"])
        assert error.value.code == "syntax"


def test_long_flat_chains_do_not_recurse():
    text = " || ".join(["a"] * 5000)
    assert expr.evaluate(expr.compile_expr(text, ["a"]), ["a"]) is True
