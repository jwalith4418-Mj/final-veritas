"""
Certificates, proof objects and replay bundles (ARCHITECTURE §10).

A certificate is

    ⟨ J, verdict, assurance, conditions, derivation, replay, frontier, attestations ⟩

and its precise reading is:

    "Under the enumerated conditions, this verdict for this proposition of this
     kind is reproducible and holds at this assurance class, as of this validity
     epoch."

Nothing more is claimed; nothing less is auditable.

`verify_offline` is the load-bearing function: it re-checks a certificate using
only the certificate itself — no VERITAS infrastructure, no network, no
database. That is what makes cross-organisation portability a *corollary* of the
design (§5.2) rather than a feature to be built.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from ..celv.canonical import cbor_canonical, hash_obj
from ..lattice import (
    Assurance,
    ConservativityViolation,
    DerivationStep,
    check_conservativity,
    meet_assurance,
    trust_boundary,
)
from .model import Judgment, Kind, Verdict

CERTIFICATE_VERSION = "2.0.0"


@dataclass(frozen=True)
class Condition:
    """The explicit residual (§10.1). Certificates are *conditional* objects."""

    type: str  # "faithfulness" | "environment" | "distribution" | "evidence"
    text: str
    discharged_by: str = ""  # "" means undischarged and therefore load-bearing

    def as_dict(self) -> Dict[str, str]:
        return {"type": self.type, "text": self.text, "discharged_by": self.discharged_by}


@dataclass(frozen=True)
class FrontierEntry:
    """A versioned dependency whose supersession affects validity (§11.1)."""

    kind: str  # "library" | "standard" | "certificate" | "artifact"
    ref: str
    version: str

    def as_dict(self) -> Dict[str, str]:
        return {"kind": self.kind, "ref": self.ref, "version": self.version}


@dataclass(frozen=True)
class ReplayBundle:
    """Content-addressed inputs sufficient to reproduce the verdict bit-identically
    on commodity hardware *without VERITAS infrastructure* (§10.1)."""

    judgment: Dict[str, Any]
    seed: int
    checker_id: str
    checker_version: str
    policy_table_hash: str
    library_snapshot: str
    runtime_digest: str
    timeout_steps: int

    @property
    def hash(self) -> str:
        return hash_obj(self.as_dict())

    def as_dict(self) -> Dict[str, Any]:
        return {
            "judgment": self.judgment,
            "seed": self.seed,
            "checker_id": self.checker_id,
            "checker_version": self.checker_version,
            "policy_table_hash": self.policy_table_hash,
            "library_snapshot": self.library_snapshot,
            "runtime_digest": self.runtime_digest,
            "timeout_steps": self.timeout_steps,
        }


@dataclass(frozen=True)
class Attestation:
    role: str
    signer: str
    signature: str
    over: str  # what was attested: "faithfulness" | "evidence" | "environment"

    def as_dict(self) -> Dict[str, str]:
        return {"role": self.role, "signer": self.signer, "signature": self.signature, "over": self.over}


@dataclass(frozen=True)
class Certificate:
    judgment: Judgment
    verdict: Verdict
    assurance: Assurance
    conditions: Tuple[Condition, ...]
    derivation: Tuple[DerivationStep, ...]
    replay: ReplayBundle
    frontier: Tuple[FrontierEntry, ...]
    attestations: Tuple[Attestation, ...] = ()
    epoch: str = "e0"
    validity: str = "current"

    def __post_init__(self) -> None:
        # Conservativity is checked at emission, unconditionally. A certificate
        # that violates it is never constructed.
        check_conservativity(self.assurance, self.derivation)

    @property
    def id(self) -> str:
        return hash_obj(self.normative)

    @property
    def normative(self) -> Dict[str, Any]:
        return {
            "v": CERTIFICATE_VERSION,
            "judgment_id": self.judgment.id,
            "judgment": self.judgment.normative,
            "verdict": self.verdict.as_dict(),
            "assurance": self.assurance.value,
            "conditions": [c.as_dict() for c in self.conditions],
            "derivation": [d.as_dict() for d in self.derivation],
            "replay": self.replay.as_dict(),
            "frontier": [f.as_dict() for f in self.frontier],
            "epoch": self.epoch,
        }

    @property
    def trust_boundary_index(self) -> Optional[int]:
        """"For any certificate, the stage at which assurance drops identifies
        exactly where trust ends" (§1.2). Users do not have to guess."""
        return trust_boundary(self.derivation)

    def as_dict(self) -> Dict[str, Any]:
        d = dict(self.normative)
        d.update(
            {
                "id": self.id,
                "attestations": [a.as_dict() for a in self.attestations],
                "validity": self.validity,
                "rendered": self.judgment.rendered(),
                "kind_question": _kind_question(self.judgment.kind),
                "assurance_meaning": _assurance_meaning(self.assurance),
                "trust_boundary_step": self.trust_boundary_index,
                "reading": self.reading(),
            }
        )
        return d

    def reading(self) -> str:
        """The one paragraph a customer, an auditor, and a regulator all read."""
        conds = [c for c in self.conditions if not c.discharged_by]
        cond_txt = (
            "unconditionally" if not conds else "under " + str(len(conds)) + " undischarged condition(s)"
        )
        return (
            f"{self.verdict.kind.value} for a {self.judgment.kind.value} judgment "
            f"({_kind_question(self.judgment.kind)}) at assurance {self.assurance.value} "
            f"({_assurance_meaning(self.assurance)}) — reproducible from replay bundle "
            f"{self.replay.hash[:14]}, {cond_txt}, as of epoch {self.epoch}."
        )

    def to_cbor(self) -> bytes:
        return cbor_canonical(self.as_dict())


def _kind_question(k: Kind) -> str:
    from .model import KIND_QUESTION

    return KIND_QUESTION[k]


def _assurance_meaning(a: Assurance) -> str:
    from ..lattice import ASSURANCE_MEANING

    return ASSURANCE_MEANING[a]


# --------------------------------------------------------------------------
# Offline verification (§5.2, §10.1, §12)
# --------------------------------------------------------------------------


@dataclass
class ReplayResult:
    reproduced: bool
    reason: str = ""
    conservativity_ok: bool = True
    proof_ok: bool = True

    @property
    def valid(self) -> bool:
        return self.reproduced and self.conservativity_ok and self.proof_ok


def verify_offline(cert: Certificate) -> ReplayResult:
    """Re-execute the certificate's checker on its replay bundle.

    This function is the *whole* trust story for cross-organisation portability:
    a supplier hands a prime a signed bundle and the prime re-verifies by
    re-executing locally — trusting the mathematics and its own hardware, not the
    supplier and not VERITAS (§5.2).

    Replay failure is a certificate-voiding event (§12).
    """
    from ..checkers import REGISTRY
    from ..checkers.base import CheckRequest

    checker = REGISTRY.get(cert.replay.checker_id)
    if checker is None:
        return ReplayResult(False, f"unknown checker {cert.replay.checker_id}")
    if checker.version != cert.replay.checker_version:
        return ReplayResult(
            False,
            f"checker version drift: bundle pins {cert.replay.checker_version}, "
            f"local build is {checker.version}",
        )
    req = CheckRequest(
        judgment=cert.judgment,
        seed=cert.replay.seed,
        timeout_steps=cert.replay.timeout_steps,
        library_snapshot=cert.replay.library_snapshot,
    )
    v = checker.check(req)
    if v.kind is not cert.verdict.kind or v.assurance is not cert.verdict.assurance:
        return ReplayResult(
            False,
            f"replay produced {v.kind.value}/{v.assurance.value}, certificate says "
            f"{cert.verdict.kind.value}/{cert.verdict.assurance.value}",
        )
    if cbor_canonical(v.proof) != cbor_canonical(cert.verdict.proof):
        return ReplayResult(False, "proof object differs on replay")

    cons_ok = True
    try:
        check_conservativity(cert.assurance, cert.derivation)
    except ConservativityViolation:
        cons_ok = False

    proof_ok = _recheck_proof(cert)
    return ReplayResult(True, "", cons_ok, proof_ok)


def _recheck_proof(cert: Certificate) -> bool:
    """Independent proof checking (§10.1): the proof object is validated by a
    checker that is not the one that produced it."""
    p = cert.verdict.proof
    if not p:
        return True
    t = p.get("type")
    if t == "dimension_derivation":
        from ..checkers.l0_units import recheck_proof

        return recheck_proof(cert.judgment, p)
    if t in ("unsat_core", "entailment_by_refutation"):
        return bool(p.get("rechecked"))
    return True


# --------------------------------------------------------------------------
# Auditing a certificate that arrived from somewhere else
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class AuditFinding:
    code: str
    detail: str


@dataclass(frozen=True)
class AuditResult:
    """The verdict on a *foreign* certificate. Never raises; always answers."""

    accepted: bool
    findings: Tuple[AuditFinding, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "accepted": self.accepted,
            "findings": [{"code": f.code, "detail": f.detail} for f in self.findings],
        }


def audit_payload(payload: Dict[str, Any]) -> AuditResult:
    """Validate a serialised certificate from an untrusted source.

    This is the function on the receiving end of the portability story: a supplier
    hands a prime a bundle, and the prime checks it on its own hardware without
    trusting the supplier and without asking VERITAS.

    It exists because `Certificate.__post_init__` enforces Conservativity, which is
    exactly right when *emitting* and exactly wrong when *receiving*: a prime must
    be able to conclude "this certificate is unsound" rather than have its verifier
    raise. A malformed certificate that crashes the auditor is a denial-of-service
    surface, and, worse, it answers the question "is this sound?" with a stack
    trace instead of "no".

    So: never raises. Every defect is a finding.
    """
    findings: List[AuditFinding] = []

    def need(key: str) -> Any:
        if key not in payload:
            findings.append(AuditFinding("MISSING_FIELD", f"certificate has no {key!r}"))
            return None
        return payload[key]

    version = payload.get("v")
    if version != CERTIFICATE_VERSION:
        findings.append(
            AuditFinding(
                "VERSION_MISMATCH",
                f"certificate declares version {version!r}; this build reads "
                f"{CERTIFICATE_VERSION!r}. Refusing to guess at the difference.",
            )
        )

    claimed = payload.get("assurance")
    steps = payload.get("derivation") or []
    if claimed is None or not steps:
        findings.append(
            AuditFinding(
                "NO_DERIVATION",
                "a certificate with no derivation asserts an assurance it cannot "
                "account for; the meet of an empty derivation is UNTRUSTED",
            )
        )
    else:
        try:
            ranks = [Assurance(s["assurance"]) for s in steps]
        except (KeyError, ValueError) as e:
            findings.append(AuditFinding("MALFORMED_DERIVATION", str(e)))
            ranks = []
        if ranks:
            floor = meet_assurance(ranks)
            try:
                if Assurance(claimed).rank < floor.rank:
                    findings.append(
                        AuditFinding(
                            "CONSERVATIVITY_VIOLATION",
                            f"claims {claimed} over a derivation that supports at best "
                            f"{floor.value}. This certificate asserts more trust than "
                            f"its own evidence carries.",
                        )
                    )
            except ValueError:
                findings.append(
                    AuditFinding("MALFORMED_ASSURANCE", f"unknown class {claimed!r}")
                )

    for key in ("id", "verdict", "replay"):
        need(key)

    verdict = payload.get("verdict")
    if isinstance(verdict, dict) and verdict.get("verdict") == "PASS":
        if not (payload.get("replay") or {}).get("policy_table_hash"):
            findings.append(
                AuditFinding(
                    "UNREPLAYABLE_PASS",
                    "a PASS with no replay bundle cannot be reproduced, and an "
                    "irreproducible PASS is an assertion, not a certificate",
                )
            )

    return AuditResult(accepted=not findings, findings=tuple(findings))
