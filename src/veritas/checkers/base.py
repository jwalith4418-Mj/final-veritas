"""
Checker protocol (ARCHITECTURE §6.3).

Every checker declares:
  * a **level** (L0..L5) and a **class** (A0..A3) — the guarantee it can make;
  * an `admits()` predicate — which fragments/kinds it will accept;
  * `check()` — a *pure function* of (judgment, resolved bindings, seed).

Purity is not a style preference: it is what makes `verdict = F(C(J), bindings,
checker_id, checker_version, policy_table_hash, seed)` memoisable and replayable
(§11.2). A checker that reads the clock, the network or global state breaks
replay and is rejected by `tests/test_purity.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Protocol, Optional

from ..judgment.model import Judgment, Verdict
from ..lattice import Assurance, VerdictKind


@dataclass(frozen=True)
class CheckRequest:
    judgment: Judgment
    #: symbol -> SI value / interval / distribution, already resolved from bindings
    seed: int = 0
    timeout_steps: int = 20000
    #: content hash of the certified-data snapshot in use (L4/L5)
    library_snapshot: str = ""
    #: Monte Carlo sample budget for L3. `None` means the checker's default.
    #:
    #: Exposed because it was not, and that was a testability defect with real
    #: consequences: a single L3 check at the hard-coded 20 000 samples of
    #: exact-rational Box-Muller takes minutes, so no test could afford to
    #: exercise the checker end to end, and L3 -- the only source of A2 verdicts
    #: in the system -- sat at 21% coverage as a direct result. A component that
    #: cannot be run cheaply will not be run often, and a checker that is not
    #: run often is not a checker. The sample count is recorded in the verdict's
    #: replay bundle either way, so lowering it trades width for time honestly
    #: and visibly rather than silently.
    samples: Optional[int] = None


class Checker(Protocol):
    id: str
    version: str
    level: str
    assurance: Assurance
    #: A *gate-only* checker answers a different question from the judgment's.
    #: L0 answers "is this proposition well-typed?", not "does it hold?" — so its
    #: PASS may never be selected as the judgment's verdict, while its FAIL is
    #: decisive (a dimensional defect makes every later verdict meaningless).
    #: Conflating the two is the classic "the units check out, ship it" defect.
    gate_only: bool

    def admits(self, j: Judgment) -> bool: ...

    def check(self, req: CheckRequest) -> Verdict: ...


def unverifiable(j: Judgment, reason: str, checker: "Checker") -> Verdict:
    return Verdict(
        VerdictKind.UNVERIFIABLE,
        Assurance.UNTRUSTED,
        missing=tuple(j.missing),
        reason=reason,
        checker=checker.id,
        checker_version=checker.version,
    )


def inconclusive(reason: str, checker: "Checker", assurance: Assurance) -> Verdict:
    return Verdict(
        VerdictKind.INCONCLUSIVE,
        assurance,
        reason=reason,
        checker=checker.id,
        checker_version=checker.version,
    )


REGISTRY: Dict[str, Checker] = {}


def register(c: Checker) -> Checker:
    if c.id in REGISTRY:
        raise ValueError(f"duplicate checker id {c.id}")
    REGISTRY[c.id] = c
    return c
