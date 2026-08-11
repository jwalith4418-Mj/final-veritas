"""
Trust as a *living state* (ARCHITECTURE V4.2 §L1).

The V4.1 model treated a certificate as a static object: emitted once, valid
until superseded. That is proof *storage*, not trust *maintenance*. This module
answers the question a reviewer put as "what is the half-life of a proof?" — and
answers it mechanically, not rhetorically.

The model
---------

A certificate's declared assurance is a statement about the moment of emission.
Its **effective** assurance at time *t* is the meet of the declared class with
every entropy source that has accumulated since:

  * **Age.** Each assurance class has a shelf life. A0 proof objects are
    theorems of a declared theory — the *theorem* does not decay, but the
    theory's frontier does, so A0 age-decay is driven entirely by frontier
    entries, never by the calendar. A2 (statistical) and A3 (attested) verdicts
    are claims about a sampled or attested *world*, and the world moves: they
    carry finite shelf lives.
  * **Frontier supersession.** Any superseded frontier entry (library version,
    standard, upstream certificate) caps effective assurance at A3: the verdict
    now merely *agrees with named-but-outdated evidence*.
  * **Undischarged environment/distribution conditions.** These were always
    load-bearing residuals; past the class shelf life they become *expired*
    residuals and force EVIDENCE_EXPIRED.

Conservativity is preserved by construction: `effective_state` can only lower
assurance, never raise it (`test_lifecycle.py::test_decay_never_upgrades` is the
pinned property). Deleting this module returns you exactly to V4.1 semantics —
it is a monotone weakening layer, so it cannot introduce trust.

Determinism: time enters as an integer day count supplied by the caller. This
module never reads the clock (the purity discipline of `checkers/base.py`
applies to the lifecycle plane too).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Tuple

from ..judgment.certificate import Certificate
from ..lattice import Assurance
from ..resilience.state import OperationalState

#: Sentinel: "never decays from age alone".
NEVER = -1


@dataclass(frozen=True)
class DecayPolicy:
    """Shelf life in days per assurance class, content-addressable and versioned.

    Like the planner's policy table, this is *data*, not code: its dict form is
    hashed into any report derived from it, so two organisations disputing an
    expiry can first check they used the same policy.
    """

    version: str = "1.0.0"
    shelf_life_days: Dict[Assurance, int] = field(
        default_factory=lambda: {
            Assurance.A0: NEVER,  # theorems age via their frontier, not the calendar
            Assurance.A1: NEVER,  # sound enclosures likewise
            Assurance.A2: 180,  # statistical claims about a sampled world
            Assurance.A3: 90,  # attestation is the most perishable evidence
            Assurance.UNTRUSTED: 0,
        }
    )
    #: age (days) past shelf life at which state hardens from STALE to EXPIRED
    grace_days: int = 30

    def as_dict(self) -> Dict[str, object]:
        return {
            "version": self.version,
            "shelf_life_days": {k.value: v for k, v in self.shelf_life_days.items()},
            "grace_days": self.grace_days,
        }


DEFAULT_DECAY_POLICY = DecayPolicy()


def half_life_days(assurance: Assurance, policy: DecayPolicy = DEFAULT_DECAY_POLICY) -> Optional[int]:
    """The documented answer to "what is the half-life of a proof?".

    Returns None for classes that decay only through their frontier.
    """
    s = policy.shelf_life_days[assurance]
    return None if s == NEVER else s


@dataclass(frozen=True)
class TrustState:
    """The living state of one certificate at a supplied instant."""

    certificate_hash: str
    declared: Assurance
    effective: Assurance
    state: OperationalState
    age_days: int
    #: machine-readable reasons, ordered strongest cause first
    reasons: Tuple[str, ...] = ()
    #: frontier refs found superseded — the revalidation worklist
    superseded_refs: Tuple[str, ...] = ()
    policy_version: str = DEFAULT_DECAY_POLICY.version

    @property
    def actionable(self) -> bool:
        return self.state in (OperationalState.STALE, OperationalState.EVIDENCE_EXPIRED)


def _meet(a: Assurance, b: Assurance) -> Assurance:
    return a.meet(b)


def effective_state(
    cert: Certificate,
    *,
    age_days: int,
    superseded: FrozenSet[str] = frozenset(),
    policy: DecayPolicy = DEFAULT_DECAY_POLICY,
) -> TrustState:
    """Compute the certificate's effective assurance and operational state now.

    `superseded` is the set of `FrontierEntry.ref` values known (from the VKG /
    ledger supersession events) to have been superseded since emission.
    """
    if age_days < 0:
        raise ValueError("age_days must be non-negative")

    declared = cert.assurance
    effective = declared
    reasons: List[str] = []

    # 1. Frontier supersession dominates: the verdict now agrees with outdated
    #    named evidence — exactly the A3 reading, so cap there.
    hit = tuple(sorted(f.ref for f in cert.frontier if f.ref in superseded))
    if hit:
        effective = _meet(effective, Assurance.A3)
        reasons.append(f"frontier-superseded:{','.join(hit)}")

    # 2. Age vs class shelf life.
    shelf = policy.shelf_life_days[effective]
    state = OperationalState.CURRENT
    if hit:
        state = OperationalState.CONDITIONALLY_TRUSTED
    if shelf != NEVER and age_days > shelf:
        if age_days > shelf + policy.grace_days:
            state = OperationalState.EVIDENCE_EXPIRED
            effective = _meet(effective, Assurance.UNTRUSTED)
            reasons.append(f"expired:age={age_days}d>shelf={shelf}d+grace={policy.grace_days}d")
        else:
            state = OperationalState.STALE
            reasons.append(f"stale:age={age_days}d>shelf={shelf}d")

    # 3. Undischarged environment/distribution conditions past shelf life of the
    #    *declared* class harden staleness: the residual itself has expired.
    if state is OperationalState.STALE:
        undischarged = [c for c in cert.conditions if not c.discharged_by and c.type in ("environment", "distribution")]
        if undischarged:
            state = OperationalState.EVIDENCE_EXPIRED
            effective = _meet(effective, Assurance.UNTRUSTED)
            reasons.append(f"undischarged-residuals:{len(undischarged)}")

    # Conservativity of the lifecycle plane: monotone weakening only.
    assert effective.rank >= declared.rank, "lifecycle plane attempted to raise assurance"

    return TrustState(
        certificate_hash=cert.id,
        declared=declared,
        effective=effective,
        state=state,
        age_days=age_days,
        reasons=tuple(reasons),
        superseded_refs=hit,
        policy_version=policy.version,
    )
