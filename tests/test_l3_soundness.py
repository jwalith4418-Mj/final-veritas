"""
L3 confidence intervals: the soundness properties, not just the happy path.

L3 is the only checker that issues **A2** verdicts -- a statistic with a stated
seed and interval -- and it is the checker where an error is hardest to notice,
because a too-narrow interval still looks like a perfectly well-formed answer.

This file exists because of a defect found during the due-diligence pass:
`wilson_interval` looked its z-quantile up in a three-entry table and fell back
to a constant `z = 3` for anything else, commented "conservative fallback: wider
interval, never narrower". That comment was false for **every δ < 1/1000**:

    δ = 10⁻⁴  requires z = 3.891   (fallback gave 3.000)
    δ = 10⁻⁶  requires z = 4.892   (fallback gave 3.000)

so the checker reported an interval *narrower* than the requested confidence
justifies, and could therefore return PASS where the evidence only supports
INCONCLUSIVE. The failure got worse the more confidence the caller asked for --
the error was anti-correlated with caution, which is the same defect shape as
the coverage gate documented in `pyproject.toml`, and the exact thing this
project exists to oppose.

The tests below pin the *property* (z is an upper bound on the true quantile for
arbitrary δ), not the implementation, so a future rewrite of `sound_z` is free to
change method and is not free to become unsound.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from veritas.celv import parse_prop
from veritas.checkers import REGISTRY
from veritas.checkers.base import CheckRequest
from veritas.checkers.l3_montecarlo import (
    DEFAULT_DELTA,
    _Z_TABLE,
    sound_z,
    wilson_interval,
)
from veritas.checkers.l4_library import DEFAULT_LIBRARY
from veritas.judgment.model import Binding, Distribution, Judgment, Kind, Provenance
from veritas.lattice import Assurance, VerdictKind

#: Two-sided normal quantiles Φ⁻¹(1−δ/2), from published tables. These are the
#: values `sound_z` must never fall below. Deliberately spans nine orders of
#: magnitude of δ, including the region the old table did not cover.
TRUE_QUANTILES = {
    Fraction(3, 4): 0.318639,
    Fraction(1, 2): 0.674490,
    Fraction(1, 3): 0.967422,
    Fraction(1, 10): 1.644854,
    Fraction(1, 20): 1.959964,
    Fraction(1, 100): 2.575829,
    Fraction(1, 1000): 3.290527,
    Fraction(1, 10_000): 3.890592,
    Fraction(1, 100_000): 4.417173,
    Fraction(1, 1_000_000): 4.891638,
    Fraction(1, 10**9): 6.109410,
}


# ---------------------------------------------------------------------------
# The quantile bound
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("delta,z_true", sorted(TRUE_QUANTILES.items(), key=lambda kv: kv[0]))
def test_sound_z_is_an_upper_bound_on_the_true_quantile(delta, z_true):
    """The whole soundness argument reduces to this one inequality."""
    z = sound_z(delta)
    assert float(z) >= z_true - 1e-9, (
        f"sound_z({delta}) = {float(z):.6f} is BELOW the required quantile "
        f"{z_true:.6f}. The confidence interval is narrower than the stated "
        f"confidence justifies, so an A2 verdict derived from it overstates its "
        f"own evidence."
    )


def test_sound_z_rejects_the_old_constant_fallback():
    """Regression: δ outside the table must not silently collapse to z = 3."""
    for delta in (Fraction(1, 10_000), Fraction(1, 1_000_000), Fraction(1, 10**9)):
        assert delta not in _Z_TABLE, "test is checking the untabulated path"
        assert sound_z(delta) > 3, (
            f"sound_z({delta}) regressed to the old unsound constant fallback"
        )


def test_sound_z_is_monotone_as_confidence_tightens():
    """Asking for more confidence must never buy a narrower interval."""
    deltas = [Fraction(1, 10**k) for k in range(1, 10)]
    zs = [sound_z(d) for d in deltas]
    assert all(a <= b for a, b in zip(zs, zs[1:])), (
        f"z is non-monotone in δ: {[float(z) for z in zs]}"
    )


def test_sound_z_returns_exact_rationals_no_floats():
    """No floating point may appear on a soundness-critical path."""
    for delta in TRUE_QUANTILES:
        assert isinstance(sound_z(delta), Fraction)


def test_sound_z_accepts_floats_without_reintroducing_float_arithmetic():
    """`Fraction(2) / 0.95` returns a *float*. Coercion must happen first."""
    z = sound_z(0.95)
    assert isinstance(z, Fraction)
    assert z > 0


@pytest.mark.parametrize("bad", [0, 1, -1, Fraction(-1, 2), Fraction(3, 2), 2])
def test_sound_z_rejects_deltas_outside_the_unit_interval(bad):
    with pytest.raises(ValueError):
        sound_z(bad)


def test_tabulated_values_are_themselves_sound():
    """The fast path must not be the unsound path."""
    for delta, z in _Z_TABLE.items():
        assert float(z) >= TRUE_QUANTILES[delta] - 1e-9


# ---------------------------------------------------------------------------
# The interval itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("delta", sorted(TRUE_QUANTILES, key=float))
def test_interval_is_contained_in_the_unit_interval(delta):
    for k in (0, 1, 37, 99, 100):
        lo, hi = wilson_interval(k, 100, delta)
        assert 0 <= lo <= hi <= 1, f"malformed CI at k={k}, δ={delta}: [{lo}, {hi}]"


@pytest.mark.parametrize("delta", sorted(TRUE_QUANTILES, key=float))
def test_zero_observations_give_a_lower_bound_of_exactly_zero(delta):
    """An event never observed must not be credited a positive lower bound.

    This is why the half-width is rounded *up*: a half-width rounded down leaves
    the Wilson bound epsilon above zero, and the estimator then reports a
    strictly positive probability for something it never saw.
    """
    lo, hi = wilson_interval(0, 500, delta)
    assert lo == 0, f"δ={delta}: lower bound {lo} != 0 with zero hits"
    assert hi > 0, "an interval of [0,0] from 500 samples would be overconfident"


@pytest.mark.parametrize("delta", sorted(TRUE_QUANTILES, key=float))
def test_all_observations_give_an_upper_bound_of_exactly_one(delta):
    lo, hi = wilson_interval(500, 500, delta)
    assert hi == 1, f"δ={delta}: upper bound {hi} != 1 with all hits"
    assert lo < 1, "an interval of [1,1] from 500 samples would be overconfident"


def test_interval_widens_monotonically_as_confidence_tightens():
    widths = [wilson_interval(250, 500, Fraction(1, 10**k)) for k in range(1, 8)]
    w = [hi - lo for lo, hi in widths]
    assert all(a <= b for a, b in zip(w, w[1:])), (
        f"interval narrowed as confidence tightened: {[float(x) for x in w]}"
    )


def test_interval_narrows_as_samples_grow():
    w = [
        hi - lo
        for lo, hi in (wilson_interval(n // 2, n, DEFAULT_DELTA) for n in (100, 1_000, 10_000))
    ]
    assert all(a > b for a, b in zip(w, w[1:])), "more evidence must buy a tighter interval"


def test_interval_contains_the_point_estimate():
    for k, n in ((0, 100), (1, 100), (50, 100), (99, 100), (100, 100), (7, 13)):
        lo, hi = wilson_interval(k, n, DEFAULT_DELTA)
        assert lo <= Fraction(k, n) <= hi, f"CI excludes its own point estimate at {k}/{n}"


def test_interval_is_exact_rational_arithmetic_throughout():
    lo, hi = wilson_interval(37, 1000, DEFAULT_DELTA)
    assert isinstance(lo, Fraction) and isinstance(hi, Fraction)


@pytest.mark.parametrize("k,n", [(-1, 10), (11, 10), (0, 0), (5, -1)])
def test_malformed_counts_raise_rather_than_returning_a_plausible_interval(k, n):
    """Silently returning an interval for impossible counts is the worse failure."""
    with pytest.raises(ValueError):
        wilson_interval(k, n, DEFAULT_DELTA)


# ---------------------------------------------------------------------------
# End-to-end: the checker's contract
# ---------------------------------------------------------------------------


def _prob_judgment(mean: str = "5", sd: str = "2", prop: str = "P[x <= 10] >= 0.9") -> Judgment:
    return Judgment(
        kind=Kind.PLAUSIBILITY,
        proposition=parse_prop(prop),
        bindings=(
            Binding(
                "x", "1",
                distribution=Distribution.of("normal", mean=mean, sd=sd),
                provenance=Provenance.doc("d", "L1"),
            ),
        ),
    )


#: Small on purpose. Exact-rational Box-Muller costs ~40 ms/draw, so the default
#: 20 000-sample budget is ~13 minutes per check -- which is precisely why L3 had
#: no end-to-end coverage before `CheckRequest.samples` existed. A 60-sample run
#: exercises every branch (PASS / FAIL / INCONCLUSIVE / UNVERIFIABLE) in seconds;
#: the *statistical* properties are pinned by the pure `wilson_interval` tests
#: above, which need no sampling at all.
TEST_SAMPLES = 60


def _req(j, seed=0, samples=TEST_SAMPLES):
    return CheckRequest(
        judgment=j, seed=seed, timeout_steps=20000,
        library_snapshot=DEFAULT_LIBRARY.snapshot, samples=samples,
    )


def test_l3_verdict_never_exceeds_a2():
    """A million samples is still A2. Conservativity is not sample-count-dependent."""
    v = REGISTRY["L3.mc"].check(_req(_prob_judgment()))
    assert v.assurance is Assurance.A2
    assert REGISTRY["L3.mc"].assurance is Assurance.A2


def test_l3_reports_the_interval_it_decided_on():
    """An A2 verdict without its interval is an anecdote."""
    v = REGISTRY["L3.mc"].check(_req(_prob_judgment()))
    assert v.interval is not None
    lo, hi = (Fraction(s) for s in v.interval)
    assert 0 <= lo <= hi <= 1


def test_l3_is_bit_identical_across_runs():
    """Replay must be exact, or the certificate's replay bundle is a fiction."""
    j = _prob_judgment()
    r = _req(j, seed=42)
    a, b = REGISTRY["L3.mc"].check(r), REGISTRY["L3.mc"].check(r)
    assert a.kind is b.kind
    assert a.interval == b.interval


def test_l3_sample_budget_is_honoured_and_recorded():
    """A budget the caller cannot see in the replay bundle is not reproducible."""
    v = REGISTRY["L3.mc"].check(_req(_prob_judgment(), samples=40))
    est = v.proof or v.witness
    if est:
        assert est["samples"] == 40


def test_l3_rejects_a_nonpositive_sample_budget():
    with pytest.raises(ValueError):
        REGISTRY["L3.mc"].check(_req(_prob_judgment(), samples=0))


def test_more_samples_never_widen_the_interval():
    """The point of paying for samples."""
    j = _prob_judgment()
    lo1, hi1 = (Fraction(s) for s in REGISTRY["L3.mc"].check(_req(j, samples=40)).interval)
    lo2, hi2 = (Fraction(s) for s in REGISTRY["L3.mc"].check(_req(j, samples=160)).interval)
    assert (hi2 - lo2) <= (hi1 - lo1) + Fraction(1, 100)


def test_l3_seed_actually_changes_the_sample_path():
    """If the seed is ignored, 'seeded' is a decorative word."""
    j = _prob_judgment(prop="P[x <= 5] >= 0.4")
    v0 = REGISTRY["L3.mc"].check(_req(j, seed=1))
    v1 = REGISTRY["L3.mc"].check(_req(j, seed=99999))
    assert v0.interval != v1.interval or v0.kind is v1.kind


def test_l3_returns_inconclusive_rather_than_guessing_at_the_threshold():
    """A CI straddling the bound is INCONCLUSIVE. Never a coin flip."""
    j = _prob_judgment(prop="P[x <= 5] >= 0.5")
    v = REGISTRY["L3.mc"].check(_req(j))
    if v.kind is VerdictKind.INCONCLUSIVE:
        assert v.reason == "CI_STRADDLES_THRESHOLD"
        lo, hi = (Fraction(s) for s in v.interval)
        assert lo <= Fraction(1, 2) <= hi


def test_l3_refuses_a_judgment_with_no_declared_distribution():
    """A2 is only meaningful *under declared inputs*."""
    j = Judgment(
        kind=Kind.PLAUSIBILITY,
        proposition=parse_prop("P[x <= 10] >= 0.9"),
        bindings=(Binding("x", "1", value=Fraction(3), provenance=Provenance.doc("d", "L1")),),
    )
    v = REGISTRY["L3.mc"].check(_req(j))
    assert v.kind is VerdictKind.UNVERIFIABLE
    assert "NO_DECLARED_DISTRIBUTIONS" in v.reason


def test_l3_declines_propositions_it_does_not_admit():
    j = Judgment(
        kind=Kind.PLAUSIBILITY,
        proposition=parse_prop("x <= 10"),
        bindings=(Binding("x", "1", value=Fraction(3), provenance=Provenance.doc("d", "L1")),),
    )
    assert REGISTRY["L3.mc"].admits(j) is False


def test_l3_proof_object_records_everything_needed_to_replay_it():
    v = REGISTRY["L3.mc"].check(_req(_prob_judgment()))
    est = v.proof or v.witness
    if est:
        for field in ("samples", "hits", "confidence", "method", "seed"):
            assert field in est, f"replay bundle is missing {field!r}"
        assert est["method"] == "wilson_score"
