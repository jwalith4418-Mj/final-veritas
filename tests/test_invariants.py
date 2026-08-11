"""
The invariant tests.

These are the tests that must never be deleted. Every one of them asserts a
property the architecture claims *structurally*, and each corresponds to a way
the system could become the thing it exists to prevent: a machine that emits
confident verdicts nobody checked.
"""

from fractions import Fraction

import pytest

from veritas.celv import parse_prop
from veritas.judgment.certificate import Certificate, ReplayBundle
from veritas.judgment.model import Binding, Judgment, Kind, Provenance
from veritas.lattice import (
    Assurance,
    ConservativityViolation,
    DerivationStep,
    Support,
    VerdictKind,
    check_conservativity,
    meet_assurance,
    meet_support,
    support_of_verdict,
)
from veritas.engine import HYPOTHETICAL_KINDS, Engine


# ---------------------------------------------------------------- the lattice


def test_assurance_is_totally_ordered_and_meet_is_the_minimum():
    order = [Assurance.A0, Assurance.A1, Assurance.A2, Assurance.A3, Assurance.UNTRUSTED]
    for i, a in enumerate(order):
        for j, b in enumerate(order):
            assert meet_assurance([a, b]) is order[max(i, j)]


def test_meet_of_empty_is_untrusted_not_a0():
    """The empty meet must be the *bottom* of trust, never the top. A system that
    answers "nothing was checked" with "A0 — proved" is worse than no system."""
    assert meet_assurance([]) is Assurance.UNTRUSTED


def test_meet_is_idempotent_commutative_associative():
    xs = list(Assurance)
    for a in xs:
        assert meet_assurance([a, a]) is a
        for b in xs:
            assert meet_assurance([a, b]) is meet_assurance([b, a])
            for c in xs:
                assert meet_assurance([meet_assurance([a, b]), c]) is meet_assurance(
                    [a, meet_assurance([b, c])]
                )


def test_conservativity_rejects_an_assurance_above_its_derivation():
    steps = [
        DerivationStep("checker", "L2 proof", Assurance.A0, "rule"),
        DerivationStep("binding", "handbook constant", Assurance.A3, "rule"),
    ]
    check_conservativity(Assurance.A3, steps)
    with pytest.raises(ConservativityViolation):
        check_conservativity(Assurance.A0, steps)


def test_conservativity_violation_raises_and_never_degrades():
    """A Conservativity violation is a bug in VERITAS, not a datum about the
    customer's artifact. It must halt, not emit a quieter verdict."""
    steps = [DerivationStep("binding", "doc", Assurance.A3, "rule")]
    with pytest.raises(ConservativityViolation):
        check_conservativity(Assurance.A1, steps)


# ------------------------------------------------------- the certificate gate


def _cert(assurance, steps):
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 3"))
    from veritas.judgment.model import Verdict

    return Certificate(
        judgment=j,
        verdict=Verdict(VerdictKind.PASS, assurance),
        assurance=assurance,
        conditions=(),
        derivation=tuple(steps),
        frontier=(),
        replay=ReplayBundle(
            judgment=j.normative,
            seed=0,
            checker_id="L0.units",
            checker_version="1.0.0",
            policy_table_hash="b3:0",
            library_snapshot="b3:0",
            runtime_digest="b3:0",
            timeout_steps=1,
        ),
    )


def test_certificate_construction_enforces_conservativity():
    """Not a lint pass that can be skipped: an over-claiming certificate must be
    unconstructable."""
    steps = [DerivationStep("binding", "doc", Assurance.A3, "rule")]
    with pytest.raises(ConservativityViolation):
        _cert(Assurance.A0, steps)
    _cert(Assurance.A3, steps)  # must not raise


# ----------------------------------------------------------- the trust boundary


def test_satisfaction_is_evidential_so_a_proof_cannot_launder_a_handbook_number():
    """The regression test for a real bug in this codebase.

    `Beam 42 meets a 1.5 factor of safety` was emitted as PASS at A0 — the badge
    meaning *proved* — on the strength of a handbook constant. The arithmetic was
    a theorem; the claim was not.
    """
    e = Engine()
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam.stress <= Beam.yield_strength / 1.5"),
        bindings=(
            Binding("Beam.stress", "MPa", value=Fraction(120),
                    provenance=Provenance.artifact("b3:" + "f" * 11)),
            Binding("Beam.yield_strength", "MPa", value=Fraction(250),
                    provenance=Provenance.library("astm-a36", "2019", "Table 3")),
        ),
    )
    c = e.certify(j)
    assert c.verdict.kind is VerdictKind.PASS
    assert c.assurance is Assurance.A3, "a proof over A3 evidence is an A3 judgment"


def test_only_consistency_is_hypothetical():
    """CONSISTENCY asks a question about the propositions. Everything else asks a
    question about the world, and questions about the world need evidence."""
    assert HYPOTHETICAL_KINDS == (Kind.CONSISTENCY,)


def test_consistency_unsat_is_a0_regardless_of_provenance():
    e = Engine()
    j = Judgment(
        kind=Kind.CONSISTENCY,
        proposition=parse_prop("Bus.mass <= 150[kg] and Bus.mass >= 180[kg]"),
        bindings=(),
    )
    c = e.certify(j)
    assert c.verdict.kind is VerdictKind.FAIL
    assert c.assurance is Assurance.A0


# ------------------------------------------------------------- the L0 gate


def test_l0_pass_is_not_a_verdict_about_the_judgment():
    """The single most dangerous possible bug: answering "the units check out"
    in the voice of "the requirement holds"."""
    e = Engine()
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam.yield_strength <= 250[MPa]"),
        bindings=(),  # nothing bound: nothing is known
    )
    c = e.certify(j)
    assert c.verdict.kind is VerdictKind.UNVERIFIABLE
    assert c.verdict.missing == ("Beam.yield_strength",)
    assert c.assurance is Assurance.UNTRUSTED


def test_l0_fail_is_decisive():
    e = Engine()
    j = Judgment(
        kind=Kind.CONSISTENCY,
        proposition=parse_prop("a == b"),
        bindings=(
            Binding("a", "kg", value=Fraction(1), provenance=Provenance.doc("d", "L1")),
            Binding("b", "m", value=Fraction(1), provenance=Provenance.doc("d", "L2")),
        ),
    )
    c = e.certify(j)
    assert c.verdict.kind is VerdictKind.FAIL


def test_unverifiable_is_not_fail():
    """Conflating "I don't know" with "it's wrong" destroys the product: engineers
    learn to ignore both.

    The §7.2 table reads from the perspective of a *dependent* judgment, which is
    why the names invert against intuition: a dead premise leaves a downstream
    claim UNSUPPORTED (locally valid, globally unusable — the PASS/UNSUPPORTED
    rendering), while an unknown premise merely UNDERMINES it.
    """
    assert VerdictKind.UNVERIFIABLE is not VerdictKind.FAIL
    assert support_of_verdict(VerdictKind.FAIL) is Support.UNSUPPORTED
    for k in (VerdictKind.INCONCLUSIVE, VerdictKind.UNVERIFIABLE, VerdictKind.AMBIGUOUS):
        assert support_of_verdict(k) is Support.UNDERMINED


# ------------------------------------------------------------------ support


def test_support_meet_and_verdict_mapping():
    assert support_of_verdict(VerdictKind.PASS) is Support.SUPPORTED
    assert meet_support([Support.SUPPORTED, Support.UNDERMINED]) is Support.UNDERMINED
    assert meet_support([Support.UNDERMINED, Support.UNSUPPORTED]) is Support.UNSUPPORTED


def test_the_two_empty_meets_differ_on_purpose():
    """A trap worth pinning down, because getting it "consistent" would be a bug.

    `meet_assurance` folds a judgment's own *derivation*: an empty derivation means
    nothing was checked, so it must yield the bottom, UNTRUSTED. `meet_support`
    folds a judgment's *dependencies*: no dependencies means no dead premises, so
    it must yield the top, SUPPORTED. Same word, opposite unit; making them agree
    would either declare unchecked things proved or declare every root claim
    unsupported.
    """
    assert meet_assurance([]) is Assurance.UNTRUSTED
    assert meet_support([]) is Support.SUPPORTED
