"""Expressions of PRD 11.10, parsed and evaluated without `eval`.

    expr := or
    or   := and ( "||" and )*
    and  := not ( "&&" not )*
    not  := "!" not | atom
    atom := FLAG | "true" | "false" | "(" expr ")"
    FLAG := [a-z][a-z0-9_]*

The whole expression is parsed first, then its flags are checked against the declared flags, so a
syntax error is reported before an unknown flag (contract in spec/expr-cases.json). The web player
has the same logic in web/lib/runtime/expr.ts.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache

_FLAG = re.compile(r"^[a-z][a-z0-9_]*$")
# Same limit as web/lib/runtime/expr.ts: deeper nesting of "(" and "!" is a syntax error, not a crash.
MAX_DEPTH = 100
_WORD = re.compile(r"[A-Za-z0-9_]+")


class ExprError(ValueError):
    """An invalid expression. `code` is `syntax` or `unknown_flag`."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Const:
    value: bool


@dataclass(frozen=True)
class Flag:
    name: str


@dataclass(frozen=True)
class Not:
    operand: Expr


@dataclass(frozen=True)
class And:
    operands: tuple[Expr, ...]


@dataclass(frozen=True)
class Or:
    operands: tuple[Expr, ...]


Expr = Const | Flag | Not | And | Or


def _tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    i = 0
    while i < len(text):
        char = text[i]
        if char.isspace():
            i += 1
        elif text.startswith("&&", i) or text.startswith("||", i):
            tokens.append(text[i : i + 2])
            i += 2
        elif char in "!()":
            tokens.append(char)
            i += 1
        else:
            match = _WORD.match(text, i)
            if not match:
                raise ExprError("syntax", f"unexpected character '{char}'")
            word = match.group(0)
            if word not in ("true", "false") and not _FLAG.match(word):
                raise ExprError("syntax", f"invalid flag name '{word}' (use lowercase snake_case)")
            tokens.append(word)
            i = match.end()
    return tokens


class _Parser:
    def __init__(self, tokens: list[str]):
        self.tokens = tokens
        self.pos = 0
        self.depth = 0

    def enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ExprError("syntax", f"expression nested deeper than {MAX_DEPTH} levels")

    def peek(self) -> str | None:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self) -> str | None:
        token = self.peek()
        self.pos += 1
        return token

    def parse_or(self) -> Expr:
        operands = [self.parse_and()]
        while self.peek() == "||":
            self.take()
            operands.append(self.parse_and())
        return operands[0] if len(operands) == 1 else Or(tuple(operands))

    def parse_and(self) -> Expr:
        operands = [self.parse_not()]
        while self.peek() == "&&":
            self.take()
            operands.append(self.parse_not())
        return operands[0] if len(operands) == 1 else And(tuple(operands))

    def parse_not(self) -> Expr:
        if self.peek() == "!":
            self.take()
            self.enter()
            operand = self.parse_not()
            self.depth -= 1
            return Not(operand)
        return self.parse_atom()

    def parse_atom(self) -> Expr:
        token = self.take()
        if token is None:
            raise ExprError("syntax", "unexpected end of expression")
        if token == "(":
            self.enter()
            inner = self.parse_or()
            if self.take() != ")":
                raise ExprError("syntax", "missing ')'")
            self.depth -= 1
            return inner
        if token == "true":
            return Const(True)
        if token == "false":
            return Const(False)
        if _FLAG.match(token):
            return Flag(token)
        raise ExprError("syntax", f"unexpected '{token}'")


@lru_cache(maxsize=1024)
def parse(text: str) -> Expr:
    """Parse an expression. Raises ExprError(code='syntax')."""
    if not isinstance(text, str) or not text.strip():
        raise ExprError("syntax", "empty expression")
    parser = _Parser(_tokenize(text))
    expr = parser.parse_or()
    if parser.peek() is not None:
        raise ExprError("syntax", f"unexpected '{parser.peek()}'")
    return expr


def flags_of(expr: Expr) -> set[str]:
    """Every flag name read by an expression."""
    if isinstance(expr, Flag):
        return {expr.name}
    if isinstance(expr, Not):
        return flags_of(expr.operand)
    if isinstance(expr, And | Or):
        found: set[str] = set()
        for operand in expr.operands:
            found |= flags_of(operand)
        return found
    return set()


def compile_expr(text: str, declared: Iterable[str] | None = None) -> Expr:
    """Parse, then check that every flag is declared. Raises ExprError."""
    expr = parse(text)
    if declared is not None:
        known = set(declared)
        unknown = sorted(flags_of(expr) - known)
        if unknown:
            raise ExprError("unknown_flag", f"unknown flag '{unknown[0]}'")
    return expr


def evaluate(expr: Expr, true_flags: Iterable[str]) -> bool:
    """Evaluate with the given flags true and every other flag false."""
    flags = true_flags if isinstance(true_flags, set | frozenset) else set(true_flags)
    return _eval(expr, flags)


def _eval(expr: Expr, flags: set[str] | frozenset[str]) -> bool:
    if isinstance(expr, Const):
        return expr.value
    if isinstance(expr, Flag):
        return expr.name in flags
    if isinstance(expr, Not):
        return not _eval(expr.operand, flags)
    if isinstance(expr, And):
        return all(_eval(operand, flags) for operand in expr.operands)
    return any(_eval(operand, flags) for operand in expr.operands)


def is_true(text: str | None, true_flags: Iterable[str], declared: Iterable[str] | None = None) -> bool:
    """Evaluate an optional condition: None means always true."""
    if text is None:
        return True
    return evaluate(compile_expr(text, declared), true_flags)
