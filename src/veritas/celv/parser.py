"""
CEL-V surface-syntax parser (ARCHITECTURE §4.1).

A hand-written recursive-descent parser. Total and deterministic: it either
returns a well-formed AST or raises `ParseError` with a source offset. It never
guesses. Unknown units and unknown functions are hard errors, because
"inventing a binding is unrepresentable in the IR, not merely discouraged"
(ARCHITECTURE §8.2).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import List, Optional

from .ast import (
    AffineError,
    check_affine_wellformed,
    Add,
    And,
    BoolLit,
    Cmp,
    Const,
    Fn,
    FUNCTION_ENVELOPES,
    Monotone,
    Mul,
    Neg,
    Not,
    Or,
    Pow,
    ProbBound,
    Prop,
    Rollup,
    Sym,
    Term,
)
from .dimensions import DimensionError, lookup_unit


class ParseError(SyntaxError):
    pass


class DepthLimitError(ParseError):
    """Raised when nesting exceeds Parser.MAX_DEPTH.

    A subclass of ParseError so callers that catch ParseError still handle it as
    a clean 400 -- but distinct so the speculative parenthesis backtrack in
    parse_atom_prop does NOT swallow it. Swallowing it would send the parser
    down the term path, which recurses just as deep and re-triggers the stack
    exhaustion this bound exists to prevent. A depth-limit hit is terminal: no
    alternative parse of the same over-nested input is any shallower.
    """
    pass


TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<num>\d+\.\d+(?:[eE][+-]?\d+)?|\d+(?:[eE][+-]?\d+)?)
  | (?P<id>[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*)
  | (?P<op><=|>=|!=|==|[-+*/^()\[\],<>=])
    """,
    re.VERBOSE,
)

KEYWORDS = {"and", "or", "not", "true", "false", "P", "sum", "monotone", "complete", "partial"}


@dataclass
class Tok:
    kind: str
    text: str
    pos: int


def tokenize(src: str) -> List[Tok]:
    toks: List[Tok] = []
    i = 0
    while i < len(src):
        m = TOKEN_RE.match(src, i)
        if not m:
            raise ParseError(f"unexpected character {src[i]!r} at offset {i}")
        i = m.end()
        if m.lastgroup == "ws":
            continue
        toks.append(Tok(m.lastgroup or "?", m.group(), m.start()))
    return toks


def _rational(text: str) -> Fraction:
    """Parse a decimal literal into an *exact* rational. No float ever."""
    return Fraction(text)


class Parser:
    #: Maximum nesting depth. A recursive-descent parser consumes several Python
    #: stack frames per level of nesting -- the term path alone is
    #: parse_addsub -> parse_muldiv -> parse_unary -> parse_power -> parse_primary,
    #: ~5 frames per parenthesis. Without a bound, input like
    #: ``"x <= " + "(" * 900 + "1" + ")" * 900 + "[kg]"`` -- a few KB, far under
    #: the API's 1 MB body cap -- exhausts the C stack and raises RecursionError,
    #: which escapes the parser as an uncaught 500 (a crash, and a potential
    #: traceback leak) instead of a clean 400.
    #:
    #: The bound must trip BEFORE the stack does. With ~5 frames per level and
    #: CPython's default recursion limit of 1000, a limit of 120 leaves the
    #: parser tripping at ~600 frames -- comfortable headroom below 1000 for the
    #: frames already on the stack above the parser. 120 is also far deeper than
    #: any legitimate requirement, which nests single digits at most.
    MAX_DEPTH = 120

    def __init__(self, src: str) -> None:
        self.src = src
        self.toks = tokenize(src)
        self.i = 0
        self._depth = 0

    # -- plumbing --------------------------------------------------------

    def peek(self, k: int = 0) -> Optional[Tok]:
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else None

    def at(self, text: str) -> bool:
        t = self.peek()
        return t is not None and t.text == text

    def eat(self, text: str) -> Tok:
        t = self.peek()
        if t is None or t.text != text:
            got = "end of input" if t is None else repr(t.text)
            pos = len(self.src) if t is None else t.pos
            raise ParseError(f"expected {text!r} but found {got} at offset {pos}")
        self.i += 1
        return t

    def try_eat(self, text: str) -> bool:
        if self.at(text):
            self.i += 1
            return True
        return False

    # -- propositions ----------------------------------------------------

    def parse_prop(self) -> Prop:
        p = self.parse_or()
        if self.peek() is not None:
            t = self.peek()
            assert t is not None
            raise ParseError(f"trailing input {t.text!r} at offset {t.pos}")
        return p

    def parse_or(self) -> Prop:
        # Every parenthesised sub-expression and every function envelope
        # re-enters here, so this is the one choke point where nesting depth
        # increases. Guarding it bounds total recursion regardless of which
        # construct did the nesting.
        self._depth += 1
        if self._depth > self.MAX_DEPTH:
            raise DepthLimitError(
                f"expression nesting exceeds the maximum depth of {self.MAX_DEPTH}; "
                f"this is refused to prevent stack exhaustion"
            )
        try:
            args = [self.parse_and()]
            while self.try_eat("or"):
                args.append(self.parse_and())
            return args[0] if len(args) == 1 else Or(tuple(args))
        finally:
            self._depth -= 1

    def parse_and(self) -> Prop:
        args = [self.parse_not()]
        while self.try_eat("and"):
            args.append(self.parse_not())
        return args[0] if len(args) == 1 else And(tuple(args))

    def parse_not(self) -> Prop:
        if self.try_eat("not"):
            # A chain of `not not not ...` recurses here without passing through
            # parse_or, so it needs its own bound or it re-opens the same DoS.
            self._depth += 1
            if self._depth > self.MAX_DEPTH:
                raise DepthLimitError(
                    f"expression nesting exceeds the maximum depth of "
                    f"{self.MAX_DEPTH}; this is refused to prevent stack exhaustion"
                )
            try:
                return Not(self.parse_not())
            finally:
                self._depth -= 1
        return self.parse_atom_prop()

    def parse_atom_prop(self) -> Prop:
        t = self.peek()
        if t is None:
            raise ParseError("unexpected end of input in proposition")
        if t.text == "true":
            self.i += 1
            return BoolLit(True)
        if t.text == "false":
            self.i += 1
            return BoolLit(False)
        if t.text == "P" and self.peek(1) is not None and self.peek(1).text == "[":  # type: ignore[union-attr]
            return self.parse_prob()
        if t.text == "sum":
            return self.parse_rollup()
        if t.text == "monotone":
            return self.parse_monotone()
        if t.text == "(":
            # Could be a parenthesised prop or a parenthesised term comparison.
            save = self.i
            self.i += 1
            try:
                p = self.parse_or()
                self.eat(")")
                if self.peek() is None or self.peek().text in (")", "and", "or"):  # type: ignore[union-attr]
                    return p
            except DepthLimitError:
                # Terminal: the alternative term parse is not shallower, so
                # backtracking would only recurse into the same stack overflow.
                raise
            except ParseError:
                pass
            self.i = save
        return self.parse_cmp()

    def parse_cmp(self) -> Prop:
        lhs = self.parse_term()
        t = self.peek()
        if t is None or t.text not in ("=", "==", "<=", "<", ">=", ">"):
            pos = len(self.src) if t is None else t.pos
            raise ParseError(f"expected a comparison operator at offset {pos}")
        self.i += 1
        op = "=" if t.text == "==" else t.text
        rhs = self.parse_term()
        return Cmp(op, lhs, rhs)

    def parse_prob(self) -> Prop:
        self.eat("P")
        self.eat("[")
        inner = self.parse_or()
        self.eat("]")
        t = self.peek()
        if t is None or t.text not in ("=", "<=", "<", ">=", ">"):
            raise ParseError("probabilistic bound requires a comparison and a rational")
        self.i += 1
        op = t.text
        n = self.peek()
        if n is None or n.kind != "num":
            raise ParseError("probabilistic bound requires a rational literal")
        self.i += 1
        return ProbBound(inner, op, _rational(n.text))

    def parse_rollup(self) -> Prop:
        self.eat("sum")
        self.eat("(")
        terms = [self.parse_term()]
        while self.try_eat(","):
            terms.append(self.parse_term())
        self.eat(")")
        # completeness must be declared explicitly (§4.1)
        self.eat("[")
        c = self.peek()
        if c is None or c.text not in ("complete", "partial"):
            raise ParseError(
                "rollup requires a declared index-family completeness: [complete] or [partial]"
            )
        self.i += 1
        family = "unnamed"
        if self.try_eat(","):
            f = self.peek()
            if f is None or f.kind != "id":
                raise ParseError("rollup family name must be an identifier")
            family = f.text
            self.i += 1
        self.eat("]")
        t = self.peek()
        if t is None or t.text not in ("=", "<=", "<", ">=", ">"):
            raise ParseError("rollup requires a comparison")
        self.i += 1
        rhs = self.parse_term()
        return Rollup(tuple(terms), t.text, rhs, c.text == "complete", family)

    def parse_monotone(self) -> Prop:
        self.eat("monotone")
        self.eat("(")
        s = self.peek()
        if s is None or s.kind != "id":
            raise ParseError("monotone() requires a symbol")
        self.i += 1
        self.eat(",")
        expr = self.parse_term()
        self.eat(",")
        d = self.peek()
        if d is None or d.text not in ("increasing", "decreasing"):
            raise ParseError("monotone() direction must be increasing|decreasing")
        self.i += 1
        lo = hi = None
        if self.try_eat(","):
            lo = self.parse_term()
            self.eat(",")
            hi = self.parse_term()
        self.eat(")")
        return Monotone(s.text, expr, d.text, lo, hi)

    # -- terms -----------------------------------------------------------

    def parse_term(self) -> Term:
        return self.parse_addsub()

    def parse_addsub(self) -> Term:
        args: List[Term] = [self.parse_muldiv()]
        while True:
            if self.try_eat("+"):
                args.append(self.parse_muldiv())
            elif self.try_eat("-"):
                args.append(Neg(self.parse_muldiv()))
            else:
                break
        return args[0] if len(args) == 1 else Add(tuple(args))

    def parse_muldiv(self) -> Term:
        args: List[Term] = [self.parse_unary()]
        while True:
            if self.try_eat("*"):
                args.append(self.parse_unary())
            elif self.try_eat("/"):
                args.append(Pow(self.parse_unary(), Fraction(-1)))
            else:
                break
        return args[0] if len(args) == 1 else Mul(tuple(args))

    def parse_unary(self) -> Term:
        # A chain of unary operators (`- - - ... 1`) recurses here without
        # passing any other guarded node, and grew one Python frame per operator
        # -- `x <= ` + `-` * 5000 + `1[kg]`, a few KB, exhausted the C stack
        # (RecursionError -> uncaught 500). Guarded by the shared depth counter.
        #
        # NB: deliberately NOT rewritten to iterate-and-collapse. The recursive
        # form yields the nested AST `Neg(Neg(...))`, and `_encode_term_structural`
        # in canonical.py encodes Neg structurally, so collapsing `--1` to `1`
        # would change the canonical judgment id of any statement containing a
        # double sign. Preserving the exact tree keeps ids stable; the bound
        # alone removes the DoS.
        if self.at("-") or self.at("+"):
            self._depth += 1
            if self._depth > self.MAX_DEPTH:
                raise DepthLimitError(
                    f"expression nesting exceeds the maximum depth of "
                    f"{self.MAX_DEPTH}; this is refused to prevent stack exhaustion"
                )
            try:
                if self.try_eat("-"):
                    return Neg(self.parse_unary())
                self.try_eat("+")
                return self.parse_unary()
            finally:
                self._depth -= 1
        return self.parse_power()

    def parse_power(self) -> Term:
        base = self.parse_primary()
        if self.try_eat("^"):
            neg = self.try_eat("-")
            e = self.peek()
            if e is None or e.kind != "num":
                raise ParseError("exponent must be a rational literal")
            self.i += 1
            exp = _rational(e.text)
            if self.try_eat("/"):
                d = self.peek()
                if d is None or d.kind != "num":
                    raise ParseError("exponent denominator must be a rational literal")
                self.i += 1
                exp = exp / _rational(d.text)
            return Pow(base, -exp if neg else exp)
        return base

    def parse_primary(self) -> Term:
        t = self.peek()
        if t is None:
            raise ParseError("unexpected end of input in term")
        if t.text == "(":
            self.i += 1
            # Term-level parens recurse through a different chain than parse_or,
            # but share the depth counter, so the same bound applies. Without
            # this, `((((...1...))))` inside a comparison re-opens the DoS that
            # the prop-level guard closes.
            self._depth += 1
            if self._depth > self.MAX_DEPTH:
                raise DepthLimitError(
                    f"expression nesting exceeds the maximum depth of "
                    f"{self.MAX_DEPTH}; this is refused to prevent stack exhaustion"
                )
            try:
                inner = self.parse_addsub()
            finally:
                self._depth -= 1
            self.eat(")")
            return inner
        if t.kind == "num":
            self.i += 1
            value = _rational(t.text)
            if self.try_eat("["):
                u = self.peek()
                if u is None or (u.kind not in ("id", "num") and u.text != "%"):
                    raise ParseError("unit literal expected")
                assert u is not None
                self.i += 1
                self.eat("]")
                try:
                    unit = lookup_unit(u.text)
                except DimensionError as e:
                    raise ParseError(str(e)) from None
                return Const(unit.to_si(value), unit.dimension, u.text)
            # A bare number is dimensionless by construction.
            from .dimensions import DIMENSIONLESS

            return Const(value, DIMENSIONLESS, "1")
        if t.kind == "id":
            if t.text in FUNCTION_ENVELOPES and self.peek(1) is not None and self.peek(1).text == "(":  # type: ignore[union-attr]
                name = t.text
                self.i += 2
                args = [self.parse_addsub()]
                while self.try_eat(","):
                    args.append(self.parse_addsub())
                self.eat(")")
                return Fn(name, tuple(args))
            if t.text in KEYWORDS:
                raise ParseError(f"keyword {t.text!r} cannot be used as a symbol at {t.pos}")
            self.i += 1
            return Sym(t.text)
        raise ParseError(f"unexpected token {t.text!r} at offset {t.pos}")


def parse_prop(src: str) -> Prop:
    p = Parser(src).parse_prop()
    try:
        check_affine_wellformed(p)
    except AffineError as e:
        raise ParseError(str(e)) from None
    return p


def parse_term(src: str) -> Term:
    p = Parser(src)
    t = p.parse_term()
    if p.peek() is not None:
        raise ParseError("trailing input in term")
    return t
