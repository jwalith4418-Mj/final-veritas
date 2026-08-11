"""
Trust gain — verification as uncertainty reduction (ARCHITECTURE V4.2 §L7).

The reviewer's framing: before verification, uncertainty is U₀; after, U₁; the
value delivered is U₀ − U₁. This module makes that exact, using nothing beyond
Bayes and the two operating characteristics the seeded-fault benchmark already
measures for every checker class: recall *r* (P(FAIL | defect)) and false-alarm
rate *f* (P(FAIL | clean)).

Given a prior defect probability p₀ for a judgment:

    PASS observed:  p₁ = p₀(1−r) / (p₀(1−r) + (1−p₀)(1−f))
    FAIL observed:  p₁ = p₀·r    / (p₀·r    + (1−p₀)·f)      (f>0; f=0 ⇒ p₁=1)

and the trust gained by the observation, in bits, is the mutual information-
style reduction in binary entropy: H(p₀) − E[H(p₁)] for the *expected* gain of a
planned check, or H(p₀) − H(p₁) for a realised one. Expected gain is what the
scheduler optimises: it is nonnegative (conditioning never increases entropy),
so the objective is well-posed.

Two disciplines carried over from the rest of the system:

  * **Operating characteristics come from the seeded benchmark**, not from
    belief. `CheckerModel.from_bench` refuses characteristics that were not
    measured (r, f must be in [0,1] with provenance strings), keeping this
    module out of the guessing business.
  * **This is the economics plane, not the trust plane.** Nothing here changes
    a verdict or an assurance class. Trust gain prices *which check to run
    next*; the lattice still decides what the result is worth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict


def binary_entropy(p: float) -> float:
    """H(p) in bits; H(0)=H(1)=0."""
    if not 0.0 <= p <= 1.0:
        raise ValueError("probability out of range")
    if p in (0.0, 1.0):
        return 0.0
    return -(p * math.log2(p) + (1 - p) * math.log2(1 - p))


@dataclass(frozen=True)
class CheckerModel:
    """Measured operating characteristics of one checker class."""

    checker_id: str
    recall: float  # P(FAIL | defect)
    false_alarm: float  # P(FAIL | clean)
    #: provenance of the measurement (bench run hash / citation) — required
    measured_by: str

    def __post_init__(self) -> None:
        for name, v in (("recall", self.recall), ("false_alarm", self.false_alarm)):
            if not 0.0 <= v <= 1.0:
                raise ValueError(f"{name} out of [0,1]")
        if not self.measured_by:
            raise ValueError("operating characteristics require measurement provenance")

    @staticmethod
    def from_bench(checker_id: str, bench: Dict[str, float], run_hash: str) -> "CheckerModel":
        return CheckerModel(checker_id, bench["recall"], bench["false_alarm"], run_hash)

    # -- Bayes -----------------------------------------------------------

    def posterior_given_pass(self, prior: float) -> float:
        num = prior * (1 - self.recall)
        den = num + (1 - prior) * (1 - self.false_alarm)
        return num / den if den else prior

    def posterior_given_fail(self, prior: float) -> float:
        num = prior * self.recall
        den = num + (1 - prior) * self.false_alarm
        return num / den if den else 1.0

    def p_fail(self, prior: float) -> float:
        """Marginal probability the check FAILs."""
        return prior * self.recall + (1 - prior) * self.false_alarm

    # -- information -----------------------------------------------------

    def expected_gain_bits(self, prior: float) -> float:
        """Expected reduction in binary entropy from running this check.

        H(p₀) − [P(FAIL)·H(p|FAIL) + P(PASS)·H(p|PASS)] ≥ 0.
        """
        pf = self.p_fail(prior)
        post = pf * binary_entropy(self.posterior_given_fail(prior)) + (1 - pf) * binary_entropy(
            self.posterior_given_pass(prior)
        )
        return max(0.0, binary_entropy(prior) - post)

    def gain_per_cost(self, prior: float, cost: float) -> float:
        """Bits of uncertainty removed per unit checker cost — the comparison
        currency across verification strategies (the reviewer's 'principled way
        to choose between techniques')."""
        if cost <= 0:
            raise ValueError("cost must be positive")
        return self.expected_gain_bits(prior) / cost


def realised_gain_bits(prior: float, posterior: float) -> float:
    """H(p₀) − H(p₁) for an observed outcome. May be negative for a surprising
    FAIL near p₀≈0 — the check *increased* stated uncertainty, which is the
    honest accounting: discovering a defect you believed absent is information
    about the world and a loss of complacency, and it is reported as such."""
    return binary_entropy(prior) - binary_entropy(posterior)
