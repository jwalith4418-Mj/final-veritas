"""V4.2 §L5–L6: explainable confidence and the counterfactual engine."""

from __future__ import annotations

from fractions import Fraction

from veritas.judgment.certificate import Certificate, Condition, FrontierEntry, ReplayBundle
from veritas.judgment.model import Judgment, Kind, Verdict
from veritas.celv import parse_prop
from veritas.explain import explain, render_report
from veritas.graph.counterfactual import rank_by_blast, what_if
from veritas.graph.vkg import VKG
from veritas.lattice import Assurance, DerivationStep, VerdictKind
from veritas.resilience.state import OperationalState


def _cert() -> Certificate:
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 [m]"), label="e")
    v = Verdict(VerdictKind.PASS, Assurance.A2, checker="mc", checker_version="1")
    rb = ReplayBundle(
        judgment={}, seed=7, checker_id="mc", checker_version="1",
        policy_table_hash="p", library_snapshot="l", runtime_digest="r", timeout_steps=1,
    )
    deriv = (
        DerivationStep("compile", "parse+canonicalise", Assurance.A0, preservation="by-construction"),
        DerivationStep("check", "monte-carlo n=10^6", Assurance.A2),
    )
    conds = (
        Condition("faithfulness", "engineer attests formalisation", discharged_by="sig:alice"),
        Condition("distribution", "loads ~ declared triangular"),
    )
    frontier = (FrontierEntry("library", "steel-lib", "1.4"),)
    return Certificate(j, v, Assurance.A2, conds, deriv, rb, frontier)


def test_weakest_links_are_exactly_meet_determining_steps():
    r = explain(_cert())
    assert r.assurance is Assurance.A2
    assert r.weakest_links == (("check", "monte-carlo n=10^6"),)


def test_undischarged_perishables_first_and_superseded_flagged():
    r = explain(_cert(), superseded=frozenset({"steel-lib"}))
    assert r.undischarged[0][0] == "distribution"
    assert r.frontier == (("library", "steel-lib", "1.4", True),)
    assert "superseded dependency: steel-lib" in r.weakest_assumption
    text = render_report(r)
    assert "** SUPERSEDED **" in text and "Weakest assumption" in text


def _chain(n: int) -> VKG:
    """j0 <- j1 <- ... <- j_{n-1}: each depends on the previous."""
    g = VKG()
    prev = None
    ids = []
    for i in range(n):
        j = Judgment(
            kind=Kind.CONSISTENCY,
            proposition=parse_prop(f"x <= {i + 1} [m]"),
            assumptions=(prev,) if prev else (),
            label=f"j{i}",
        )
        prev = g.add(j)
        ids.append(prev)
    g._ids = ids  # test convenience
    return g


def test_what_if_blast_radius_and_topo_order():
    g = _chain(4)
    root = g._ids[0]
    rep = what_if(g, [root])
    assert rep.blast_radius == 3
    assert rep.blast_fraction == Fraction(3, 4)
    assert rep.interim_state is OperationalState.CONDITIONALLY_TRUSTED
    # upstream-first: revalidation order must respect the chain
    order = list(rep.revalidation_order)
    assert order == [i for i in g.topo_order() if i in set(g._ids[1:])]


def test_what_if_is_pure_and_unknown_ids_are_zero():
    g = _chain(3)
    before = dict(g.validity)
    rep = what_if(g, ["not-a-node"])
    assert rep.blast_radius == 0
    assert g.validity == before  # no mutation


def test_rank_by_blast_orders_roots_first():
    g = _chain(3)
    ranked = rank_by_blast(g)
    assert ranked[0] == (g._ids[0], 2)
    assert [r for _, r in ranked] == sorted([r for _, r in ranked], reverse=True)
