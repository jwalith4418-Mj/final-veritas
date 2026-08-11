"""Lifecycle plane (V4.2 §L1): decay is monotone weakening, never trust creation."""

from __future__ import annotations

import pytest

from veritas.judgment.certificate import Certificate, Condition, FrontierEntry, ReplayBundle
from veritas.judgment.model import Judgment, Kind, Verdict
from veritas.celv import parse_prop
from veritas.lattice import Assurance, DerivationStep, VerdictKind
from veritas.lifecycle import DEFAULT_DECAY_POLICY, effective_state, half_life_days
from veritas.resilience.state import OperationalState


def _cert(assurance: Assurance, *, conditions=(), frontier=()) -> Certificate:
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 [m]"), label="t")
    v = Verdict(VerdictKind.PASS, assurance, checker="c", checker_version="1")
    rb = ReplayBundle(
        judgment={}, seed=0, checker_id="c", checker_version="1",
        policy_table_hash="p", library_snapshot="l", runtime_digest="r", timeout_steps=1,
    )
    deriv = (DerivationStep("check", "test", assurance),)
    return Certificate(j, v, assurance, tuple(conditions), deriv, rb, tuple(frontier))


ALL = [Assurance.A0, Assurance.A1, Assurance.A2, Assurance.A3]


@pytest.mark.parametrize("a", ALL)
@pytest.mark.parametrize("age", [0, 30, 91, 180, 181, 211, 1000])
def test_decay_never_upgrades(a, age):
    st = effective_state(_cert(a), age_days=age)
    assert st.effective.rank >= st.declared.rank


def test_a0_a1_do_not_age_by_calendar():
    for a in (Assurance.A0, Assurance.A1):
        st = effective_state(_cert(a), age_days=10_000)
        assert st.state is OperationalState.CURRENT
        assert st.effective is a
        assert half_life_days(a) is None


def test_a2_stale_then_expired():
    c = _cert(Assurance.A2)
    shelf = DEFAULT_DECAY_POLICY.shelf_life_days[Assurance.A2]
    assert effective_state(c, age_days=shelf).state is OperationalState.CURRENT
    stale = effective_state(c, age_days=shelf + 1)
    assert stale.state is OperationalState.STALE
    assert stale.effective is Assurance.A2  # stale within grace keeps class
    expired = effective_state(c, age_days=shelf + DEFAULT_DECAY_POLICY.grace_days + 1)
    assert expired.state is OperationalState.EVIDENCE_EXPIRED
    assert expired.effective is Assurance.UNTRUSTED


def test_frontier_supersession_caps_at_a3():
    f = FrontierEntry("library", "steel-lib", "2.0")
    st = effective_state(_cert(Assurance.A0, frontier=[f]), age_days=1, superseded=frozenset({"steel-lib"}))
    assert st.effective is Assurance.A3
    assert st.state is OperationalState.CONDITIONALLY_TRUSTED
    assert st.superseded_refs == ("steel-lib",)


def test_undischarged_environment_condition_hardens_stale_to_expired():
    cond = Condition("environment", "assumes ISO lab conditions")
    shelf = DEFAULT_DECAY_POLICY.shelf_life_days[Assurance.A3]
    st = effective_state(_cert(Assurance.A3, conditions=[cond]), age_days=shelf + 1)
    assert st.state is OperationalState.EVIDENCE_EXPIRED
    assert st.effective is Assurance.UNTRUSTED


def test_negative_age_rejected():
    with pytest.raises(ValueError):
        effective_state(_cert(Assurance.A2), age_days=-1)


def test_reasons_are_machine_readable_and_ordered():
    f = FrontierEntry("standard", "std-1", "1.0")
    c = _cert(Assurance.A2, frontier=[f])
    st = effective_state(c, age_days=500, superseded=frozenset({"std-1"}))
    assert st.reasons[0].startswith("frontier-superseded:")
    assert any(r.startswith("expired:") for r in st.reasons)
    assert st.actionable
