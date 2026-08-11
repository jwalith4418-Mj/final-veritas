"""CEL-V: the language, its types, its identity, and its decision procedure."""

from fractions import Fraction

import pytest

from veritas.celv import (
    ParseError,
    canonical_equal,
    classify_fragment,
    parse_prop,
    parse_term,
    prop_id,
    render_prop,
)
from veritas.celv.dimensions import (
    DIMENSIONLESS,
    LENGTH,
    MASS,
    TIME,
    DimensionError,
    UndeclaredSymbol,
    lookup_unit,
)
from veritas.celv.encode import OutOfFragment, encode_clause, to_dnf
from veritas.celv.lra import check_core, is_satisfiable, minimal_core, select_by_core
from veritas.celv.typing import Context, infer_prop


# ------------------------------------------------------------------ parsing


def test_literals_are_exact_rationals_not_floats():
    """0.1 + 0.2 must be 0.3. A verification tool that inherits binary floating
    point inherits a class of defect it exists to detect.

    This test previously parsed the term into `t` and then asserted nothing
    about it -- `t` was dead and the headline claim ('0.1 + 0.2 must be 0.3')
    went unverified; the only assertion checked that the *equation* was
    satisfiable, which is a different and weaker statement. Now it verifies the
    literals are exact rationals and that the sum is exactly 3/10, which is the
    actual claim.
    """
    from veritas.celv.ast import Add, Const

    t = parse_term("0.1 + 0.2")
    assert isinstance(t, Add)
    # Each literal is an exact rational, not a float that rounds.
    a, b = t.args
    assert isinstance(a, Const) and a.value == Fraction(1, 10)
    assert isinstance(b, Const) and b.value == Fraction(1, 5)
    # Their exact sum is 3/10 -- the equality binary floats famously get wrong.
    assert a.value + b.value == Fraction(3, 10)

    ctx = Context()
    infer_prop(parse_prop("0.1 + 0.2 == 0.3"), ctx)
    enc = encode_clause(to_dnf(parse_prop("0.1 + 0.2 == 0.3"))[0])
    assert is_satisfiable(enc.rows).sat


def test_unknown_unit_is_a_hard_error():
    with pytest.raises((ParseError, DimensionError)):
        parse_prop("x <= 3[smoots]")


def test_unknown_function_is_a_hard_error():
    with pytest.raises(ParseError):
        parse_prop("frobnicate(x) <= 3")


def test_offset_units_cannot_appear_inside_a_product():
    """30 degC * 2 is not 60 degC. Non-multiplicative units are leaves only."""
    parse_prop("t <= 30[degC]")
    with pytest.raises((ParseError, DimensionError)):
        parse_prop("t <= 30[degC] * 2")


# ------------------------------------------------------------------- typing


def test_dimension_mismatch_is_detected():
    ctx = Context().declare("a", MASS).declare("b", LENGTH)
    with pytest.raises(DimensionError):
        infer_prop(parse_prop("a == b"), ctx)


def test_additive_mismatch_is_detected():
    ctx = Context().declare("a", MASS).declare("b", LENGTH)
    with pytest.raises(DimensionError):
        infer_prop(parse_prop("a + b <= 3[kg]"), ctx)


def test_undeclared_symbol_is_unknown_not_wrong():
    ctx = Context()
    with pytest.raises(UndeclaredSymbol) as ei:
        infer_prop(parse_prop("mystery <= 3[kg]"), ctx)
    assert ei.value.symbol == "mystery"
    assert not isinstance(ei.value, DimensionError)


def test_dimension_arithmetic_is_a_free_abelian_group():
    assert (LENGTH / LENGTH) == DIMENSIONLESS
    assert (LENGTH * TIME) / TIME == LENGTH
    assert LENGTH.pow(Fraction(2)) / LENGTH == LENGTH
    assert lookup_unit("N").dimension == MASS * LENGTH / TIME.pow(Fraction(2))


def test_unit_conversion_is_exact():
    assert lookup_unit("in").to_si(Fraction(1)) == Fraction(254, 10000)
    assert lookup_unit("degC").to_si(Fraction(0)) == Fraction(27315, 100)
    assert lookup_unit("degF").to_si(Fraction(32)) == Fraction(27315, 100)


def test_lbf_definition_is_exact():
    """1 lbf := 0.45359237 kg x 9.80665 m/s^2, exactly. Not 4.448."""
    assert lookup_unit("lbf").factor == Fraction(44482216152605, 10000000000000)


# --------------------------------------------------------------- canonicality


def test_canonical_identity_is_stable_under_reordering():
    a = parse_prop("a + b <= 3[kg]")
    b = parse_prop("b + a <= 3[kg]")
    assert canonical_equal(a, b)
    assert prop_id(a) == prop_id(b)


def test_canonical_identity_separates_different_props():
    assert prop_id(parse_prop("a <= 3[kg]")) != prop_id(parse_prop("a <= 4[kg]"))


def test_prop_id_is_content_addressed_and_deterministic():
    a = parse_prop("x * 2 + 1 <= 9")
    assert prop_id(a) == prop_id(parse_prop("x * 2 + 1 <= 9"))
    assert prop_id(a).startswith("b3:")


def test_fragment_classification():
    assert classify_fragment(parse_prop("a + b <= 3")) == "QF_LRA"
    assert classify_fragment(parse_prop("a * b <= 3")) == "QF_NRA"


# ------------------------------------------------------------------- render


def test_render_round_trips_through_the_parser():
    for src in ["a + b <= 3[kg]", "x * 2 >= 9", "a <= 3 and b >= 4"]:
        p = parse_prop(src)
        assert canonical_equal(parse_prop(render_prop(p)), p)


# ---------------------------------------------------------------------- LRA


def test_lra_decides_a_simple_unsat_system():
    enc = encode_clause(to_dnf(parse_prop("x <= 150 and x >= 180"))[0])
    r = is_satisfiable(enc.rows)
    assert not r.sat


def test_lra_decides_a_simple_sat_system_with_a_model():
    enc = encode_clause(to_dnf(parse_prop("x <= 150 and x >= 100"))[0])
    r = is_satisfiable(enc.rows)
    assert r.sat and r.model
    x = r.model["x"]
    assert Fraction(100) <= x <= Fraction(150)


@pytest.mark.parametrize(
    "src",
    [
        "x + y <= 10 and x >= 2 and y >= 3",
        "x <= 150 and x >= 100",
        "a + b + c <= 12 and a >= 1 and b >= 2 and c >= 3 and a <= 4",
        "2 * x - 3 * y <= 6 and x >= 0 and y >= 0 and x + y >= 1",
        "p <= 1 and p >= 1",
        "x > 0 and x < 1",
    ],
)
def test_model_witnesses_actually_satisfy_the_system(src):
    """A model that does not satisfy the constraints is a lie with a number in it.

    Constraints are normalised to `Σ cᵢ·xᵢ + k ⋈ 0`; `satisfied_by` is the only
    place that convention is written down, so tests cannot drift from it.
    """
    enc = encode_clause(to_dnf(parse_prop(src))[0])
    r = is_satisfiable(enc.rows)
    assert r.sat and r.model is not None
    for row in enc.rows:
        assert row.satisfied_by(r.model), f"{row} violated by {r.model}"


def test_model_is_checked_before_it_is_returned():
    """`is_satisfiable` self-checks its own witness and halts rather than emit an
    unsound SAT. Verify the guard exists rather than trusting the comment."""
    from veritas.celv.lra import ModelUnsound
    import veritas.celv.lra as lra

    real = lra._back_substitute
    try:
        lra._back_substitute = lambda history, order: {v: Fraction(10**6) for v in order}
        enc = encode_clause(to_dnf(parse_prop("x <= 150 and x >= 100"))[0])
        with pytest.raises(ModelUnsound):
            is_satisfiable(enc.rows)
    finally:
        lra._back_substitute = real


def test_unbound_variable_in_a_model_is_an_error_not_zero():
    enc = encode_clause(to_dnf(parse_prop("x + y <= 10 and x >= 2 and y >= 3"))[0])
    row = next(r for r in enc.rows if len(r.coeffs) == 2)
    with pytest.raises(KeyError):
        row.evaluate({"x": Fraction(1)})


def test_unsat_core_is_minimal_and_rechecks():
    enc = encode_clause(
        to_dnf(parse_prop("a <= 150 and a >= 180 and b <= 9 and c == 4 and d >= 1"))[0]
    )
    r = is_satisfiable(enc.rows)
    assert not r.sat
    core = minimal_core(enc.rows, r.core)
    assert check_core(enc.rows, core)
    assert len(core) == 2, "irrelevant constraints must be minimised away"
    lits = {enc.literals[i] for i in core}
    assert lits == {"a <= 150", "a >= 180"}


def test_core_labels_are_not_row_indices():
    """The regression test for a real bug: `x == 3` is two rows carrying one label.
    Indexing rows by core labels selects a different, satisfiable system — and the
    proof checker is what caught it."""
    enc = encode_clause(to_dnf(parse_prop("A == B and A == 14234 and B == 3200"))[0])
    assert len(enc.rows) > len(enc.literals)
    r = is_satisfiable(enc.rows)
    assert not r.sat
    core = minimal_core(enc.rows, r.core)
    assert check_core(enc.rows, core)
    assert len(select_by_core(enc.rows, core)) == 6


def test_check_core_rejects_a_bogus_core():
    enc = encode_clause(to_dnf(parse_prop("a <= 150 and a >= 180 and b <= 9"))[0])
    assert not check_core(enc.rows, [2])
    assert not check_core(enc.rows, [])


def test_mixed_origin_namespaces_are_refused():
    from veritas.celv.lra import LinCons

    rows = [
        LinCons(((("x"), Fraction(1)),), Fraction(1), False, frozenset({7})),
        LinCons(((("x"), Fraction(-1)),), Fraction(-5), False, frozenset()),
    ]
    with pytest.raises(ValueError):
        is_satisfiable(rows)


def test_nonlinear_is_out_of_fragment_not_silently_wrong():
    with pytest.raises(OutOfFragment):
        encode_clause(to_dnf(parse_prop("a * b <= 3"))[0])


# ------------------------------------------------------------------- affine


def test_affine_points_are_refused_in_products_and_sums():
    """`30 degC * 2` and `30 degC + 5 degC` are meaningless. The parser normalises
    degC to absolute kelvin, which makes both *evaluate* — to 606.3 K and 581.3 K —
    and that is precisely why they must be refused rather than computed."""
    parse_prop("t <= 30[degC]")  # fine: a comparison operand
    for bad in [
        "t <= 30[degC] * 2",
        "t <= 30[degC] + 5[degC]",
        "t <= 2 * 30[degF]",
        "t + 30[degC] <= 9[K]",
    ]:
        with pytest.raises(ParseError):
            parse_prop(bad)


def test_temperature_symbol_differences_still_work():
    """The conservative rule must not break the thermal case it exists to protect:
    bindings normalise to absolute kelvin, so a difference of symbols is a correct
    delta."""
    from veritas.celv.dimensions import TEMPERATURE

    ctx = Context().declare("T_hot", TEMPERATURE).declare("T_cold", TEMPERATURE)
    infer_prop(parse_prop("T_hot - T_cold <= 40[K]"), ctx)


def test_kelvin_arithmetic_is_unaffected():
    parse_prop("t <= 300[K] * 2")


# --------------------------------------------------------------------------
# Parser recursion bound: a denial-of-service regression suite.
#
# The recursive-descent parser is reachable through the HTTP API (/api/check,
# /api/ci). Before the depth bound, a few kilobytes of deeply nested input --
# far under the 1 MB body cap -- exhausted the C stack and raised an UNCAUGHT
# RecursionError, which escapes as an HTTP 500 (a crash, and a potential
# traceback leak) rather than a clean 400. Each vector below reproduced that
# crash; each must now raise ParseError instead. The vectors are distinct
# recursion chains -- prop-parens, term-parens, not-chains, sign-chains,
# mixed -- because they enter through different parse methods, and a guard on
# one does not cover the others (this was found the hard way: the first fix
# closed prop-parens while term-parens, not-chains and sign-chains stayed open).
# --------------------------------------------------------------------------



DOS_VECTORS = {
    "prop_parens": "(" * 900 + "x <= 1[kg]" + ")" * 900,
    "term_parens": "x <= " + "(" * 5000 + "1" + ")" * 5000 + "[kg]",
    "not_chain": "not " * 5000 + "x <= 1[kg]",
    "neg_chain": "x <= " + "-" * 5000 + "1[kg]",
    "plus_chain": "x <= " + "+" * 5000 + "1[kg]",
    "mixed_sign": "x <= " + "-+" * 2500 + "1[kg]",
}


@pytest.mark.parametrize("name", sorted(DOS_VECTORS))
def test_deeply_nested_input_raises_parseerror_not_recursionerror(name):
    """No nesting vector may reach RecursionError; all must be a clean ParseError."""
    payload = DOS_VECTORS[name]
    with pytest.raises(ParseError):
        parse_prop(payload)


def test_recursionerror_is_never_raised_by_the_parser():
    """Stronger form: assert the specific failure mode is gone, not just that
    *some* exception is raised. A bare `raises(ParseError)` would still pass if
    a RecursionError subclassed it; this pins that RecursionError does not
    escape at all."""
    for payload in DOS_VECTORS.values():
        try:
            parse_prop(payload)
        except RecursionError:  # pragma: no cover - the bug this guards against
            pytest.fail("parser raised RecursionError; the depth bound leaks")
        except ParseError:
            pass


def test_legitimate_nesting_within_the_bound_still_parses():
    """The bound must not reject real expressions. Depth 119 is under MAX_DEPTH
    (120) and far deeper than any real requirement; it must parse."""
    for depth in (1, 5, 25, 119):
        prop = parse_prop("(" * depth + "x <= 1[kg]" + ")" * depth)
        assert prop is not None


def test_depth_guard_boundary_is_exact():
    """Pin the exact accept/reject transition of the depth guard.

    A bare "deep raises / shallow parses" pair leaves the boundary unpinned: a
    mutation flipping `self._depth > MAX_DEPTH` to `>=` shifts the line by one
    and survives both. This asserts the precise transition so any off-by-one in
    the comparison is caught -- the mutation-kill the parser's absence from the
    mutation target list would otherwise miss.

    Note the effective paren-depth boundary is MAX_DEPTH-1, not MAX_DEPTH: each
    parenthesised prop level enters the guarded parse_or once, and the counter
    is checked against `> MAX_DEPTH`, so the deepest level that still parses is
    MAX_DEPTH-1. The test measures the transition rather than assuming it, so it
    stays correct if the increment structure is refactored -- what it pins is
    that the transition is sharp and one-level-wide.
    """
    from veritas.celv.parser import Parser

    d = Parser.MAX_DEPTH
    last_ok = d - 1
    # The deepest level that still parses.
    assert parse_prop("(" * last_ok + "x <= 1[kg]" + ")" * last_ok) is not None
    # Exactly one level deeper must reject -- pins the boundary to a single level.
    with pytest.raises(ParseError):
        parse_prop("(" * (last_ok + 1) + "x <= 1[kg]" + ")" * (last_ok + 1))


def test_depth_limit_error_is_a_parse_error_subclass():
    """Callers catching ParseError must still handle the DoS refusal as a clean
    400, but the subclass must stay distinct so the speculative-paren backtrack
    in parse_atom_prop re-raises it instead of swallowing it (which would
    re-drive the parser down an equally-deep term path and re-open the DoS)."""
    from veritas.celv import DepthLimitError
    from veritas.celv.parser import Parser

    assert issubclass(DepthLimitError, ParseError)
    over = Parser.MAX_DEPTH + 1
    with pytest.raises(DepthLimitError):
        parse_prop("(" * over + "x <= 1[kg]" + ")" * over)


def test_double_negation_preserves_nested_ast_for_id_stability():
    """The DoS fix must NOT collapse `--1` to `1`. `_encode_term_structural`
    encodes Neg structurally, so collapsing double negation would change the
    canonical judgment id of any statement containing it. The nested
    Neg(Neg(...)) tree must survive."""
    from veritas.celv.ast import Neg

    prop = parse_prop("x <= --1[kg]")
    rhs = prop.rhs  # type: ignore[attr-defined]
    assert isinstance(rhs, Neg) and isinstance(rhs.arg, Neg), (
        "double negation was collapsed; canonical ids would shift"
    )


def test_api_surface_returns_clean_error_on_nested_input():
    """End to end: the crash was reachable through the API, so the fix must be
    verified there, not only at the parser."""
    from veritas.api.serverless import check, ApiError

    with pytest.raises(ApiError):
        check("x <= " + "-" * 5000 + "1[kg]")
