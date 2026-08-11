"""The checker fleet: L0-L5, and the rules that bind all of them."""

from fractions import Fraction


from veritas.celv import parse_prop
from veritas.checkers import REGISTRY
from veritas.checkers.base import CheckRequest
from veritas.checkers.interval import Interval, rational_sqrt
from veritas.checkers.l3_montecarlo import wilson_interval
from veritas.checkers.l4_library import DEFAULT_LIBRARY
from veritas.engine import Engine
from veritas.judgment.model import Binding, Distribution, Judgment, Kind, Provenance
from veritas.lattice import Assurance, VerdictKind


def _req(j, **kw):
    return CheckRequest(judgment=j, seed=0, timeout_steps=20000,
                        library_snapshot=DEFAULT_LIBRARY.snapshot, **kw)


# ------------------------------------------------------- fleet-wide contracts


def test_every_registered_checker_declares_its_class():
    assert REGISTRY, "the registry must not be empty"
    for cid, c in REGISTRY.items():
        assert c.id == cid
        assert c.version and c.level and isinstance(c.assurance, Assurance)
        assert isinstance(c.gate_only, bool)


def test_only_l0_is_gate_only():
    gates = {c.id for c in REGISTRY.values() if c.gate_only}
    assert gates == {"L0.units"}


def test_checkers_are_pure_functions_of_their_request():
    """Same request, same verdict — twice, in any order. A checker that consults
    the clock, the network or a mutable global cannot be replayed, and a verdict
    that cannot be replayed is an opinion."""
    j = Judgment(
        kind=Kind.CONSISTENCY,
        proposition=parse_prop("x <= 150 and x >= 100"),
    )
    for c in REGISTRY.values():
        if not c.admits(j):
            continue
        a = c.check(_req(j))
        b = c.check(_req(j))
        assert a.kind is b.kind and a.assurance is b.assurance


def test_no_checker_ever_exceeds_its_declared_assurance():
    """The class a checker declares is a ceiling it may not breach at runtime."""
    js = [
        Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 150 and x >= 180")),
        Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 150 and x >= 100")),
    ]
    for j in js:
        for c in REGISTRY.values():
            if not c.admits(j):
                continue
            v = c.check(_req(j))
            assert v.assurance.rank >= c.assurance.rank, f"{c.id} exceeded its class"


# -------------------------------------------------------------------- L0


def test_l0_detects_the_mars_climate_orbiter_defect():
    e = Engine()
    j = Judgment(
        kind=Kind.CONSISTENCY,
        proposition=parse_prop("supplied == expected"),
        bindings=(
            Binding("supplied", "lbf_s", value=Fraction(3200),
                    provenance=Provenance.doc("supplier", "L1")),
            Binding("expected", "N_s", value=Fraction(3200),
                    provenance=Provenance.doc("prime", "L1")),
        ),
    )
    c = e.certify(j)
    assert c.verdict.kind is VerdictKind.FAIL
    assert c.assurance is Assurance.A0


def test_l0_proof_object_is_independently_recheckable():
    from veritas.checkers.l0_units import recheck_proof

    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("m <= 3[kg]"),
        bindings=(
            Binding("m", "kg", value=Fraction(1), provenance=Provenance.doc("d", "L1")),
        ),
    )
    v = REGISTRY["L0.units"].check(_req(j))
    assert v.kind is VerdictKind.PASS
    assert recheck_proof(j, v.proof)


# -------------------------------------------------------------------- L1


def test_interval_arithmetic_encloses():
    a = Interval(Fraction(1), Fraction(2))
    b = Interval(Fraction(3), Fraction(4))
    assert (a + b).lo == 4 and (a + b).hi == 6
    m = a * b
    assert m.lo == 3 and m.hi == 8


def test_interval_multiplication_handles_sign_changes():
    a = Interval(Fraction(-2), Fraction(3))
    b = Interval(Fraction(-5), Fraction(1))
    m = a * b
    assert m.lo == -15 and m.hi == 10


def test_rational_sqrt_brackets_the_true_root_outward():
    """Rounded outward, using integer arithmetic only. An inward-rounded bound is
    an enclosure that does not enclose, which is a soundness bug wearing the
    costume of a rounding detail."""
    lo = rational_sqrt(Fraction(2), digits=30, up=False)
    hi = rational_sqrt(Fraction(2), digits=30, up=True)
    assert lo * lo <= 2 <= hi * hi
    assert lo <= hi
    for x in [Fraction(0), Fraction(1), Fraction(1, 4), Fraction(10**6), Fraction(1, 10**6)]:
        lo = rational_sqrt(x, digits=30, up=False)
        hi = rational_sqrt(x, digits=30, up=True)
        assert lo * lo <= x <= hi * hi, x


def test_l1_returns_inconclusive_not_a_guess_when_intervals_straddle():
    e = Engine()
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("x <= 10"),
        bindings=(
            Binding("x", "1", interval=(Fraction(5), Fraction(15)),
                    provenance=Provenance.doc("d", "L1")),
        ),
    )
    c = e.certify(j)
    assert c.verdict.kind in (VerdictKind.INCONCLUSIVE, VerdictKind.UNVERIFIABLE)
    assert c.verdict.kind is not VerdictKind.PASS


# -------------------------------------------------------------------- L2


def test_l2_pass_carries_a_model_and_fail_carries_a_core():
    e = Engine()
    sat = e.certify(Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1")))
    assert sat.verdict.kind is VerdictKind.PASS
    assert sat.verdict.proof["type"] == "sat_model"

    uns = e.certify(Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 1 and x >= 5")))
    assert uns.verdict.kind is VerdictKind.FAIL
    assert uns.verdict.proof["rechecked"] is True
    assert uns.verdict.witness["explanation"]


def test_l2_explanation_is_plain_english_naming_the_conflicting_statements():
    e = Engine()
    c = e.certify(
        Judgment(
            kind=Kind.CONSISTENCY,
            proposition=parse_prop("Bus.mass <= 150[kg] and Bus.mass >= 180[kg]"),
        )
    )
    exp = c.verdict.witness["explanation"]
    assert "Bus.mass" in exp and "150" in exp and "180" in exp


# -------------------------------------------------------------------- L3


def test_wilson_interval_contains_the_point_estimate_and_is_conservative():
    lo, hi = wilson_interval(50, 100, 0.95)
    assert lo < 0.5 < hi
    lo2, hi2 = wilson_interval(500, 1000, 0.95)
    assert (hi2 - lo2) < (hi - lo), "more samples must tighten the interval"


def test_wilson_interval_is_sane_at_the_boundaries():
    lo, hi = wilson_interval(0, 100, 0.95)
    assert lo == 0.0 and 0 < hi < 1
    lo, hi = wilson_interval(100, 100, 0.95)
    assert hi == 1.0 and 0 < lo < 1


def test_l3_is_seeded_and_replayable():
    """Two engines with the same seed must agree exactly. An unreproducible
    statistical verdict is not evidence, it is an anecdote."""
    j = Judgment(
        kind=Kind.PLAUSIBILITY,
        proposition=parse_prop("P[x <= 10] >= 0.9"),
        bindings=(
            Binding(
                "x", "1",
                distribution=Distribution.of("normal", mean="5", sd="2"),
                provenance=Provenance.doc("d", "L1"),
            ),
        ),
    )
    a = Engine(seed=42).certify(j)
    b = Engine(seed=42).certify(j)
    assert a.verdict.kind is b.verdict.kind
    assert a.verdict.interval == b.verdict.interval


def test_l3_never_claims_better_than_a2():
    assert REGISTRY["L3.mc"].assurance is Assurance.A2


# -------------------------------------------------------------------- L4


def test_library_entries_are_content_addressed_and_snapshotted():
    s1 = DEFAULT_LIBRARY.snapshot
    assert s1.startswith("b3:")
    assert DEFAULT_LIBRARY.snapshot == s1


def test_library_constants_are_a3_never_better():
    assert REGISTRY["L4.library"].assurance is Assurance.A3


def test_library_lookup_returns_the_citation():
    es = DEFAULT_LIBRARY.lookup("material.A36.yield_strength")
    assert es and all(e.citation for e in es)


def test_library_constants_are_intervals_not_points():
    """A handbook "yield strength of A36 = 250 MPa" is a floor from a spec, not a
    measurement of the steel in this beam. Storing it as a point would assert a
    precision no standard offers."""
    e = DEFAULT_LIBRARY.lookup("material.A36.yield_strength")[0]
    assert e.lo < e.hi


# ----------------------------------------- L2 satisfaction is three-valued


def _sat_judgment(prop, lo, hi):
    return Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop(prop),
        bindings=(
            Binding("x", "1", interval=(Fraction(lo), Fraction(hi)),
                    provenance=Provenance.doc("d", "L1")),
        ),
    )


def test_non_entailment_is_inconclusive_not_fail():
    """The flagship over-claim. x in [5,15] against x <= 10: a model of the
    negation exists (x=15), but the requirement may still hold. Reporting FAIL
    sends an engineer to redesign a part that may be fine, and the second false
    alarm is the one that gets the tool switched off."""
    c = Engine().certify(_sat_judgment("x <= 10", 5, 15))
    assert c.verdict.kind is VerdictKind.INCONCLUSIVE
    w = c.verdict.witness
    assert w["violating_model"] and w["satisfying_model"]


def test_genuine_refutation_is_still_fail():
    c = Engine().certify(_sat_judgment("x <= 10", 20, 30))
    assert c.verdict.kind is VerdictKind.FAIL
    assert c.verdict.witness["models"]


def test_genuine_entailment_is_still_pass():
    c = Engine().certify(_sat_judgment("x <= 10", 1, 5))
    assert c.verdict.kind is VerdictKind.PASS
    assert c.verdict.proof["type"] == "entailment_by_refutation"


def test_inconsistent_premises_do_not_blame_the_requirement():
    """Contradictory bindings entail everything. Reporting FAIL there would send
    the engineer to fix the requirement instead of the evidence."""
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("x <= 10"),
        bindings=(
            Binding("x", "1", value=Fraction(3), provenance=Provenance.doc("a", "L1")),
            Binding("y", "1", value=Fraction(1), provenance=Provenance.doc("b", "L1")),
        ),
        assumptions=("y >= 5",),
    )
    c = Engine().certify(j)
    assert c.verdict.kind in (VerdictKind.UNVERIFIABLE, VerdictKind.PASS)
    if c.verdict.kind is VerdictKind.UNVERIFIABLE:
        assert c.verdict.reason == "INCONSISTENT_PREMISES"


def test_l1_and_l2_do_not_disagree_on_a_straddling_interval():
    """A sound-checker disagreement is a bug by definition, never a datum to
    average. L1's Kleene UNKNOWN and L2's three-way INCONCLUSIVE must agree."""
    j = _sat_judgment("x <= 10", 5, 15)
    l1 = REGISTRY["L1.interval"].check(_req(j))
    l2 = REGISTRY["L2.lra"].check(_req(j))
    decisive = {VerdictKind.PASS, VerdictKind.FAIL}
    assert not (l1.kind in decisive and l2.kind in decisive and l1.kind is not l2.kind)
