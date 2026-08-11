"""Resilience plane (V4.2 §L2–L4): degradation vocabulary, failure matrix, N-version."""

from __future__ import annotations

import pytest

from veritas.checkers import REGISTRY
from veritas.judgment.model import Judgment, Kind, Provenance, ProvenanceKind
from veritas.celv import parse_prop
from veritas.resilience import (
    FAILURE_MATRIX,
    OperationalState,
    STATE_MEANING,
    DifferentialIncident,
    differential_check,
    render_failure_matrix,
    weakest,
)


# -- states -------------------------------------------------------------------

def test_operational_order_is_total_and_meet_is_weakest():
    states = list(OperationalState)
    assert len({s.rank for s in states}) == len(states)
    assert weakest(OperationalState.CURRENT, OperationalState.STALE) is OperationalState.STALE
    assert weakest(OperationalState.REVOKED, OperationalState.CURRENT) is OperationalState.REVOKED
    for s in states:
        assert weakest(s, s) is s
        assert s in STATE_MEANING


# -- failure matrix -----------------------------------------------------------

def test_every_failure_mode_fully_specified():
    assert len(FAILURE_MATRIX) >= 10
    seen = set()
    for f in FAILURE_MATRIX:
        key = (f.subsystem, f.mode)
        assert key not in seen, f"duplicate row {key}"
        seen.add(key)
        assert f.detection and f.recovery and f.impact
        assert isinstance(f.degraded_state, OperationalState)


def test_declared_residuals_are_honest():
    """Undetectable failures must say so instead of inventing a detector."""
    residuals = [f for f in FAILURE_MATRIX if f.detection.startswith("NONE")]
    assert residuals, "threat model requires at least one declared residual"
    for f in residuals:
        assert "residual" in f.detection


def test_render_matches_row_count():
    md = render_failure_matrix()
    assert md.count("\n| ") == len(FAILURE_MATRIX) + 1  # +1 header row


# -- differential -------------------------------------------------------------

def _j(expr: str) -> Judgment:
    src = Provenance(ProvenanceKind.DOC, "doc#L1", "spec")
    return Judgment(
        kind=Kind.CONSISTENCY,
        proposition=parse_prop(expr),
        bindings=(),
        label="diff",
        statement=expr,
        statement_provenance=src,
    )


def _two_decisive_checkers():
    ids = [cid for cid, c in REGISTRY.items() if not getattr(c, "gate_only", False)]
    assert len(ids) >= 2, "differential checking requires >=2 non-gate checkers"
    return ids


def test_agreement_produces_quorum_and_never_incident():
    j = _j("x <= 5 [m] and x >= 6 [m]")  # unsatisfiable: decisive FAIL territory
    rep = differential_check(j, _two_decisive_checkers())
    # No incident raised; decisive outcomes (if >=2) agree.
    kinds = {k for _, k in rep.outcomes if k in ("PASS", "FAIL")}
    assert len(kinds) <= 1
    if rep.corroborated:
        assert len(rep.quorum) >= 2


def test_disagreement_raises_incident():
    class Yes:
        id, version, level, gate_only = "diff-yes", "1", "L1", False
        from veritas.lattice import Assurance as _A
        assurance = _A.A1
        def admits(self, j): return True
        def check(self, req):
            from veritas.judgment.model import Verdict
            from veritas.lattice import Assurance, VerdictKind
            return Verdict(VerdictKind.PASS, Assurance.A1, checker=self.id, checker_version="1")

    class No(Yes):
        id = "diff-no"
        def check(self, req):
            from veritas.judgment.model import Verdict
            from veritas.lattice import Assurance, VerdictKind
            return Verdict(VerdictKind.FAIL, Assurance.A1, checker=self.id, checker_version="1")

    REGISTRY["diff-yes"], REGISTRY["diff-no"] = Yes(), No()
    try:
        with pytest.raises(DifferentialIncident) as ei:
            differential_check(_j("x <= 5 [m]"), ["diff-yes", "diff-no"])
        assert "diff-yes=PASS" in str(ei.value) and "diff-no=FAIL" in str(ei.value)
    finally:
        del REGISTRY["diff-yes"], REGISTRY["diff-no"]


def test_unknown_checker_id_is_an_error():
    with pytest.raises(KeyError):
        differential_check(_j("x <= 5 [m]"), ["no-such-checker"])
