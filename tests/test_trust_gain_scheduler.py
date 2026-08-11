"""V4.2 §L7–L8: information-theoretic trust gain and the ½-bounded scheduler."""

from __future__ import annotations

import itertools

import pytest

from veritas.economics.trust_gain import CheckerModel, binary_entropy, realised_gain_bits
from veritas.scheduler import Job, schedule

M = CheckerModel("l1-interval", recall=0.95, false_alarm=0.02, measured_by="bench:abc123")


def test_entropy_endpoints_and_symmetry():
    assert binary_entropy(0.0) == binary_entropy(1.0) == 0.0
    assert binary_entropy(0.5) == pytest.approx(1.0)
    assert binary_entropy(0.3) == pytest.approx(binary_entropy(0.7))
    with pytest.raises(ValueError):
        binary_entropy(1.5)


def test_pass_lowers_and_fail_raises_defect_probability():
    p0 = 0.2
    assert M.posterior_given_pass(p0) < p0 < M.posterior_given_fail(p0)


def test_expected_gain_nonnegative_everywhere():
    for p in [i / 20 for i in range(21)]:
        assert M.expected_gain_bits(p) >= 0.0


def test_perfect_checker_removes_all_uncertainty():
    perfect = CheckerModel("oracle", recall=1.0, false_alarm=0.0, measured_by="bench:x")
    p0 = 0.37
    assert perfect.expected_gain_bits(p0) == pytest.approx(binary_entropy(p0))


def test_uninformative_checker_gains_nothing():
    coin = CheckerModel("coin", recall=0.5, false_alarm=0.5, measured_by="bench:x")
    assert coin.expected_gain_bits(0.3) == pytest.approx(0.0, abs=1e-12)


def test_unmeasured_characteristics_rejected():
    with pytest.raises(ValueError):
        CheckerModel("guess", recall=0.9, false_alarm=0.1, measured_by="")
    with pytest.raises(ValueError):
        CheckerModel("bad", recall=1.2, false_alarm=0.1, measured_by="b")


def test_surprising_fail_reports_negative_realised_gain():
    p0 = 0.01
    p1 = M.posterior_given_fail(p0)
    assert realised_gain_bits(p0, p1) < 0


# -- scheduler ---------------------------------------------------------------

def _jobs():
    return [
        Job("a", 0.30, criticality=5.0, cost=10.0, model=M),
        Job("b", 0.30, criticality=1.0, cost=10.0, model=M),
        Job("c", 0.05, criticality=1.0, cost=1.0, model=M),
        Job("d", 0.50, criticality=8.0, cost=25.0, model=M),
    ]


def test_schedule_respects_budget_and_is_deterministic():
    s1 = schedule(_jobs(), budget=20.0)
    s2 = schedule(list(reversed(_jobs())), budget=20.0)
    assert s1.total_cost <= 20.0
    assert (s1.selected, s1.deferred) == (s2.selected, s2.deferred)
    assert s1.hash == s2.hash


def test_criticality_weights_win_at_equal_cost():
    s = schedule(_jobs()[:2], budget=10.0)  # room for exactly one of a/b
    assert s.selected == ("a",)


def test_half_optimal_bound_exhaustively():
    """Brute-force OPT over all subsets; assert value(schedule) >= OPT/2."""
    jobs, budget = _jobs(), 26.0
    best = 0.0
    for r in range(len(jobs) + 1):
        for combo in itertools.combinations(jobs, r):
            if sum(j.cost for j in combo) <= budget:
                best = max(best, sum(j.value for j in combo))
    s = schedule(jobs, budget)
    assert s.total_value >= best / 2 - 1e-12


def test_best_single_item_beats_bad_greedy():
    """Classic knapsack trap: many small items vs one large high-value item."""
    big = Job("big", 0.5, criticality=100.0, cost=10.0, model=M)
    tiny = Job("tiny", 0.5, criticality=1.0, cost=1.0, model=M)
    s = schedule([tiny, big], budget=10.0)
    assert s.selected == ("big",)


def test_duplicate_ids_and_bad_budget_rejected():
    with pytest.raises(ValueError):
        schedule([_jobs()[0], _jobs()[0]], budget=5.0)
    with pytest.raises(ValueError):
        schedule(_jobs(), budget=-1.0)


# -- bench → economics wiring -------------------------------------------------

def test_checker_model_loads_from_bench_output():
    from veritas.bench.harness import run_bench

    r = run_bench(seed=1, n_docs=8)
    oc = r.operating_characteristics()
    assert oc is not None, "bench must measure both characteristics on this corpus"
    m = CheckerModel.from_bench("pipeline", oc, oc["measured_by"])
    assert m.measured_by.startswith("claimbench:seed=1")
    assert m.expected_gain_bits(0.3) >= 0.0


def test_unmeasured_false_alarm_is_none_not_zero():
    from veritas.bench.harness import BenchResult

    r = BenchResult(seed=1, n_docs=0, true_positives=3, false_negatives=0)
    assert r.false_alarm is None
    assert r.operating_characteristics() is None
