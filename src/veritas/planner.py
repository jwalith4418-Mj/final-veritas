"""
The planner (ARCHITECTURE §13.2).

    plan : (kind, fragment, cost budget) -> ordered checker sequence

The planner is a **deterministic function defined by a content-addressed policy
table**. Its hash goes into every certificate, so planner behaviour is replayable
like everything else.

Two rules define the ordering:

* **soundest-admissible-first within budget** — never serve a weaker class when a
  stronger one is admissible and affordable;
* **cheapest-falsifier-first** — most real defects die at L0/L1 for cents, so the
  expected cost of finding a defect is minimised by running the cheap sound
  checkers before the expensive ones.

There is **no ML in the serving path of the deterministic plane.** Learning may
*propose* table revisions offline; every revision passes the full regression and
benchmark suite before adoption (§13.2). `propose_revision` is that offline door,
and it is deliberately incapable of mutating the live table.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .celv.canonical import hash_obj
from .judgment.model import Judgment
from .lattice import Assurance


@dataclass(frozen=True)
class PolicyRow:
    kind: str
    fragment: str
    #: ordered checker ids
    sequence: Tuple[str, ...]
    #: declared unit cost of each checker, in "checker-milliseconds" — used only
    #: for budgeting, never for the verdict.
    note: str = ""

    def as_dict(self) -> Dict[str, object]:
        return {
            "kind": self.kind,
            "fragment": self.fragment,
            "sequence": list(self.sequence),
            "note": self.note,
        }


#: Declared unit costs. Ordering is by (assurance rank, cost), i.e. soundest
#: first, then cheapest — which is also cheapest-falsifier-first because the
#: sound cheap checkers (L0, L1) are the ones that kill most real defects.
CHECKER_COST: Dict[str, int] = {
    "L0.units": 1,
    "L1.interval": 4,
    "L2.lra": 40,
    "L3.mc": 400,
    "L4.library": 6,
    "L5.artifact": 12,
}

CHECKER_CLASS: Dict[str, Assurance] = {
    "L0.units": Assurance.A0,
    "L1.interval": Assurance.A1,
    "L2.lra": Assurance.A0,
    "L3.mc": Assurance.A2,
    "L4.library": Assurance.A3,
    "L5.artifact": Assurance.A3,
}


@dataclass
class PolicyTable:
    """Content-addressed. `hash` appears in every certificate (§5.1)."""

    rows: Tuple[PolicyRow, ...]
    version: str = "1.0.0"

    @property
    def hash(self) -> str:
        return hash_obj(
            {"version": self.version, "rows": [r.as_dict() for r in sorted(self.rows, key=lambda r: (r.kind, r.fragment))]}
        )

    def lookup(self, kind: str, fragment: str) -> Optional[PolicyRow]:
        for r in self.rows:
            if r.kind == kind and r.fragment == fragment:
                return r
        for r in self.rows:
            if r.kind == kind and r.fragment == "*":
                return r
        return None


DEFAULT_POLICY = PolicyTable(
    rows=(
        PolicyRow("CONSISTENCY", "QF_LRA", ("L0.units", "L2.lra"),
                  "unit soundness first: a dimensional defect makes SAT meaningless"),
        PolicyRow("CONSISTENCY", "QF_NRA", ("L0.units", "L1.interval"),
                  "QF_NRA is not admitted by L2.lra; L1 gives a sound enclosure"),
        PolicyRow("CONSISTENCY", "*", ("L0.units",), "fail closed outside admitted fragments"),
        PolicyRow("SATISFACTION", "QF_LRA", ("L0.units", "L1.interval", "L2.lra"),
                  "L1 is the cheap falsifier; L2 upgrades PASS to A0 by refutation"),
        PolicyRow("SATISFACTION", "QF_NRA", ("L0.units", "L1.interval"), ""),
        PolicyRow("SATISFACTION", "PROB", ("L0.units", "L3.mc"), "probabilistic bounds are A2 by construction"),
        PolicyRow("SATISFACTION", "*", ("L0.units",), "fail closed"),
        PolicyRow("PLAUSIBILITY", "QF_LRA", ("L0.units", "L4.library", "L1.interval"), ""),
        PolicyRow("PLAUSIBILITY", "QF_NRA", ("L0.units", "L4.library", "L1.interval"), ""),
        PolicyRow("PLAUSIBILITY", "*", ("L0.units", "L4.library"), ""),
        PolicyRow("COMPLIANCE", "*", ("L0.units", "L4.library"), "profile obligations are discharged by the closure checker"),
        PolicyRow("DISCHARGE", "*", ("L0.units", "L5.artifact", "L1.interval"), ""),
        PolicyRow("DISCHARGE", "QF_LRA", ("L0.units", "L5.artifact", "L2.lra"), ""),
    )
)


@dataclass(frozen=True)
class Plan:
    sequence: Tuple[str, ...]
    policy_hash: str
    budget: int
    dropped: Tuple[str, ...] = ()

    def as_dict(self) -> Dict[str, object]:
        return {
            "sequence": list(self.sequence),
            "policy_table_hash": self.policy_hash,
            "budget": self.budget,
            "dropped_for_budget": list(self.dropped),
        }


def plan(j: Judgment, budget: int = 10_000, table: PolicyTable = DEFAULT_POLICY) -> Plan:
    """Deterministic: identical (kind, fragment, budget, table) -> identical plan."""
    row = table.lookup(j.kind.value, j.fragment)
    if row is None:
        return Plan(("L0.units",), table.hash, budget)
    kept: List[str] = []
    dropped: List[str] = []
    spent = 0
    for cid in row.sequence:
        cost = CHECKER_COST.get(cid, 1)
        if spent + cost > budget and kept:
            dropped.append(cid)
            continue
        kept.append(cid)
        spent += cost
    return Plan(tuple(kept), table.hash, budget, tuple(dropped))


@dataclass
class RevisionProposal:
    """Offline-only. Produced from override-ledger evidence; adopted only after
    the full regression and benchmark suite passes (§13.2)."""

    rationale: str
    row: PolicyRow
    evidence_override_ids: Tuple[str, ...] = ()
    benchmark_delta: Dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, object]:
        return {
            "rationale": self.rationale,
            "row": self.row.as_dict(),
            "evidence_override_ids": list(self.evidence_override_ids),
            "benchmark_delta": self.benchmark_delta,
        }


def propose_revision(
    table: PolicyTable, proposal: RevisionProposal, regression_passed: bool
) -> PolicyTable:
    """Return a *new* table. Refuses without a passing regression run.

    This function cannot mutate a live table: `PolicyTable.rows` is a tuple and
    the caller receives a distinct object with a distinct hash. Adoption is
    therefore always an explicit, auditable, hash-changing event.
    """
    if not regression_passed:
        raise ValueError(
            "policy revisions require a passing regression + benchmark run before "
            "adoption (ARCHITECTURE §13.2); no ML in the serving path"
        )
    rows = [r for r in table.rows if not (r.kind == proposal.row.kind and r.fragment == proposal.row.fragment)]
    rows.append(proposal.row)
    major, minor, _ = table.version.split(".")  # patch resets to 0 on a minor bump
    return PolicyTable(tuple(rows), version=f"{major}.{int(minor) + 1}.0")
