"""
Operational states — verification is not binary (ARCHITECTURE V4.2 §L2).

V4.1 exposed a binary surface: a certificate exists and is `current`, or it is
`superseded`. Enterprises do not operate that way: they keep flying the fleet
while a library CVE is triaged. The missing vocabulary is the set of *lawful
intermediate states* between "verified" and "invalid", each with a defined
reading and a defined ceiling on the trust it may carry.

The ordering below is a total order of operational strength. It is deliberately
**separate from the assurance lattice**: assurance says *how strong the evidence
was*; operational state says *how much of that strength survives the present
moment and the present infrastructure conditions*. The two compose by meet in
`lifecycle.effective_state` and never by join — a degraded state can only cap
trust, never mint it.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict


class OperationalState(str, Enum):
    CURRENT = "CURRENT"  # emitted, in-shelf-life, frontier intact
    REPLAY_PENDING = "REPLAY_PENDING"  # emitted; independent replay not yet observed
    QUORUM_INCOMPLETE = "QUORUM_INCOMPLETE"  # differential/N-version agreement not yet reached
    CONDITIONALLY_TRUSTED = "CONDITIONALLY_TRUSTED"  # frontier ref superseded; usable pending recheck
    STALE = "STALE"  # past shelf life, within grace window
    EVIDENCE_EXPIRED = "EVIDENCE_EXPIRED"  # past grace; residuals expired; do not rely
    REVOKED = "REVOKED"  # explicitly withdrawn; terminal

    @property
    def rank(self) -> int:
        return _RANK[self]


_RANK: Dict[OperationalState, int] = {
    OperationalState.CURRENT: 0,
    OperationalState.REPLAY_PENDING: 1,
    OperationalState.QUORUM_INCOMPLETE: 2,
    OperationalState.CONDITIONALLY_TRUSTED: 3,
    OperationalState.STALE: 4,
    OperationalState.EVIDENCE_EXPIRED: 5,
    OperationalState.REVOKED: 6,
}

STATE_MEANING: Dict[OperationalState, str] = {
    OperationalState.CURRENT: "In shelf life, frontier intact. Full declared assurance applies.",
    OperationalState.REPLAY_PENDING: "Valid but no independent replay observed; treat margin claims as provisional.",
    OperationalState.QUORUM_INCOMPLETE: "A second independent checker class has not yet corroborated; usable, flagged.",
    OperationalState.CONDITIONALLY_TRUSTED: "An upstream dependency was superseded; effective assurance capped at A3 until recheck.",
    OperationalState.STALE: "Past shelf life within grace; schedule revalidation.",
    OperationalState.EVIDENCE_EXPIRED: "Past grace or residual conditions expired; must not be relied upon.",
    OperationalState.REVOKED: "Explicitly withdrawn. Terminal.",
}


def weakest(a: OperationalState, b: OperationalState) -> OperationalState:
    """Meet in the operational order: the weaker (higher-rank) state wins."""
    return a if a.rank >= b.rank else b
