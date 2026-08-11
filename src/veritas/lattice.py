"""
The assurance lattice, the verdict structure, and the Conservativity invariant
(ARCHITECTURE §1.2, §6.1, §7).

This module is the mechanised form of the one governing law:

    THEOREM (Conservativity / Trust Conservation).
    No computational decision may report trust exceeding the evidence that
    supports it. Formally: for every certificate c with derivation DAG D,
        assurance(c) = ⨅_{s ∈ D} class(s)
    where ⨅ is the meet of the totally ordered lattice
        UNTRUSTED < A3 < A2 < A1 < A0.

Everything else in VERITAS is machinery for maintaining this at scale. The
invariant is *checked at emission* (`check_conservativity`), not assumed — a
certificate whose declared assurance exceeds the meet of its derivation is
rejected by the engine and never reaches a customer.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Iterable, Optional, Sequence


class Assurance(str, Enum):
    """Totally ordered: A0 (strongest) > A1 > A2 > A3 > UNTRUSTED (below lattice)."""

    A0 = "A0"  # Proved — theorem of the declared theory, with a checkable proof object
    A1 = "A1"  # Bounded — sound conservative enclosure
    A2 = "A2"  # Statistical — declared distributions, reported CI. Never upgradable.
    A3 = "A3"  # Attested — agreement with named evidence, not truth
    UNTRUSTED = "UNTRUSTED"  # below the lattice: compilation output, unattested

    @property
    def rank(self) -> int:
        return _ASSURANCE_RANK[self]

    def meet(self, other: "Assurance") -> "Assurance":
        return self if self.rank >= other.rank else other

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Assurance):
            return NotImplemented
        return self.rank > other.rank  # weaker == "less"


_ASSURANCE_RANK: Dict[Assurance, int] = {
    Assurance.A0: 0,
    Assurance.A1: 1,
    Assurance.A2: 2,
    Assurance.A3: 3,
    Assurance.UNTRUSTED: 4,
}

ASSURANCE_MEANING: Dict[Assurance, str] = {
    Assurance.A0: "Proved: a theorem of the declared theory, with an independently checkable proof object.",
    Assurance.A1: "Bounded: a sound conservative enclosure; overlap yields INCONCLUSIVE, never a guess.",
    Assurance.A2: "Statistical: seeded sampling under declared distributions with a reported confidence interval. Never convertible upward.",
    Assurance.A3: "Attested: agreement with the named evidence or attestation — not truth.",
    Assurance.UNTRUSTED: "Below the lattice: output of the compilation plane; carries no guarantee.",
}


def meet_assurance(items: Iterable[Assurance]) -> Assurance:
    """⨅ over the assurance lattice. The empty meet is UNTRUSTED (fail closed)."""
    acc: Optional[Assurance] = None
    for a in items:
        acc = a if acc is None else acc.meet(a)
    return acc if acc is not None else Assurance.UNTRUSTED


class VerdictKind(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    UNVERIFIABLE = "UNVERIFIABLE"
    AMBIGUOUS = "AMBIGUOUS"


class Support(str, Enum):
    """SUPPORTED > UNDERMINED > UNSUPPORTED (ARCHITECTURE §7.2)."""

    SUPPORTED = "SUPPORTED"
    UNDERMINED = "UNDERMINED"
    UNSUPPORTED = "UNSUPPORTED"

    @property
    def rank(self) -> int:
        return _SUPPORT_RANK[self]

    def meet(self, other: "Support") -> "Support":
        return self if self.rank >= other.rank else other


_SUPPORT_RANK: Dict[Support, int] = {
    Support.SUPPORTED: 0,
    Support.UNDERMINED: 1,
    Support.UNSUPPORTED: 2,
}


def meet_support(items: Iterable[Support]) -> Support:
    acc = Support.SUPPORTED
    for s in items:
        acc = acc.meet(s)
    return acc


def support_of_verdict(v: VerdictKind) -> Support:
    """The §7.2 table, verbatim."""
    if v is VerdictKind.PASS:
        return Support.SUPPORTED
    if v is VerdictKind.FAIL:
        return Support.UNSUPPORTED
    return Support.UNDERMINED


@dataclass(frozen=True)
class DerivationStep:
    """One node of a certificate's derivation DAG (ARCHITECTURE §10.1)."""

    stage: str
    detail: str
    assurance: Assurance
    #: Discharge of the semantic-preservation obligation ⟦T(φ)⟧ = ⟦φ⟧ (§4.4):
    #: "by-construction" | "checked" | "not-applicable" | "assurance-lowering"
    preservation: str = "not-applicable"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "stage": self.stage,
            "detail": self.detail,
            "assurance": self.assurance.value,
            "preservation": self.preservation,
        }


class ConservativityViolation(Exception):
    """Raised when a declared assurance exceeds the meet of its derivation.

    This exception is never caught into a degraded verdict: it is a *release-
    blocking defect*, the same class as a sound-checker disagreement (§12).
    """


def check_conservativity(declared: Assurance, derivation: Sequence[DerivationStep]) -> Assurance:
    """Verify (and return) that ``declared == ⨅ derivation``.

    Called unconditionally at certificate emission. This function is the single
    place where the governing invariant becomes executable; if it is removed,
    VERITAS is no longer VERITAS.
    """
    computed = meet_assurance(s.assurance for s in derivation)
    if declared.rank < computed.rank:
        raise ConservativityViolation(
            f"declared assurance {declared.value} is stronger than the meet of the "
            f"derivation ({computed.value}); trust amplification is unrepresentable. "
            f"Weakest step: "
            + max(derivation, key=lambda s: s.assurance.rank).stage
        )
    for s in derivation:
        if s.preservation == "lossy":
            raise ConservativityViolation(
                f"stage {s.stage!r} declared a lossy transformation; §4.4 rejects "
                f"any silent lossy step regardless of assurance, because a lossy "
                f"step breaks ⟦T(φ)⟧ = ⟦φ⟧ and no assurance level restores the lost "
                f"meaning. Re-express the step as an explicit weaker judgment rather "
                f"than a lossy transformation of the original."
            )
    return computed


def trust_boundary(derivation: Sequence[DerivationStep]) -> Optional[int]:
    """Return the index of the first step at which assurance drops — i.e. the
    exact place where trust ends (ARCHITECTURE §1.2: "the trust boundary is
    computable"). ``None`` means assurance never dropped."""
    best = Assurance.A0
    for i, s in enumerate(derivation):
        if s.assurance.rank > best.rank:
            return i
        best = best.meet(s.assurance)
    return None
