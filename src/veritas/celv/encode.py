"""
Encoding CEL-V propositions into the QF_LRA constraint form (ARCHITECTURE §4.4).

The encoding carries a **semantic-preservation obligation**: every step here is
either a verified rewrite (NNF/DNF are classical equivalences) or is rejected.
There is no lossy step. Anything that cannot be encoded exactly is reported
`OUT_OF_FRAGMENT` and handed to a different checker class — never approximated.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, List, Sequence, Tuple

from .ast import And, BoolLit, Cmp, Monotone, Not, Or, ProbBound, Prop, Rollup, Term
from .canonical import canonical_cmp
from .lra import LinCons
from .polynomial import RatFn, poly_const_value


class OutOfFragment(Exception):
    """The proposition is not expressible in QF_LRA."""


# --------------------------------------------------------------------------
# NNF / DNF
# --------------------------------------------------------------------------


def to_nnf(p: Prop, negate: bool = False) -> Prop:
    if isinstance(p, BoolLit):
        return BoolLit(not p.value if negate else p.value)
    if isinstance(p, Not):
        return to_nnf(p.arg, not negate)
    if isinstance(p, And):
        sub = tuple(to_nnf(a, negate) for a in p.args)
        return Or(sub) if negate else And(sub)
    if isinstance(p, Or):
        sub = tuple(to_nnf(a, negate) for a in p.args)
        return And(sub) if negate else Or(sub)
    if isinstance(p, Cmp):
        return _negate_cmp(p) if negate else p
    if isinstance(p, Rollup):
        return to_nnf(rollup_to_cmp(p), negate)
    if isinstance(p, (ProbBound, Monotone)):
        return Not(p) if negate else p
    raise OutOfFragment(f"cannot NNF {type(p).__name__}")


_NEG_OP = {"<=": ">", "<": ">=", ">=": "<", ">": "<="}


def _negate_cmp(p: Cmp) -> Prop:
    if p.op == "=":
        return Or((Cmp("<", p.lhs, p.rhs), Cmp(">", p.lhs, p.rhs)))
    return Cmp(_NEG_OP[p.op], p.lhs, p.rhs)


def rollup_to_cmp(p: Rollup) -> Prop:
    """A rollup is a comparison against the sum of its declared family.

    When the family is **not** declared complete, the sum is only a lower bound
    on the true total, so ``Σ ≤ t`` is *not* entailed by the recorded terms. The
    encoding therefore refuses the incomplete case rather than assuming closure
    — this is exactly the "budget rollup with a missing contributor" defect the
    system exists to catch (§4.1).
    """
    from .ast import Add

    total: Term = p.terms[0] if len(p.terms) == 1 else Add(tuple(p.terms))
    if not p.complete and p.op in ("<=", "<", "="):
        raise OutOfFragment(
            f"rollup family {p.family!r} is declared partial; an upper-bound "
            f"comparison over a partial family is unsound and is refused"
        )
    return Cmp(p.op, total, p.rhs)


def to_dnf(p: Prop, max_clauses: int = 4096) -> List[List[Prop]]:
    """Return a disjunction (outer list) of conjunctions (inner lists) of literals."""
    p = to_nnf(p)
    return _dnf(p, max_clauses)


def _dnf(p: Prop, max_clauses: int) -> List[List[Prop]]:
    if isinstance(p, BoolLit):
        return [[]] if p.value else []
    if isinstance(p, Or):
        out: List[List[Prop]] = []
        for a in p.args:
            out.extend(_dnf(a, max_clauses))
            if len(out) > max_clauses:
                raise OutOfFragment(f"DNF exceeded {max_clauses} clauses")
        return out
    if isinstance(p, And):
        acc: List[List[Prop]] = [[]]
        for a in p.args:
            sub = _dnf(a, max_clauses)
            nxt: List[List[Prop]] = []
            for x in acc:
                for y in sub:
                    nxt.append(x + y)
                    if len(nxt) > max_clauses:
                        raise OutOfFragment(f"DNF exceeded {max_clauses} clauses")
            acc = nxt
        return acc
    return [[p]]


# --------------------------------------------------------------------------
# Linearisation
# --------------------------------------------------------------------------


@dataclass
class Encoding:
    """A conjunction of linear rows plus the source literal each row came from."""

    rows: List[LinCons]
    literals: List[str]  # human-readable rendering, index-aligned with `origin`


def linear_coeffs(r: RatFn) -> Tuple[Dict[str, Fraction], Fraction]:
    """Extract (coeffs, const) from a linear rational function."""
    dc = poly_const_value(r.den)
    if dc is None:
        raise OutOfFragment("non-constant denominator: sign is unknown, refusing to guess")
    coeffs: Dict[str, Fraction] = {}
    const = Fraction(0)
    for m, c in r.num.items():
        cc = c / dc
        if not m:
            const += cc
            continue
        if len(m) != 1 or m[0][1] != 1:
            raise OutOfFragment("non-linear monomial")
        coeffs[m[0][0]] = coeffs.get(m[0][0], Fraction(0)) + cc
    return coeffs, const


def encode_clause(literals: Sequence[Prop]) -> Encoding:
    """Encode a conjunction of literals into linear rows with origin tracking."""
    rows: List[LinCons] = []
    rendered: List[str] = []
    for lit in literals:
        if isinstance(lit, BoolLit):
            if not lit.value:
                rows.append(LinCons.make({}, Fraction(1), False, {len(rendered)}))
                rendered.append("false")
            continue
        if not isinstance(lit, Cmp):
            raise OutOfFragment(f"literal {type(lit).__name__} is outside QF_LRA")
        cc = canonical_cmp(lit)
        coeffs, const = linear_coeffs(cc.diff)
        oid = len(rendered)
        rendered.append(_render(lit))
        if cc.op == "=":
            rows.append(LinCons.make(coeffs, const, False, {oid}))
            rows.append(LinCons.make({k: -v for k, v in coeffs.items()}, -const, False, {oid}))
        else:
            rows.append(LinCons.make(coeffs, const, cc.op == "<", {oid}))
    return Encoding(rows, rendered)


def _render(p: Cmp) -> str:
    from .render import render_prop

    return render_prop(p)


def encode_prop(p: Prop) -> List[Encoding]:
    """Full pipeline: prop -> DNF -> per-clause linear encodings."""
    return [encode_clause(c) for c in to_dnf(p)]
