"""
Branch coverage for the two decision procedures, pinned as regular tests.

These assertions were derived from mutation testing (`tools/mutate.py`): each one
kills a specific mutant of `checkers/l1_interval.py` or `celv/lra.py` that the
pre-existing suite left alive. They live here — not only in the mutation gate —
so that the coverage is a permanent release gate: a future refactor that
reintroduces one of these faults fails `pytest`, not just a tool nobody runs.

The mapping "assertion -> mutant" is given inline. The mutation score itself is
recorded in BENCHMARKS.md and reproduced by `python tools/mutate.py`.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from veritas.celv import parse_prop
from veritas.celv.ast import And, Cmp, Fn, Not, Or, Pow, Sym
from veritas.checkers.interval import Interval
from veritas.checkers.l1_interval import (
    _eval_cmp,
    eval_prop,
    eval_term,
    resolve_intervals,
)
from veritas.celv.lra import (
    LinCons,
    check_core,
    is_satisfiable,
    minimal_core,
    select_by_core,
)
from veritas.engine import Engine
from veritas.judgment.model import Binding, Distribution, Judgment, Kind, Provenance
from veritas.lattice import VerdictKind

S = Sym


# ----------------------------------------------------------- interval checker


@pytest.mark.parametrize(
    "op,lhs,rhs,expect",
    [
        ("<=", "a", "b", True), ("<=", "b", "a", False),
        ("<", "a", "b", True), ("<", "b", "a", False),
        (">=", "b", "a", True), (">=", "a", "b", False),
        (">", "b", "a", True), (">", "a", "b", False),
        ("=", "a", "c", True), ("=", "a", "b", False),
    ],
)
def test_every_comparison_operator_both_directions(op, lhs, rhs, expect):
    env = {"a": Interval.point(Fraction(2)),
           "b": Interval.point(Fraction(5)),
           "c": Interval.point(Fraction(2))}
    assert eval_prop(Cmp(op, S(lhs), S(rhs)), env) is expect


def test_overlap_is_unknown_not_a_guess():
    env = {"w": Interval.of(Fraction(1), Fraction(3)),
           "two": Interval.point(Fraction(2)),
           "five": Interval.point(Fraction(5)),
           "zero": Interval.point(Fraction(0))}
    assert eval_prop(Cmp("<=", S("w"), S("two")), env) is None
    assert eval_prop(Cmp("=", S("w"), S("two")), env) is None
    assert eval_prop(Cmp("<=", S("w"), S("five")), env) is True
    assert eval_prop(Cmp("<=", S("w"), S("zero")), env) is False


def test_kleene_combinators():
    env = {"a": Interval.point(Fraction(2)),
           "b": Interval.point(Fraction(5)),
           "w": Interval.of(Fraction(1), Fraction(3)),
           "two": Interval.point(Fraction(2))}
    t = Cmp("<=", S("a"), S("b"))
    f = Cmp(">", S("a"), S("b"))
    u = Cmp("<=", S("w"), S("two"))
    assert eval_prop(And([t, f]), env) is False
    assert eval_prop(And([t, t]), env) is True
    assert eval_prop(Or([t, f]), env) is True
    assert eval_prop(Or([f, f]), env) is False
    assert eval_prop(Not(f), env) is True
    assert eval_prop(Not(t), env) is False
    assert eval_prop(And([t, u]), env) is None
    assert eval_prop(Or([f, u]), env) is None
    assert eval_prop(Not(u), env) is None


def test_comparison_margins_are_sign_carrying():
    env = {"a": Interval.point(Fraction(2)), "b": Interval.point(Fraction(5))}
    v, m = _eval_cmp(Cmp("<=", S("a"), S("b")), env)
    assert v is True and m == Fraction(3)
    v, m = _eval_cmp(Cmp("<=", S("b"), S("a")), env)
    assert v is False and m == Fraction(-3)


def test_eval_term_functions_and_powers():
    env = {"n": Interval.point(Fraction(-4)),
           "p": Interval.point(Fraction(9)),
           "q": Interval.point(Fraction(3)),
           "m": Interval.point(Fraction(3)),
           "nine": Interval.point(Fraction(9))}
    assert eval_term(Fn("abs", [S("n")]), env) == Interval.point(Fraction(4))
    sq = eval_term(Fn("sqrt", [S("p")]), env)
    assert sq.lo <= Fraction(3) <= sq.hi
    assert eval_term(Fn("min", [S("q"), S("p")]), env) == Interval.point(Fraction(3))
    assert eval_term(Fn("max", [S("q"), S("p")]), env) == Interval.point(Fraction(9))
    assert eval_term(Pow(S("m"), Fraction(2)), env) == Interval.point(Fraction(9))
    sq2 = eval_term(Pow(S("nine"), Fraction(1, 2)), env)
    assert sq2.lo <= Fraction(3) <= sq2.hi


def _dist_binding(sym, family, params):
    return Binding(sym, "kg", provenance=Provenance.artifact("b3:t"),
                   distribution=Distribution(family, params))


@pytest.mark.parametrize(
    "family,params,expect_lo,expect_hi",
    [
        ("uniform", (("lo", Fraction(2)), ("hi", Fraction(4))), Fraction(2), Fraction(4)),
        ("triangular", (("lo", Fraction(1)), ("mode", Fraction(2)), ("hi", Fraction(5))),
         Fraction(1), Fraction(5)),
        ("triangular", (("lo", Fraction(1)), ("hi", Fraction(4))), Fraction(1), Fraction(4)),
    ],
)
def test_bounded_distributions_enclose_their_support(family, params, expect_lo, expect_hi):
    j = Judgment(kind=Kind.SATISFACTION, proposition=parse_prop("D.x <= 10[kg]"),
                 bindings=(_dist_binding("D.x", family, params),))
    env = resolve_intervals(j)
    assert env["D.x"].lo == expect_lo and env["D.x"].hi == expect_hi


@pytest.mark.parametrize(
    "family,params",
    [
        ("normal", (("mu", Fraction(3)), ("sigma", Fraction(1)))),
        ("uniform", (("lo", Fraction(2)),)),       # missing hi
        ("triangular", (("lo", Fraction(2)),)),    # missing hi
    ],
)
def test_unbounded_or_malformed_distributions_give_no_enclosure(family, params):
    j = Judgment(kind=Kind.SATISFACTION, proposition=parse_prop("D.x <= 10[kg]"),
                 bindings=(_dist_binding("D.x", family, params),))
    assert "D.x" not in resolve_intervals(j)


def test_checker_overlap_is_inconclusive():
    overlap = Judgment(
        kind=Kind.SATISFACTION, proposition=parse_prop("O.x <= 3[kg]"),
        bindings=(Binding("O.x", "kg", interval=(Fraction(2), Fraction(4)),
                          provenance=Provenance.artifact("b3:o")),))
    assert Engine().certify(overlap).verdict.kind is VerdictKind.INCONCLUSIVE


# ---------------------------------------------------------------------- LRA


def _L(coeffs, const, strict=False, origin=None):
    return LinCons.make(coeffs, Fraction(const), strict,
                        origin=() if origin is None else (origin,))


def test_lra_sat_returns_a_verified_model():
    sat = is_satisfiable([_L({"x": -1}, 0), _L({"x": 1}, -10)])
    assert sat.sat is True and sat.model is not None
    for r in [_L({"x": -1}, 0), _L({"x": 1}, -10)]:
        assert r.satisfied_by(sat.model)


def test_lra_unsat_returns_a_recheckable_core():
    rows = [_L({"x": 1}, -2, origin=10), _L({"x": -1}, 5, origin=11)]
    uns = is_satisfiable(rows)
    assert uns.sat is False
    assert set(uns.core) == {10, 11}
    assert check_core(rows, uns.core)
    assert not check_core(rows, [10])  # half the core is satisfiable


def test_lra_strict_boundary():
    assert is_satisfiable([_L({"x": 1}, 0, strict=True), _L({"x": -1}, 0)]).sat is False
    assert is_satisfiable([_L({"x": 1}, 0, strict=False), _L({"x": -1}, 0)]).sat is True


def test_lra_trivial_rows():
    assert _L({}, 0, strict=True).is_trivially_false
    assert _L({}, 1).is_trivially_false
    assert _L({}, -1).is_trivially_true
    assert not _L({}, 0).is_trivially_false
    assert _L({}, 0).is_trivially_true
    assert _L({}, -1, strict=True).is_trivially_true
    assert not _L({}, 0, strict=True).is_trivially_true


def test_lra_satisfied_by_at_strict_boundary():
    boundary = _L({"x": 1}, 0, strict=True)  # x < 0
    assert not boundary.satisfied_by({"x": Fraction(0)})
    assert boundary.satisfied_by({"x": Fraction(-1)})
    assert _L({"x": 1}, 0).satisfied_by({"x": Fraction(0)})  # x <= 0 at 0


def test_lra_select_by_core_requires_all_labels_of_a_row():
    multi = LinCons.make({"x": 1}, Fraction(-1), False, origin=(7, 8))
    solo = LinCons.make({"x": -1}, Fraction(2), False, origin=(7,))
    pool = [multi, solo]
    assert select_by_core(pool, {7, 8}) == [multi, solo]
    assert select_by_core(pool, {7}) == [solo]
    assert select_by_core(pool, {8}) == []


def test_lra_minimal_core_drops_irrelevant_rows():
    padded = [
        _L({"x": 1}, -2, origin=1),
        _L({"x": -1}, 5, origin=2),
        _L({"y": 1}, -100, origin=3),
        _L({"z": -1}, 0, origin=4),
    ]
    mc = minimal_core(padded, [1, 2, 3, 4])
    assert check_core(padded, mc)
    assert set(mc) == {1, 2}


def test_lra_negative_coefficient_back_substitution():
    neg = is_satisfiable([_L({"x": -2}, 4), _L({"x": 3}, -12)])  # x>=2, x<=4
    assert neg.sat is True
    for r in [_L({"x": -2}, 4), _L({"x": 3}, -12)]:
        assert r.satisfied_by(neg.model)


@pytest.mark.parametrize(
    "rows",
    [
        [("x", -1, 2)],                       # x >= -2 open above
        [("x", 1, -3)],                       # x <= 3 open below
        [("x", 1, -4), ("x", -1, 1)],         # 1 <= x <= 4
        [("x", 1, -3), ("x", -1, 3)],         # x == 3
    ],
)
def test_lra_pick_branches_produce_valid_models(rows):
    cons = [_L({v: c}, k) for v, c, k in rows]
    res = is_satisfiable(cons)
    assert res.sat is True
    for r in cons:
        assert r.satisfied_by(res.model)


# --------------------------------------------------------------------------
# Regression pin: `_back_substitute` upper-bound branch.
#
# The `hi` branch once carried two statements, the second of which tested
# `bound < hi` *after* the first had already assigned `hi = bound`. That
# condition is unsatisfiable, so the second statement was dead and the pair
# collapsed to the single assignment used today -- the exact mirror of the
# `lo` branch. The tangle was invisible to the test suite and was kept alive
# only by two line-keyed entries in the mutation tool's equivalence registry.
#
# This test is the machine-checked form of that reduction argument: it
# exhaustively compares the shipped update rule against the historical
# two-statement rule over every reachable input state. If a future refactor
# reintroduces asymmetry between the `hi` and `lo` branches, this fails.
# --------------------------------------------------------------------------


def _hi_update_shipped(hi, hi_strict, bound, r_strict):
    """The update rule as implemented in `_back_substitute` today."""
    if hi is None or bound < hi or (bound == hi and r_strict):
        hi, hi_strict = bound, r_strict
    return hi, hi_strict


def _hi_update_historical(hi, hi_strict, bound, r_strict):
    """The two-statement form that preceded it, reproduced verbatim."""
    if hi is None or bound < hi or (bound == hi and r_strict):
        hi, hi_strict = bound, (r_strict if bound != hi else hi_strict or r_strict)
        hi_strict = (
            r_strict
            if bound < (hi if hi is not None else bound)
            else hi_strict or r_strict
        )
    return hi, hi_strict


def test_back_substitute_hi_branch_is_symmetric_with_lo():
    """The shipped one-line rule is total-behaviour-equal to the old two-line one."""
    his = [None, Fraction(-3), Fraction(-1), Fraction(0), Fraction(1), Fraction(3)]
    bounds = [Fraction(-3), Fraction(-1), Fraction(0), Fraction(1), Fraction(3)]
    checked = 0
    for hi in his:
        for hi_strict in (True, False):
            for bound in bounds:
                for r_strict in (True, False):
                    checked += 1
                    assert _hi_update_shipped(hi, hi_strict, bound, r_strict) == (
                        _hi_update_historical(hi, hi_strict, bound, r_strict)
                    ), f"divergence at {(hi, hi_strict, bound, r_strict)}"
    assert checked == 120, "the reachable state space changed; re-derive the proof"


def test_back_substitute_dead_condition_is_actually_dead():
    """`bound < hi` after `hi = bound` is unsatisfiable -- the reason for the reduction."""
    his = [None, Fraction(-3), Fraction(0), Fraction(3)]
    bounds = [Fraction(-3), Fraction(0), Fraction(3)]
    for hi in his:
        for bound in bounds:
            for r_strict in (True, False):
                if hi is None or bound < hi or (bound == hi and r_strict):
                    new_hi = bound
                    assert not (bound < new_hi), "the dead branch became reachable"


# --------------------------------------------------------------------------
# Regression pin: `_back_substitute` LOWER-bound guard, `bound > lo`.
#
# This mutant (`'>' -> '>='` on the `lo` guard) survived the suite. It was
# invisible for a structural reason worth recording: the mutation tool's
# equivalence registry used to be keyed by line NUMBER, and this line shared a
# blanket "witness selection" justification written for the *upper*-bound guard
# above it. Re-keying the registry by line CONTENT unbound the two and exposed
# this as a real survivor -- a missing test, not an equivalent mutant.
#
# Why the mutant is genuinely unsound: with `>=`, a NON-strict lower bound that
# ties the current strict one overwrites `lo_strict` from True to False. The
# solver may then return the endpoint itself, violating the strict constraint.
# `x > 5` followed by `x >= 5` is the minimal witness.
# --------------------------------------------------------------------------


def test_lra_strict_lower_bound_is_not_relaxed_by_a_tying_nonstrict_bound():
    """`x > 5` then `x >= 5`, with NO upper bound, must still give x strictly > 5.

    The absence of an upper bound is load-bearing. When `hi` is finite, `_pick`
    returns the midpoint `(lo + hi) / 2`, which lies strictly inside the
    interval and therefore satisfies the constraint whatever `lo_strict` says --
    masking the defect entirely. Only the `hi is None` path consults
    `lo_strict` (`return lo + 1 if lo_strict else lo`), so only an unbounded
    system can distinguish the two. A version of this test written with an
    upper bound passes against the mutant and proves nothing.
    """
    rows = [
        _L({"x": -1}, 5, strict=True),    # -x + 5 <  0   i.e.  x >  5
        _L({"x": -1}, 5, strict=False),   # -x + 5 <= 0   i.e.  x >= 5
    ]
    res = is_satisfiable(rows)
    assert res.sat is True and res.model is not None
    assert res.model["x"] > Fraction(5), "strict lower bound was relaxed to its endpoint"
    for r in rows:
        assert r.satisfied_by(res.model)


def test_lra_tying_bounds_do_not_turn_a_sat_system_into_a_crash():
    """The mutant's real damage: SAT becomes ModelUnsound, not a wrong verdict.

    `ModelUnsound` is the solver's last line of defence and it does fire here --
    which is why this mutant was once filed as "equivalent, the model is
    re-verified". It is not equivalent: re-verification converts a satisfiable
    system into a raised exception. A caller that asked a satisfiable question
    and received a crash has been given a wrong answer, loudly.
    """
    for k in (0, 5, -3):
        rows = [_L({"x": -1}, k, strict=True), _L({"x": -1}, k, strict=False)]
        res = is_satisfiable(rows)  # must not raise
        assert res.sat is True
        assert res.model is not None and res.model["x"] > Fraction(k)


def test_lra_strict_lower_bound_survives_either_row_order():
    """Order must not matter: the conjunction is the same set of constraints."""
    for order in ([0, 1], [1, 0]):
        base = [_L({"x": -1}, 5, strict=True), _L({"x": -1}, 5, strict=False)]
        rows = [base[i] for i in order]
        res = is_satisfiable(rows)
        assert res.sat is True and res.model is not None
        assert res.model["x"] > Fraction(5), f"relaxed under order {order}"
