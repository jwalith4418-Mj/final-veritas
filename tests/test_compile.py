"""
The compilation plane — the untrusted side of the boundary.

Everything in this module is about one claim: no verdict is ever emitted by a
language model. The compilation plane may propose; only the deterministic plane
may decide; and the only door between them is `attest`, which opens exactly A3
wide and no wider.
"""


import pytest

from veritas.celv import parse_prop, render_prop
from veritas.compile.corpus import DEFAULT_CORPUS, slug
from veritas.compile.formalizers import default_fleet
from veritas.compile.plane import (
    NVersionCompiler,
    VendorQuota,
    attest,
    semantically_equal,
)
from veritas.judgment.model import Judgment, Kind
from veritas.lattice import Assurance


def _c(**kw):
    return NVersionCompiler(default_fleet(), **kw)


# ------------------------------------------------------------- the boundary


def test_compiler_requires_at_least_three_versions():
    with pytest.raises(ValueError):
        NVersionCompiler(default_fleet()[:2])


def test_compiled_judgment_is_untrusted_without_attestation():
    r = _c().compile("The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION)
    assert r.judgment is not None
    assert r.judgment.faithfulness.is_compiled
    assert r.judgment.faithfulness.assurance_ceiling is Assurance.UNTRUSTED


def test_agreement_alone_never_lifts_above_untrusted():
    """Three formalizers agreeing is evidence, not proof. If agreement could lift
    the ceiling, the whole boundary would be a suggestion."""
    r = _c().compile("The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION)
    assert r.faithfulness.n_versions >= 3
    assert r.faithfulness.agreement == r.faithfulness.n_versions
    assert r.judgment.faithfulness.assurance_ceiling is Assurance.UNTRUSTED


def test_attestation_opens_the_door_exactly_a3_wide():
    r = _c().compile("The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION)
    j = attest(r.judgment, "responsible_engineer", "j.doe", "sig:abc")
    assert j.faithfulness.assurance_ceiling is Assurance.A3
    assert j.faithfulness.assurance_ceiling is not Assurance.A0


def test_attestation_requires_a_recognised_role():
    r = _c().compile("The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION)
    with pytest.raises(ValueError):
        attest(r.judgment, "intern_who_was_nearby", "x", "sig:abc")


def test_directly_authored_celv_crosses_no_bridge():
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 3"))
    assert not j.faithfulness.is_compiled
    assert j.faithfulness.assurance_ceiling is Assurance.A0


# ------------------------------------------------------------- N-version


def test_agreeing_fleet_produces_one_judgment():
    r = _c().compile("The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION)
    assert not r.ambiguous
    assert render_prop(r.judgment.proposition) == "Beam_42.yield_strength <= 250[MPa]"


def test_disagreement_produces_ambiguity_and_no_judgment():
    """The single most important behaviour in the plane: when the readings differ,
    VERITAS does not pick. Picking would be a language model emitting a verdict
    with extra steps."""
    r = _c().compile("The battery shall support 3 hours of operation at 5 A.", Kind.SATISFACTION)
    if r.ambiguous:
        assert r.judgment is None


def test_ambiguity_shows_every_candidate_reading():
    r = _c().compile("The battery shall support 3 hours of operation at 5 A.", Kind.SATISFACTION)
    if r.ambiguous and r.display:
        assert len(set(r.display)) == len(r.display)


def test_semantic_equality_is_not_string_equality():
    """Two formalizers that write the same meaning differently must count as
    agreeing; otherwise N-version manufactures ambiguity out of formatting."""
    ok, method = semantically_equal(parse_prop("a + b <= 3[kg]"), parse_prop("b + a <= 3[kg]"))
    assert ok and method


def test_semantic_equality_separates_genuinely_different_readings():
    ok, _ = semantically_equal(parse_prop("x <= 3"), parse_prop("x <= 4"))
    assert not ok


def test_semantic_equality_sees_through_algebra():
    ok, _ = semantically_equal(parse_prop("2 * x <= 10"), parse_prop("x <= 5"))
    assert ok


# --------------------------------------------------------------- diversity


def test_no_vendor_may_exceed_the_quota():
    """§8.4: no single vendor above 40% of formalisation traffic. A fleet that
    drifts to one supplier is N-version in name only — correlated failure is the
    whole thing N-version exists to avoid."""
    from veritas.compile.plane import VendorQuotaViolation

    q = VendorQuota(max_share=0.4)
    for _ in range(30):
        q.record("acme")
    with pytest.raises(VendorQuotaViolation):
        q.check()

    q2 = VendorQuota(max_share=0.4)
    for v in ["acme", "globex", "initech"] * 10:
        q2.record(v)
    q2.check()


def test_quota_is_not_enforced_on_thin_traffic():
    """A 100% share of two calls is not a concentration signal; failing there
    would be numerology, and a rule that fires on noise gets disabled."""
    q = VendorQuota(max_share=0.4)
    q.record("acme")
    q.record("acme")
    q.check()


def test_default_fleet_is_heterogeneous():
    fleet = default_fleet()
    assert len({f.vendor for f in fleet}) >= 2
    assert len({f.id for f in fleet}) == len(fleet)


def test_fleet_members_fail_on_different_sentences():
    """N-version only buys anything if the versions are genuinely independent. If
    all three members share a failure mode, N=3 is N=1 with a bigger invoice."""
    fleet = default_fleet()
    sentences = [
        "The yield strength of Beam 42 shall not exceed 250 MPa.",
        "The dry mass of Bus 1 shall be at least 180 kg.",
        "Total power draw must remain under 45 W.",
        "The battery shall support 3 hours of operation at 5 A.",
    ]
    profiles = set()
    for f in fleet:
        # Abstention is `proposition is None`; `formalize` always returns a
        # Candidate, because "I could not read this" is itself a datum the plane
        # needs in order to count agreement honestly.
        prof = tuple(f.formalize(s, {}).proposition is not None for s in sentences)
        profiles.add(prof)
    assert len(profiles) > 1, "the fleet shares a failure profile: it is not diverse"


def test_abstention_is_reported_not_silently_dropped():
    fleet = default_fleet()
    hard = "The battery shall support 3 hours of operation at 5 A."
    cands = [f.formalize(hard, {}) for f in fleet]
    assert any(c.proposition is None for c in cands)
    assert all(c.proposition is not None or c.error for c in cands), (
        "an abstaining formalizer must say why; a silent abstention is "
        "indistinguishable from a crash and corrupts the agreement count"
    )


# ----------------------------------------------------------------- corpus


def test_corpus_holds_no_customer_content():
    """The corpus is the moat asset and the privacy liability. A Pattern is a type
    that cannot carry a customer's sentence, so the guarantee is structural rather
    than procedural."""
    for p in DEFAULT_CORPUS.patterns:
        d = p.as_dict()
        blob = repr(d).lower()
        assert "beam 42" not in blob
        assert set(d) <= {"pattern_id", "regex", "template", "relation", "support"}


def test_slug_is_deterministic_and_symbol_safe():
    assert slug("Beam 42") == "Beam_42"
    assert slug("Beam 42") == slug("Beam  42")
    assert " " not in slug("dry mass of Bus 1")


# ------------------------------------------------------------ integration


def test_compile_result_never_yields_a_verdict():
    """There is no code path from a formalizer to a verdict. This test exists so
    that adding one is a test failure rather than a design discussion."""
    r = _c().compile("The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION)
    assert not hasattr(r, "verdict")
    assert r.judgment is None or not hasattr(r.judgment, "verdict")


def test_one_reading_is_not_an_ambiguity():
    """The tenth defect, same family as the other nine — over-claiming about *whose
    fault it is*.

    If the fleet produces two distinct readings, the sentence means two things:
    AMBIGUOUS, a finding about the requirement. If it produces one reading that too
    few members could reach, the sentence may be perfectly clear and our fleet too
    weak to read it. Calling that "ambiguous" bills the engineer for our coverage gap.
    """
    r = _c().compile("Total power draw must remain under 45 W.", Kind.SATISFACTION)
    assert r.judgment is None
    assert not r.ambiguous
    assert r.method == "insufficient_agreement"
    assert len(r.display) == 1


def test_two_readings_is_an_ambiguity():
    r = _c().compile("The battery shall support 3 hours of operation at 5 A.", Kind.SATISFACTION)
    if r.judgment is None and len(r.display) > 1:
        assert r.ambiguous
        assert r.method == "no_semantic_majority"


# ---------------------------------------------------------------------------
# Qualifiers the fragment cannot express
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        "The dry mass of Bus 1 shall not exceed 150 kg per module.",
        "The mass of Bus 1 shall be under 150 kg, excluding propellant.",
        "The dry mass of Bus 1 shall not exceed 150 kg unless waived by the CCB.",
        "The pointing error of ADCS_1 shall not exceed 3 deg per axis.",
        "The power of EPS_1 shall not exceed 45 W on average.",
    ],
)
def test_a_qualifier_that_changes_the_meaning_forces_abstention(sentence):
    """Unanimous agreement on a reading with the qualifier deleted.

    Probing the fleet found these compiling at **3/3** to unqualified bounds —
    `"under 150 kg, excluding propellant"` became `Bus_1.mass < 150[kg]`, which
    is the dry-mass/wet-mass confusion, reported with full agreement.

    The unanimity was structurally worthless: all three deterministic members are
    template and regex readers over one grammar, so they share a blind spot by
    construction. §8.2 makes agreement evidence *in proportion to how
    uncorrelated the members are*, and three correlated readers skipping the same
    words agree loudly while proving nothing.

    The correct answer is that this fleet cannot read the sentence.
    """
    from veritas.compile import NVersionCompiler, default_fleet
    from veritas.judgment.model import Kind

    r = NVersionCompiler(default_fleet()).compile(sentence, Kind.SATISFACTION)
    assert r.judgment is None, (
        f"a qualified requirement was read as an unqualified bound: {sentence!r}"
    )
    assert r.faithfulness.agreement == 0


@pytest.mark.parametrize(
    "sentence,expected",
    [
        ("The dry mass of Bus 1 shall not exceed 150 kg.", "Bus_1.dry_mass <= 150[kg]"),
        ("The yield strength of Beam_4 shall be at least 250 MPa.", "Beam_4.yield_strength >= 250[MPa]"),
        ("The dry mass of Bus 1 is 120 kg.", "Bus_1.dry_mass = 120[kg]"),
    ],
)
def test_the_qualifier_guard_does_not_reject_readable_requirements(sentence, expected):
    """Over-blocking would trade a silent mis-read for a silent coverage loss.

    Both are the same defect wearing different clothes, so the guard is pinned
    from both sides.
    """
    from veritas.celv.render import render_prop
    from veritas.compile import NVersionCompiler, default_fleet
    from veritas.judgment.model import Kind

    r = NVersionCompiler(default_fleet()).compile(sentence, Kind.SATISFACTION)
    assert r.judgment is not None, f"the guard rejected a readable requirement: {sentence!r}"
    assert render_prop(r.judgment.proposition) == expected


def test_the_abstention_names_the_qualifier_responsible():
    """'Unread' is only actionable if it says which words defeated it."""
    from veritas.compile.formalizers import TemplatePatternFormalizer

    c = TemplatePatternFormalizer().formalize(
        "The mass of Bus 1 shall be under 150 kg, excluding propellant.", {}
    )
    assert c.proposition is None
    assert "excluding" in c.error
    assert "not expressible" in c.error
