"""
The fleet scheduler and the system objective function (ARCHITECTURE V4.2 §L8).

The review's sharpest structural criticism: "there is no system-level objective
function — every subsystem optimises locally." This module states the objective
once, in one place, and makes every scheduling decision a consequence of it:

    OBJECTIVE. Given pending verification jobs with measured checker operating
    characteristics, maximise expected criticality-weighted uncertainty removed,
        Σ_selected  w_j · ExpectedGainBits_j ,
    subject to Σ cost_j ≤ B.

where w_j is the job's criticality (its blast radius from the counterfactual
engine is the recommended default — risk concentration priced directly into
scheduling) and ExpectedGainBits comes from economics/trust_gain.py.

This is a 0-1 knapsack. The scheduler uses the classical greedy by density
w·gain/cost with the better-of(greedy, best-single-item) safeguard, which
guarantees at least ½ of the optimum for knapsack — an explicit, tested bound
rather than a heuristic hope. Ties break deterministically by job id, so a
schedule is replayable like everything else: `Schedule.hash` commits to the
inputs and the policy.

What this is *not*: a trust decision. A job the scheduler defers is undone, not
approved; deferral can only leave states as they are or let them decay toward
STALE, never improve them. The scheduler allocates attention; the lattice
allocates trust.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Sequence, Tuple

from .celv.canonical import hash_obj
from .economics.trust_gain import CheckerModel


@dataclass(frozen=True)
class Job:
    """One pending verification with everything the objective needs."""

    job_id: str
    prior_defect_p: float
    criticality: float  # e.g. 1 + blast_radius from graph/counterfactual.py
    cost: float  # checker-milliseconds, same currency as the planner's table
    model: CheckerModel

    def __post_init__(self) -> None:
        if not 0.0 <= self.prior_defect_p <= 1.0:
            raise ValueError("prior out of range")
        if self.criticality <= 0 or self.cost <= 0:
            raise ValueError("criticality and cost must be positive")

    @property
    def value(self) -> float:
        return self.criticality * self.model.expected_gain_bits(self.prior_defect_p)

    @property
    def density(self) -> float:
        return self.value / self.cost


@dataclass(frozen=True)
class Schedule:
    selected: Tuple[str, ...]
    deferred: Tuple[str, ...]
    total_cost: float
    total_value: float
    budget: float
    policy: str = "greedy-density+best-single/knapsack-1/2-bound@1.0.0"

    @property
    def hash(self) -> str:
        return hash_obj(
            {
                "selected": list(self.selected),
                "deferred": list(self.deferred),
                "budget": repr(self.budget),
                "policy": self.policy,
            }
        )


def schedule(jobs: Sequence[Job], budget: float) -> Schedule:
    """Deterministic ½-approximate knapsack schedule under `budget`.

    Greedy by value density, then compare against the best single affordable
    job; return the better set. max(greedy, best-single) ≥ OPT/2 for 0-1
    knapsack (standard argument: greedy's prefix plus the first rejected item
    bounds OPT; one of the two terms is ≥ OPT/2).
    """
    if budget < 0:
        raise ValueError("budget must be non-negative")
    ids = [j.job_id for j in jobs]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate job ids")

    order = sorted(jobs, key=lambda j: (-j.density, j.job_id))
    chosen: List[Job] = []
    spent = 0.0
    for j in order:
        if spent + j.cost <= budget:
            chosen.append(j)
            spent += j.cost

    greedy_value = sum(j.value for j in chosen)
    affordable = [j for j in jobs if j.cost <= budget]
    best_single = max(affordable, key=lambda j: (j.value, j.job_id), default=None)

    if best_single is not None and best_single.value > greedy_value:
        chosen, spent = [best_single], best_single.cost

    sel = tuple(sorted(j.job_id for j in chosen))
    return Schedule(
        selected=sel,
        deferred=tuple(sorted(set(ids) - set(sel))),
        total_cost=spent,
        total_value=sum(j.value for j in chosen),
        budget=budget,
    )
