"""
Human-auditable rendering of CEL-V (ARCHITECTURE §5: "human auditability" is a
design goal of Claim IR, not a nicety). Rendering is lossless for the AST but
carries no semantics: nothing in the verification plane consumes it.
"""

from __future__ import annotations

from fractions import Fraction

from .ast import (
    Add,
    And,
    BoolLit,
    Cmp,
    Const,
    Fn,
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
from .dimensions import lookup_unit


def render_number(f: Fraction) -> str:
    if f.denominator == 1:
        return str(f.numerator)
    d = f.denominator
    while d % 2 == 0:
        d //= 2
    while d % 5 == 0:
        d //= 5
    if d == 1:  # exactly representable as a terminating decimal
        s = f"{float(f):.10g}"
        return s
    return f"{f.numerator}/{f.denominator}"


def render_term(t: Term) -> str:
    if isinstance(t, Const):
        if t.source_unit == "1":
            return render_number(t.value)
        u = lookup_unit(t.source_unit)
        return f"{render_number(u.from_si(t.value))}[{t.source_unit}]"
    if isinstance(t, Sym):
        return t.name
    if isinstance(t, Neg):
        return f"-{render_term(t.arg)}"
    if isinstance(t, Add):
        parts = []
        for i, a in enumerate(t.args):
            s = render_term(a)
            if i and not s.startswith("-"):
                parts.append("+ " + s)
            elif i:
                parts.append("- " + s[1:])
            else:
                parts.append(s)
        return "(" + " ".join(parts) + ")"
    if isinstance(t, Mul):
        return "(" + " * ".join(render_term(a) for a in t.args) + ")"
    if isinstance(t, Pow):
        e = Fraction(t.exponent)
        if e == -1:
            return f"(1 / {render_term(t.base)})"
        return f"{render_term(t.base)}^{render_number(e)}"
    if isinstance(t, Fn):
        return f"{t.name}(" + ", ".join(render_term(a) for a in t.args) + ")"
    return f"<{type(t).__name__}>"


def render_prop(p: Prop) -> str:
    if isinstance(p, BoolLit):
        return "true" if p.value else "false"
    if isinstance(p, Cmp):
        return f"{render_term(p.lhs)} {p.op} {render_term(p.rhs)}"
    if isinstance(p, ProbBound):
        return f"P[{render_prop(p.inner)}] {p.op} {render_number(p.bound)}"
    if isinstance(p, Rollup):
        terms = ", ".join(render_term(t) for t in p.terms)
        flag = "complete" if p.complete else "partial"
        return f"sum({terms})[{flag}, {p.family}] {p.op} {render_term(p.rhs)}"
    if isinstance(p, Monotone):
        return f"monotone({p.symbol}, {render_term(p.expr)}, {p.direction})"
    if isinstance(p, And):
        return "(" + " and ".join(render_prop(a) for a in p.args) + ")"
    if isinstance(p, Or):
        return "(" + " or ".join(render_prop(a) for a in p.args) + ")"
    if isinstance(p, Not):
        return f"not {render_prop(p.arg)}"
    return f"<{type(p).__name__}>"
