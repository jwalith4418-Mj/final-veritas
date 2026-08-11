"""
Differential verification (ARCHITECTURE V4.2 §L4).

Replay proves *determinism*: the same computation reproduces the same bits. It
does not prove *correctness*: a checker with a logic defect replays its wrong
answer perfectly. The standard remedy is N-version programming — run
independently implemented deciders on the same judgment and require agreement.

Semantics (conservativity-preserving by construction):

  * **Agreement raises nothing.** A corroborated verdict keeps its assurance;
    the report merely records the quorum. Trust still comes only from the
    evidence class of each individual checker.
  * **Disagreement on decisive verdicts is release-blocking.** If one sound
    checker says PASS and another sound checker says FAIL on the same judgment,
    at least one of them is defective. That is the same severity class as a
    `ConservativityViolation` and it raises `DifferentialIncident` rather than
    returning a report — an incident is not a verdict.
  * **INCONCLUSIVE / UNVERIFIABLE never conflict** with anything: declining to
    answer is always consistent with any answer.

The comparison is on `VerdictKind` only. Margins legitimately differ between an
interval enclosure and a Monte Carlo estimate; the *decision* may not.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Sequence, Tuple

from ..checkers import REGISTRY
from ..checkers.base import CheckRequest
from ..judgment.model import Judgment, Verdict
from ..lattice import VerdictKind

#: verdict kinds that constitute an actual decision
DECISIVE = (VerdictKind.PASS, VerdictKind.FAIL)


class DifferentialIncident(Exception):
    """Two admissible checkers produced conflicting decisive verdicts.

    Carries everything needed to reproduce the conflict offline.
    """

    def __init__(self, judgment_id: str, verdicts: Dict[str, Verdict]) -> None:
        self.judgment_id = judgment_id
        self.verdicts = verdicts
        detail = ", ".join(f"{cid}={v.kind.value}" for cid, v in sorted(verdicts.items()))
        super().__init__(f"differential disagreement on {judgment_id}: {detail}")


@dataclass(frozen=True)
class DifferentialReport:
    judgment_id: str
    #: checker id -> verdict kind
    outcomes: Tuple[Tuple[str, str], ...]
    #: ids of checkers whose decisive verdicts agree
    quorum: Tuple[str, ...]
    #: True iff at least two independent checkers reached the same decisive verdict
    corroborated: bool


def differential_check(
    j: Judgment,
    checker_ids: Sequence[str],
    *,
    seed: int = 0,
    timeout_steps: int = 20000,
    library_snapshot: str = "",
) -> DifferentialReport:
    """Run each admissible named checker on `j` and compare decisions.

    Raises `DifferentialIncident` on conflicting decisive verdicts; otherwise
    returns a report. Gate-only checkers are excluded — they answer a different
    question, so their PASS is not comparable (see checkers/base.py).
    """
    verdicts: Dict[str, Verdict] = {}
    req = CheckRequest(judgment=j, seed=seed, timeout_steps=timeout_steps, library_snapshot=library_snapshot)
    for cid in checker_ids:
        c = REGISTRY.get(cid)
        if c is None:
            raise KeyError(f"unknown checker id {cid!r}")
        if getattr(c, "gate_only", False) or not c.admits(j):
            continue
        verdicts[cid] = c.check(req)

    decisive = {cid: v for cid, v in verdicts.items() if v.kind in DECISIVE}
    kinds = {v.kind for v in decisive.values()}
    if len(kinds) > 1:
        raise DifferentialIncident(j.id, decisive)

    quorum = tuple(sorted(decisive)) if len(decisive) >= 2 else ()
    return DifferentialReport(
        judgment_id=j.id,
        outcomes=tuple(sorted((cid, v.kind.value) for cid, v in verdicts.items())),
        quorum=quorum,
        corroborated=bool(quorum),
    )
