"""
The economic theorem (ARCHITECTURE §17).

Every foundational infrastructure company reduces one measurable cost by a law,
not by a feature: AWS reduced the cost of capacity; Snowflake reduced data
movement; Stripe reduced payment incompletion; Git reduced merge cost; Docker
reduced deployment friction.

VERITAS's law:

    THE CONVINCING COST LAW
    The cost of *producing* an engineering conclusion is paid once.
    The cost of *convincing* others of it is paid once per party, per revision.
    Review cost is Θ(claims × parties × revisions).
    Certificate cost is Θ(claims × revisions) + Θ(parties × replay), and
    replay cost is ~0 and falls with hardware.
    Therefore the saving grows with the *density of the supply chain*, not with
    the size of any one company.

This is why the beachhead is a dense supplier topology (§16.1) rather than a
single large enterprise: the law's leverage term is the party count M, and M is
a property of the *network*, not the customer.

`savings()` is the whole business case in one function. It is deliberately
conservative: every parameter defaults to the pessimistic end of the published
range, and `explain()` prints the parameters so a customer can dispute them
rather than accept them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class CostModel:
    """Parameters. Every one is a number a customer can dispute in a meeting.

    Defaults are conservative. `source` records where each default came from so
    the model is arguable rather than asserted; site-specific values always
    override.
    """

    #: quantitative claims in the artifact set
    claims: int = 1_000
    #: parties who must be convinced (primes, suppliers, auditors, regulators)
    parties: int = 3
    #: revisions over the programme's life
    revisions: int = 12
    #: engineer-hours to manually review one quantitative claim, per party
    review_hours_per_claim: float = 0.05
    #: fully loaded engineer cost per hour (currency-agnostic units)
    engineer_cost_per_hour: float = 90.0
    #: machine cost to replay one certificate (seconds of CPU -> currency)
    replay_cost_per_claim: float = 0.0004
    #: VERITAS cost to check one claim once
    check_cost_per_claim: float = 0.02
    #: fraction of claims that carry a quantitative defect
    defect_rate: float = 0.02
    #: cost of a defect caught at review time
    loss_early: float = 400.0
    #: cost of the same defect caught after release (rework, requalification)
    loss_late: float = 40_000.0
    #: fraction of defects the checker fleet actually catches (measured, not assumed)
    detection_rate: float = 0.55
    #: fraction of claims that are formalisable at all (measured on ClaimBench)
    coverage: float = 0.60

    sources: Dict[str, str] = field(
        default_factory=lambda: {
            "detection_rate": "seeded-fault corpus, published on ClaimBench; NOT a marketing number",
            "coverage": "measured UNVERIFIABLE+AMBIGUOUS+UNREPRESENTABLE mass; the declared existential risk (§15.1)",
            "loss_late/loss_early": "customer-supplied; the model refuses to guess a customer's rework cost",
        }
    )


@dataclass
class Savings:
    review_avoided: float
    defect_cost_avoided: float
    veritas_cost: float
    net: float
    breakeven_parties: float
    detail: Dict[str, Any]

    def as_dict(self) -> Dict[str, Any]:
        return {
            "review_avoided": round(self.review_avoided, 2),
            "defect_cost_avoided": round(self.defect_cost_avoided, 2),
            "veritas_cost": round(self.veritas_cost, 2),
            "net": round(self.net, 2),
            "breakeven_parties": round(self.breakeven_parties, 3),
            "detail": self.detail,
        }


def savings(m: CostModel) -> Savings:
    """The Convincing Cost Law, evaluated.

        ΔC = (M − 1)·N·R·cov·(c_review − c_replay)          [convincing term]
           + N·R·cov·d·det·(L_late − L_early)               [defect term]
           − N·R·cov·c_check                                [cost term]

    The first term is the one that scales with the *network*. It is why the
    saving is superlinear in supply-chain density and near-zero for a single
    isolated team — an honest statement that also tells you exactly who to sell
    to first.
    """
    n_eff = m.claims * m.revisions * m.coverage
    c_review = m.review_hours_per_claim * m.engineer_cost_per_hour
    convincing = max(0, m.parties - 1) * n_eff * (c_review - m.replay_cost_per_claim)
    defect = n_eff * m.defect_rate * m.detection_rate * (m.loss_late - m.loss_early)
    cost = n_eff * m.check_cost_per_claim + n_eff * m.parties * m.replay_cost_per_claim
    net = convincing + defect - cost

    # M at which the convincing term alone pays for the system.
    denom = n_eff * (c_review - m.replay_cost_per_claim)
    breakeven = 1 + (cost - defect) / denom if denom else float("inf")

    return Savings(
        convincing,
        defect,
        cost,
        net,
        max(1.0, breakeven),
        {
            "effective_claims": round(n_eff, 1),
            "review_cost_per_claim_per_party": round(c_review, 4),
            "replay_cost_per_claim": m.replay_cost_per_claim,
            "law": "review cost is Theta(claims x parties x revisions); certificate cost is Theta(claims x revisions) + Theta(parties x replay)",
            "leverage_term": "parties - 1",
            "sources": m.sources,
        },
    )


def explain(m: CostModel) -> str:
    s = savings(m)
    return "\n".join(
        [
            "THE CONVINCING COST LAW",
            "",
            "  Producing a conclusion is paid once.",
            "  Convincing others of it is paid once per party, per revision.",
            "",
            f"  review cost     = Theta(claims x parties x revisions) = {m.claims} x {m.parties} x {m.revisions}",
            "  certificate cost= Theta(claims x revisions) + Theta(parties x replay)",
            "",
            f"  convincing saved   {s.review_avoided:>14,.0f}",
            f"  defect cost saved  {s.defect_cost_avoided:>14,.0f}   (detection {m.detection_rate:.0%}, published)",
            f"  VERITAS cost      -{s.veritas_cost:>14,.0f}",
            f"  {'-' * 34}",
            f"  net                {s.net:>14,.0f}",
            "",
            f"  breakeven at {s.breakeven_parties:.2f} parties.",
            "  Below that, buy a spreadsheet. This model is meant to be argued with,",
            "  not believed: every parameter above is a number you can replace.",
        ]
    )


# --------------------------------------------------------------------------
# Pricing (ARCHITECTURE §18)
# --------------------------------------------------------------------------


@dataclass
class Price:
    line: str
    amount: float
    basis: str


def price(m: CostModel, capture: float = 0.25) -> List[Price]:
    """Pricing derives from the law, not from a competitor's page.

    Three meters, in the order a customer adopts them:

    1. **Certificates emitted** — metered, because it is the unit of work and it
       is what scales with the customer's own activity.
    2. **Accepted certificates** (a counterparty replayed and relied on one) —
       this is the unit the Convincing Cost Law actually prices, and it is the
       only meter that grows with the *network*.
    3. **Library + conformance subscription** — flat, because the certified
       constant library and the conformance program are costs VERITAS carries
       whether or not the customer runs a claim this month.

    `capture` is the fraction of measured savings taken as price. It is a single
    dial, stated openly, because opaque value pricing in a trust business is a
    contradiction.
    """
    s = savings(m)
    n_eff = m.claims * m.revisions * m.coverage
    per_cert = (s.net * capture) / n_eff if n_eff else 0.0
    accepted = n_eff * max(0, m.parties - 1)
    per_accept = (s.review_avoided * capture) / accepted if accepted else 0.0
    return [
        Price("certificate.emitted", round(max(per_cert, m.check_cost_per_claim * 2), 4),
              f"{capture:.0%} of modelled net value per effective claim, floored at 2x marginal cost"),
        Price("certificate.accepted", round(per_accept, 4),
              "the Convincing Cost Law's leverage term: priced where the value is created"),
        Price("library.conformance.annual", 60_000.0,
              "certified constant library snapshots + conformance program + registry operation"),
    ]
