"""V5 primitives: signatures, genealogy, sentinel — and Theorem 8.

Theorem 8 (Judgment–Attention Separation): all learning accumulates in the
measurement/allocation planes; the judgment plane is frozen and replayable; no
import crosses the boundary. Checked statically over the AST, like the purity
suite — a law enforced by a test, not a convention held by a paragraph.
"""

from __future__ import annotations

import ast
import pathlib
from fractions import Fraction

import pytest

from veritas.economics.genealogy import (
    Channel,
    diversification_advice,
    genealogical_distance,
    pessimal_joint_fail,
    portfolio_fail_bound,
    structural_interval,
)
from veritas.judgment.model import Judgment, Kind
from veritas.judgment.sentinel import (
    EMPTY_SENSORS,
    SensorOntology,
    decompose,
    residue_retired_by,
)
from veritas.celv import parse_prop
from veritas.lattice import Assurance, DerivationStep
from veritas.signature import WeakestLinkSignature, compose, signature_of

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "veritas"


# ---------------------------------------------------------------- Theorem 8

#: the judgment plane — emits or defines verdicts; must stay learning-free
JUDGMENT_PLANE = ["lattice.py", "engine.py", "signature.py"]
JUDGMENT_PLANE += [f"judgment/{p.name}" for p in (SRC / "judgment").glob("*.py")]
JUDGMENT_PLANE += [f"checkers/{p.name}" for p in (SRC / "checkers").glob("*.py")]
JUDGMENT_PLANE += ["graph/vkg.py", "planner.py"]

#: the attention/measurement plane — learns, prices, allocates; never judges
ATTENTION_MODULES = {"learning", "scheduler", "trust_gain", "genealogy", "bench"}


@pytest.mark.parametrize("rel", sorted(set(JUDGMENT_PLANE)))
def test_theorem8_no_attention_imports_in_judgment_plane(rel):
    tree = ast.parse((SRC / rel).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        mods = []
        if isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods = [node.module]
        for m in mods:
            parts = set(m.split("."))
            assert not (parts & ATTENTION_MODULES), (
                f"Theorem 8 violated: judgment-plane module {rel} imports {m} — "
                "a gradient path from the attention plane into the verdict path"
            )


def test_theorem8_attention_plane_exists_and_is_nonempty():
    # the separation is only meaningful if both planes are real
    assert (SRC / "learning" / "distill.py").exists()
    assert (SRC / "scheduler.py").exists()
    assert (SRC / "economics" / "trust_gain.py").exists()


# ------------------------------------------------------------- signatures

def _steps(*classes):
    return [DerivationStep(f"s{i}", f"stage {i}", a) for i, a in enumerate(classes)]


def test_signature_projection_recovers_the_meet():
    sig = signature_of(_steps(Assurance.A0, Assurance.A2, Assurance.A0))
    assert sig.assurance is Assurance.A2
    assert sig.concentration == ("A2", 1)


def test_signature_distinguishes_what_the_scalar_cannot():
    thin = signature_of(_steps(Assurance.A0, *([Assurance.A0] * 9), Assurance.A3))
    thick = signature_of(_steps(*([Assurance.A3] * 10)))
    assert thin.assurance is thick.assurance is Assurance.A3  # same badge
    assert thin.concentration == ("A3", 1)
    assert thick.concentration == ("A3", 10)  # very different portfolio
    assert thin.id != thick.id


def test_composition_is_multiset_union_and_projection_commutes():
    a = signature_of(_steps(Assurance.A0, Assurance.A1))
    b = signature_of(_steps(Assurance.A2))
    ab, ba = compose(a, b), compose(b, a)
    assert ab == ba  # commutative
    assert compose(compose(a, b), a) == compose(a, compose(b, a))  # associative
    assert ab.assurance is a.assurance.meet(b.assurance)  # projection commutes
    assert dict(ab.counts) == {"A0": 1, "A1": 1, "A2": 1}


def test_composition_never_strengthens_the_projection():
    a = signature_of(_steps(Assurance.A1))
    b = signature_of(_steps(Assurance.A3))
    assert compose(a, b).assurance.rank >= a.assurance.rank


def test_composition_weakest_stages_are_only_those_at_the_composed_meet():
    """The composed weakest_stages must be exactly the stages of the components
    that sit AT the composed meet -- not every stage of every component.

    This pins a behaviour that had no test, which is how a dead, broken
    computation survived in `compose`: a first assignment filtered stages with
    `dict(s.counts).get(meet.value, 0) or True` -- always true, so it unioned
    every stage regardless of assurance -- and was silently overwritten by the
    correct version. With no test on the *content* of weakest_stages, either
    could have shipped. This asserts the correct one.

    Component `a` is entirely A3 (the weaker badge); component `b` is entirely
    A0 (stronger). The composed meet is A3, so ONLY a's stages are weakest. If
    the broken union-everything filter came back, b's stages would leak in and
    this fails.
    """
    a = WeakestLinkSignature(
        counts=(("A3", 2),), weakest_stages=("verify-a", "attest-a")
    )
    b = WeakestLinkSignature(
        counts=(("A0", 2),), weakest_stages=("verify-b", "attest-b")
    )
    composed = compose(a, b)
    assert composed.assurance is Assurance.A3, "meet of A3 and A0 is A3"
    assert set(composed.weakest_stages) == {"verify-a", "attest-a"}, (
        "only the component sitting at the composed meet contributes weakest "
        f"stages; got {composed.weakest_stages}"
    )
    assert "verify-b" not in composed.weakest_stages


def test_composition_weakest_stages_union_when_both_sit_at_meet():
    """When both components share the meet assurance, both contribute."""
    a = WeakestLinkSignature(counts=(("A2", 1),), weakest_stages=("stage-a",))
    b = WeakestLinkSignature(counts=(("A2", 1),), weakest_stages=("stage-b",))
    composed = compose(a, b)
    assert composed.assurance is Assurance.A2
    assert set(composed.weakest_stages) == {"stage-a", "stage-b"}


# ------------------------------------------------------------- genealogy

def _ch(cid, p, *ancestors):
    return Channel(cid, p, frozenset(ancestors), measured_by="bench:x")


def test_identical_genealogy_makes_second_attestation_worthless():
    a = _ch("alice", 0.1, "handbook-9e")
    b = _ch("bob", 0.1, "handbook-9e")
    assert genealogical_distance(a, b) == 0.0
    assert structural_interval(a, b).hi == 1.0
    # pessimal joint = comonotone = min(p) — redundancy bought nothing
    assert pessimal_joint_fail(a, b) == pytest.approx(0.1)


def test_disjoint_genealogy_permits_independence():
    a = _ch("alice", 0.1, "handbook-9e")
    b = _ch("nastran", 0.1, "fem-lineage")
    iv = structural_interval(a, b)
    assert iv.hi == 0.0  # fully foreign descent
    assert pessimal_joint_fail(a, b) == pytest.approx(0.01)  # true product


def test_partial_overlap_lands_between_the_anchors():
    a = _ch("alice", 0.2, "handbook-9e", "org-x")
    b = _ch("bob", 0.2, "handbook-9e", "org-y")
    p = pessimal_joint_fail(a, b)
    assert 0.2 * 0.2 < p < 0.2  # between independence and comonotone


def test_portfolio_bound_deterministic_and_never_below_true_product():
    chans = [
        _ch("a", 0.2, "src1"), _ch("b", 0.2, "src1"), _ch("c", 0.2, "src2"),
    ]
    p1 = portfolio_fail_bound(chans)
    p2 = portfolio_fail_bound(list(reversed(chans)))
    assert p1 == p2  # sorted fold ⇒ order-independent
    assert p1 >= 0.2 * 0.2 * 0.2  # never claims more than full independence


def test_diversification_advice_ranks_shared_descent_first():
    chans = [_ch("a", 0.1, "s1"), _ch("b", 0.1, "s1"), _ch("c", 0.1, "s9")]
    top = diversification_advice(chans)[0]
    assert top[:2] == ("a", "b") and top[2] == 0.0


def test_unmeasured_or_ancestorless_channels_rejected():
    with pytest.raises(ValueError):
        Channel("x", 0.1, frozenset({"s"}), measured_by="")
    with pytest.raises(ValueError):
        Channel("x", 0.1, frozenset(), measured_by="b")


# --------------------------------------------------------------- sentinel

def _j(expr):
    return Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop(expr), label="s")


def test_v42_certificate_is_the_degenerate_sentinel():
    d = decompose(_j("x <= 5 [m] and y >= 2 [s]"), EMPTY_SENSORS)
    assert d.watched == () and set(d.residue) == {"x", "y"}
    assert d.residue_fraction == Fraction(1)
    assert "unwatchable" in d.reading()


def test_residue_monotonicity_enlarging_sensors_only_shrinks_residue():
    j = _j("x <= 5 [m] and y >= 2 [s] and z <= 1 [kg]")
    s0 = EMPTY_SENSORS
    s1 = SensorOntology("1", (("x", "feed:telemetry-x"),))
    s2 = SensorOntology("2", (("x", "feed:telemetry-x"), ("y", "feed:clock-y")))
    f0, f1, f2 = (decompose(j, s).residue_fraction for s in (s0, s1, s2))
    assert f0 >= f1 >= f2
    assert (f0, f1, f2) == (Fraction(1), Fraction(2, 3), Fraction(1, 3))


def test_fully_watched_reading_and_sensor_pricing():
    j = _j("x <= 5 [m]")
    s = SensorOntology("1", (("x", "feed:x"),))
    d = decompose(j, s)
    assert d.fully_watched and "surveillance" in d.reading()
    # pricing: instrumenting y on a 2-symbol judgment retires exactly 1/2
    j2 = _j("x <= 5 [m] and y >= 2 [s]")
    gain = residue_retired_by(j2, s, "y", "feed:y")
    assert gain == Fraction(1, 2)
