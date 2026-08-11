"""
The judgment — the computational primitive (ARCHITECTURE §2) — and Claim IR v2
(ARCHITECTURE §5).

    J = ⟨ Γ ; Δ ; κ ; φ ⟩

Γ  typed, provenance-bearing bindings over the project ontology
Δ  finite set of references to other judgments (assumptions)
κ  the judgment kind
φ  a proposition in CEL-V

Every number has provenance or is MISSING; there is no third state. A binding
without a source is a *type error in the IR*, not a discouraged practice
(§1.1 principle 3). That is enforced here by construction: `Provenance` has no
constructor that admits an unsourced value.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..celv import (
    Context,
    Dimension,
    Prop,
    canonical_prop,
    classify_fragment,
    hash_obj,
    lookup_unit,
    parse_prop,
    render_prop,
    symbols_of,
)
from ..lattice import Assurance, Support, VerdictKind

CLAIM_IR_VERSION = "2.0.0"


class Kind(str, Enum):
    """Judgment kinds — 'verification' decomposed (ARCHITECTURE §2.3).

    The word *verification* is not an emittable value. Each certificate names
    exactly one kind, and each kind guarantees exactly one thing.
    """

    CONSISTENCY = "CONSISTENCY"
    SATISFACTION = "SATISFACTION"
    PLAUSIBILITY = "PLAUSIBILITY"
    COMPLIANCE = "COMPLIANCE"
    DISCHARGE = "DISCHARGE"


KIND_QUESTION: Dict[Kind, str] = {
    Kind.CONSISTENCY: "Are these assertions mutually satisfiable?",
    Kind.SATISFACTION: "Does the artifact state entail the requirement?",
    Kind.PLAUSIBILITY: "Is the assertion consistent with cited models / certified data?",
    Kind.COMPLIANCE: "Does the evidence set discharge the obligations of a named profile?",
    Kind.DISCHARGE: "Does artifact B discharge assumption A of artifact C?",
}


class ProvenanceKind(str, Enum):
    DOC = "DOC"  # a span of a source document
    LIBRARY = "LIBRARY"  # certified constant library entry (versioned, citable)
    ARTIFACT = "ARTIFACT"  # a content-addressed solver output / dataset
    MISSING = "MISSING"  # explicitly absent — a first-class value


@dataclass(frozen=True)
class Provenance:
    """Where a number came from. There is no unsourced constructor."""

    kind: ProvenanceKind
    #: DOC: "doc_hash#L12:C4-C40"; LIBRARY: "id@version"; ARTIFACT: content hash.
    locator: str = ""
    citation: str = ""

    @staticmethod
    def doc(doc_hash: str, span: str) -> "Provenance":
        return Provenance(ProvenanceKind.DOC, f"{doc_hash}#{span}")

    @staticmethod
    def library(entry_id: str, version: str, citation: str) -> "Provenance":
        return Provenance(ProvenanceKind.LIBRARY, f"{entry_id}@{version}", citation)

    @staticmethod
    def artifact(content_hash: str, citation: str = "") -> "Provenance":
        return Provenance(ProvenanceKind.ARTIFACT, content_hash, citation)

    @staticmethod
    def missing(why: str = "") -> "Provenance":
        return Provenance(ProvenanceKind.MISSING, "", why)

    @property
    def assurance_ceiling(self) -> Assurance:
        """A binding can never lift a verdict above the class of its source."""
        if self.kind is ProvenanceKind.MISSING:
            return Assurance.UNTRUSTED
        if self.kind is ProvenanceKind.DOC:
            return Assurance.A3  # agreement with a document, not truth
        if self.kind is ProvenanceKind.LIBRARY:
            return Assurance.A3
        return Assurance.A3

    def as_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind.value, "locator": self.locator, "citation": self.citation}


@dataclass(frozen=True)
class Distribution:
    """A declared distribution family. Undeclared distributions are unrepresentable:
    A2 verdicts are only meaningful *under declared inputs* (§6.1)."""

    family: str  # "uniform" | "normal" | "triangular" | "lognormal"
    params: Tuple[Tuple[str, Fraction], ...]

    @staticmethod
    def of(family: str, **kw: Any) -> "Distribution":
        return Distribution(family, tuple(sorted((k, Fraction(v)) for k, v in kw.items())))

    def as_dict(self) -> Dict[str, Any]:
        return {"family": self.family, "params": {k: [v.numerator, v.denominator] for k, v in self.params}}


@dataclass(frozen=True)
class Binding:
    """A provenance-bearing assignment to an ontology symbol.

    Exactly one of `value` / `interval` / `distribution` is populated, or none
    when the provenance is MISSING.
    """

    symbol: str
    unit: str
    provenance: Provenance
    value: Optional[Fraction] = None
    interval: Optional[Tuple[Fraction, Fraction]] = None
    distribution: Optional[Distribution] = None

    def __post_init__(self) -> None:
        populated = sum(x is not None for x in (self.value, self.interval, self.distribution))
        if self.provenance.kind is ProvenanceKind.MISSING:
            if populated:
                raise ValueError(f"binding {self.symbol}: MISSING provenance cannot carry a value")
        elif populated != 1:
            raise ValueError(
                f"binding {self.symbol}: exactly one of value|interval|distribution required"
            )
        lookup_unit(self.unit)  # unknown unit -> hard error

    @property
    def dimension(self) -> Dimension:
        return lookup_unit(self.unit).dimension

    @property
    def si_value(self) -> Optional[Fraction]:
        if self.value is None:
            return None
        return lookup_unit(self.unit).to_si(self.value)

    @property
    def si_interval(self) -> Optional[Tuple[Fraction, Fraction]]:
        if self.interval is None:
            return None
        u = lookup_unit(self.unit)
        lo, hi = u.to_si(self.interval[0]), u.to_si(self.interval[1])
        return (lo, hi) if lo <= hi else (hi, lo)

    @property
    def is_missing(self) -> bool:
        return self.provenance.kind is ProvenanceKind.MISSING

    def as_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "symbol": self.symbol,
            "unit": self.unit,
            "provenance": self.provenance.as_dict(),
        }
        if self.value is not None:
            d["value"] = [self.value.numerator, self.value.denominator]
        if self.interval is not None:
            d["interval"] = [
                [self.interval[0].numerator, self.interval[0].denominator],
                [self.interval[1].numerator, self.interval[1].denominator],
            ]
        if self.distribution is not None:
            d["distribution"] = self.distribution.as_dict()
        return d


@dataclass(frozen=True)
class Faithfulness:
    """The natural-language bridge, as *data on the object* rather than an
    ambient assumption (ARCHITECTURE §5.1, §6.2, §8).

    `attestation` is the only thing that can discharge the faithfulness
    condition — and only ever at class A3. Nothing discharges it at A0–A2 (§14.1).
    """

    n_versions: int = 0
    agreement: int = 0  # how many of N agreed semantically
    attestation: Optional[str] = None  # "role:signer_id:sig"
    dissent: Tuple[str, ...] = ()

    @property
    def is_compiled(self) -> bool:
        return self.n_versions > 0

    @property
    def assurance_ceiling(self) -> Assurance:
        if not self.is_compiled:
            return Assurance.A0  # authored directly in CEL-V: no NL bridge to cross
        if self.attestation:
            return Assurance.A3
        return Assurance.UNTRUSTED

    def as_dict(self) -> Dict[str, Any]:
        return {
            "n_versions": self.n_versions,
            "agreement": self.agreement,
            "attestation": self.attestation,
            "dissent": list(self.dissent),
        }


@dataclass(frozen=True)
class Judgment:
    """J = ⟨ Γ ; Δ ; κ ; φ ⟩ — see ARCHITECTURE §2.1."""

    kind: Kind
    proposition: Prop
    bindings: Tuple[Binding, ...] = ()
    assumptions: Tuple[str, ...] = ()  # judgment ids (Δ)
    statement: str = ""  # verbatim source span, immutable
    statement_provenance: Optional[Provenance] = None
    faithfulness: Faithfulness = field(default_factory=Faithfulness)
    profile: str = "core"
    label: str = ""

    # -- derived ---------------------------------------------------------

    @property
    def context(self) -> Context:
        return Context({b.symbol: b.dimension for b in self.bindings})

    @property
    def fragment(self) -> str:
        return classify_fragment(self.proposition)

    @property
    def free_symbols(self) -> List[str]:
        return symbols_of(self.proposition)

    @property
    def missing(self) -> List[str]:
        """Symbols with no binding at all, or bound to MISSING provenance."""
        bound = {b.symbol: b for b in self.bindings}
        out = []
        for s in self.free_symbols:
            b = bound.get(s)
            if b is None or b.is_missing:
                out.append(s)
        return out

    @property
    def normative(self) -> Dict[str, Any]:
        """The fields that participate in identity (ARCHITECTURE §5.1)."""
        return {
            "v": CLAIM_IR_VERSION,
            "kind": self.kind.value,
            "proposition": canonical_prop(self.proposition),
            "bindings": [b.as_dict() for b in sorted(self.bindings, key=lambda b: b.symbol)],
            "assumptions": sorted(self.assumptions),
            "profile": self.profile,
        }

    @property
    def id(self) -> str:
        """id(J) = H(C(J)). Implementation-independent (§4.3)."""
        return hash_obj(self.normative)

    def rendered(self) -> str:
        return render_prop(self.proposition)

    def as_dict(self) -> Dict[str, Any]:
        d = dict(self.normative)
        d.update(
            {
                "id": self.id,
                "label": self.label,
                "statement": self.statement,
                "statement_provenance": (
                    self.statement_provenance.as_dict() if self.statement_provenance else None
                ),
                "faithfulness": self.faithfulness.as_dict(),
                "rendered": self.rendered(),
                "fragment": self.fragment,
            }
        )
        return d

    @staticmethod
    def parse(
        kind: Kind | str,
        source: str,
        bindings: Sequence[Binding] = (),
        assumptions: Sequence[str] = (),
        **kw: Any,
    ) -> "Judgment":
        return Judgment(
            kind=Kind(kind),
            proposition=parse_prop(source),
            bindings=tuple(bindings),
            assumptions=tuple(assumptions),
            **kw,
        )


@dataclass(frozen=True)
class Verdict:
    """ARCHITECTURE §7.1 — verdicts defined against the denotation."""

    kind: VerdictKind
    assurance: Assurance
    #: PASS: distance to violation in φ's dominant comparison, SI units.
    margin: Optional[Fraction] = None
    #: FAIL: a counterexample model or an unsat core.
    witness: Optional[Dict[str, Any]] = None
    #: UNVERIFIABLE: the enumerated missing set — a primary product output.
    missing: Tuple[str, ...] = ()
    #: INCONCLUSIVE / UNVERIFIABLE reason code.
    reason: str = ""
    #: A2: reported confidence interval and estimator variance.
    interval: Optional[Tuple[str, str]] = None
    #: A0: an independently checkable proof object.
    proof: Optional[Dict[str, Any]] = None
    checker: str = ""
    checker_version: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.kind.value,
            "assurance": self.assurance.value,
            "margin": None if self.margin is None else str(self.margin),
            "witness": self.witness,
            "missing": list(self.missing),
            "reason": self.reason,
            "interval": list(self.interval) if self.interval else None,
            "proof": self.proof,
            "checker": self.checker,
            "checker_version": self.checker_version,
        }


@dataclass(frozen=True)
class EffectiveVerdict:
    """(local, support) with the pessimistic combination displayed (§7.2).

    A downstream PASS above a failed assumption renders **PASS/UNSUPPORTED** —
    locally valid, globally unusable. That is the correct engineering meaning:
    the calculation is right; its premise is dead.
    """

    local: VerdictKind
    support: Support

    @property
    def display(self) -> str:
        if self.support is Support.SUPPORTED:
            return self.local.value
        return f"{self.local.value}/{self.support.value}"

    @property
    def usable(self) -> bool:
        return self.local is VerdictKind.PASS and self.support is Support.SUPPORTED
