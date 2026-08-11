"""
L1 — symbolic + interval arithmetic. Class **A1** (Bounded), or **A0** when
every binding is a point value and the arithmetic is exact rational
(ARCHITECTURE §6.3).

PASS means the enclosure satisfies φ; FAIL means it violates φ; overlap yields
INCONCLUSIVE, never a guess. Three-valued (Kleene) evaluation of the boolean
structure preserves that property compositionally.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Dict, Optional

from ..celv.ast import (
    Add,
    And,
    BoolLit,
    Cmp,
    Const,
    Fn,
    Mul,
    Neg,
    Not,
    Or,
    Pow,
    Prop,
    Rollup,
    Sym,
    Term,
)
from ..judgment.model import Binding, Judgment, Verdict
from ..lattice import Assurance, VerdictKind
from .base import CheckRequest, inconclusive, register, unverifiable
from .interval import (
    Interval,
    interval_abs,
    interval_exp,
    interval_ln,
    interval_max,
    interval_min,
    interval_sqrt,
)

TRUE, FALSE, UNKNOWN = True, False, None


class OutsideEnvelope(Exception):
    """The expression left the declared sound-evaluation envelope."""


def resolve_intervals(j: Judgment) -> Dict[str, Interval]:
    """SI-normalised enclosures for every bound symbol.

    A distribution binding contributes its *support* as an enclosure when the
    family has bounded support, and is otherwise excluded (an unbounded family
    cannot be soundly enclosed — that is what L3/A2 is for).
    """
    env: Dict[str, Interval] = {}
    for b in j.bindings:
        if b.is_missing:
            continue
        if b.value is not None:
            v = b.si_value
            assert v is not None
            env[b.symbol] = Interval.point(v)
        elif b.interval is not None:
            iv = b.si_interval
            assert iv is not None
            env[b.symbol] = Interval.of(iv[0], iv[1])
        elif b.distribution is not None:
            sup = _support(b)
            if sup is not None:
                env[b.symbol] = sup
    return env


def _support(b: Binding) -> Optional[Interval]:
    from ..celv.dimensions import lookup_unit

    d = b.distribution
    assert d is not None
    p = dict(d.params)
    u = lookup_unit(b.unit)
    if d.family == "uniform" and {"lo", "hi"} <= p.keys():
        return Interval.of(u.to_si(p["lo"]), u.to_si(p["hi"]))
    if d.family == "triangular" and {"lo", "hi"} <= p.keys():
        return Interval.of(u.to_si(p["lo"]), u.to_si(p["hi"]))
    return None  # normal / lognormal: unbounded support, no sound enclosure


def eval_term(t: Term, env: Dict[str, Interval]) -> Interval:
    if isinstance(t, Const):
        return Interval.point(t.value)
    if isinstance(t, Sym):
        if t.name not in env:
            raise OutsideEnvelope(f"unbound symbol {t.name}")
        return env[t.name]
    if isinstance(t, Neg):
        return -eval_term(t.arg, env)
    if isinstance(t, Add):
        acc = Interval.point(Fraction(0))
        for a in t.args:
            acc = acc + eval_term(a, env)
        return acc
    if isinstance(t, Mul):
        acc = Interval.point(Fraction(1))
        for a in t.args:
            acc = acc * eval_term(a, env)
        return acc
    if isinstance(t, Pow):
        base = eval_term(t.base, env)
        e = Fraction(t.exponent)
        if e.denominator == 1:
            return base.pow_int(int(e))
        if e == Fraction(1, 2):
            return interval_sqrt(base)
        raise OutsideEnvelope(f"rational power {e} outside the declared envelope")
    if isinstance(t, Fn):
        args = [eval_term(a, env) for a in t.args]
        if t.name == "abs":
            return interval_abs(args[0])
        if t.name == "sqrt":
            return interval_sqrt(args[0])
        if t.name == "exp":
            return interval_exp(args[0])
        if t.name == "ln":
            return interval_ln(args[0])
        if t.name == "min":
            return interval_min(args[0], args[1])
        if t.name == "max":
            return interval_max(args[0], args[1])
    raise OutsideEnvelope(f"term {type(t).__name__} outside the declared envelope")


def eval_prop(p: Prop, env: Dict[str, Interval]) -> Optional[bool]:
    """Kleene three-valued evaluation. `None` == cannot separate (INCONCLUSIVE)."""
    if isinstance(p, BoolLit):
        return p.value
    if isinstance(p, Cmp):
        return _eval_cmp(p, env)[0]
    if isinstance(p, Rollup):
        from ..celv.encode import OutOfFragment, rollup_to_cmp

        try:
            return eval_prop(rollup_to_cmp(p), env)
        except OutOfFragment:
            return None
    if isinstance(p, And):
        vals = [eval_prop(a, env) for a in p.args]
        if any(v is FALSE for v in vals):
            return FALSE
        return TRUE if all(v is TRUE for v in vals) else UNKNOWN
    if isinstance(p, Or):
        vals = [eval_prop(a, env) for a in p.args]
        if any(v is TRUE for v in vals):
            return TRUE
        return FALSE if all(v is FALSE for v in vals) else UNKNOWN
    if isinstance(p, Not):
        v = eval_prop(p.arg, env)
        return UNKNOWN if v is UNKNOWN else (not v)
    raise OutsideEnvelope(f"prop {type(p).__name__} outside the L1 envelope")


def _eval_cmp(p: Cmp, env: Dict[str, Interval]) -> tuple:
    diff = eval_term(p.lhs, env) - eval_term(p.rhs, env)
    op = p.op
    if op == "<=":
        if diff.nonpositive:
            return TRUE, None if diff.hi is None else -diff.hi
        if diff.positive:
            return FALSE, None if diff.lo is None else -diff.lo
        return UNKNOWN, None
    if op == "<":
        if diff.negative:
            return TRUE, None if diff.hi is None else -diff.hi
        if diff.nonnegative:
            return FALSE, None if diff.lo is None else -diff.lo
        return UNKNOWN, None
    if op == ">=":
        r, m = _eval_cmp(Cmp("<=", p.rhs, p.lhs), env)
        return r, m
    if op == ">":
        r, m = _eval_cmp(Cmp("<", p.rhs, p.lhs), env)
        return r, m
    if op == "=":
        if diff.is_point:
            return (diff.lo == 0), Fraction(0)
        if not diff.contains_zero:
            return FALSE, None
        return UNKNOWN, None
    raise OutsideEnvelope(f"operator {op}")


class L1IntervalChecker:
    id = "L1.interval"
    version = "1.0.0"
    level = "L1"
    gate_only = False
    assurance = Assurance.A1

    def admits(self, j: Judgment) -> bool:
        return j.fragment in ("QF_LRA", "QF_NRA")

    def check(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        if j.missing:
            return unverifiable(j, "MISSING_BINDINGS", self)
        env = resolve_intervals(j)
        try:
            result = eval_prop(j.proposition, env)
        except OutsideEnvelope as e:
            return unverifiable(j, f"OUTSIDE_ENVELOPE:{e}", self)
        except ValueError as e:  # domain error, e.g. sqrt of possibly-negative
            return unverifiable(j, f"DOMAIN_ERROR:{e}", self)

        # Exactness: if every binding is a point value, the enclosure is exact
        # and the verdict is a theorem of rational arithmetic -> A0.
        exact = all(i.is_point for i in env.values())
        cls = Assurance.A0 if exact else Assurance.A1

        if result is UNKNOWN:
            return inconclusive("ENCLOSURE_OVERLAP", self, cls)
        margin = None
        if isinstance(j.proposition, Cmp):
            _, margin = _eval_cmp(j.proposition, env)
        enclosures = {k: str(v) for k, v in sorted(env.items())}
        if result is TRUE:
            return Verdict(
                VerdictKind.PASS,
                cls,
                margin=margin,
                proof={"type": "interval_enclosure", "exact": exact, "enclosures": enclosures},
                checker=self.id,
                checker_version=self.version,
            )
        return Verdict(
            VerdictKind.FAIL,
            cls,
            margin=margin,
            witness={
                "type": "enclosure_violation",
                "enclosures": enclosures,
                "rendered": j.rendered(),
            },
            checker=self.id,
            checker_version=self.version,
        )


CHECKER = register(L1IntervalChecker())
