"""
Evidence packs — the artefact a certification authority will actually accept.

The commercial observation behind this module: nobody in a regulated industry
buys "verification". They buy *the removal of a document they currently produce
by hand*. In ISO 26262 that document is the safety case work product; in DO-178C
it is the objective evidence table; in IEC 61508 it is the assessment input; in
the EU AI Act it is the Article 15 accuracy-and-robustness record. Every one of
them is assembled by a senior engineer copying results into a template over
several weeks, and every one of them is *exactly* what a hash-chained ledger of
independently replayable certificates already contains.

The design decision that makes this credible rather than compliance theatre:

> **A pack lists the clauses VERITAS does not address, by name, in the same
> table, with the same prominence.**

Every tool in this category claims full coverage of everything. A pack that
declares `NOT_ADDRESSED` against nine clauses and `EVIDENCE_SUPPLIED` against
four is a document an assessor can use, because it tells them where to look
next. One that claims thirteen is a document an assessor has to audit from
scratch, which is worse than no document.

This is the same invariant as the rest of the system — never report more than
the evidence supports — applied to a sales artefact, which is where it is
hardest to hold and most valuable to have held.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

#: What a clause can be backed by. Ordered strongest first.
EVIDENCE_KINDS = (
    "machine_checked_proof",  # A0 certificate with a replayable proof object
    "sound_over_approximation",  # A1
    "sampled_with_interval",  # A2
    "human_attestation",  # A3
    "process_record",  # ledger entry, coverage metric, run metadata
)


@dataclass(frozen=True)
class Clause:
    """One objective from a standard, and what VERITAS can honestly say about it."""

    ref: str
    title: str
    #: "EVIDENCE_SUPPLIED" | "PARTIAL" | "NOT_ADDRESSED"
    status: str
    evidence_kind: str = ""
    #: How the evidence is produced. Empty when NOT_ADDRESSED.
    mechanism: str = ""
    #: What a reader still has to do themselves. The honest half.
    residual: str = ""

    def as_dict(self) -> Dict[str, str]:
        return {
            "ref": self.ref,
            "title": self.title,
            "status": self.status,
            "evidence_kind": self.evidence_kind,
            "mechanism": self.mechanism,
            "residual": self.residual,
        }


@dataclass(frozen=True)
class Standard:
    key: str
    name: str
    scope: str
    clauses: Tuple[Clause, ...]

    @property
    def supplied(self) -> List[Clause]:
        return [c for c in self.clauses if c.status == "EVIDENCE_SUPPLIED"]

    @property
    def partial(self) -> List[Clause]:
        return [c for c in self.clauses if c.status == "PARTIAL"]

    @property
    def not_addressed(self) -> List[Clause]:
        return [c for c in self.clauses if c.status == "NOT_ADDRESSED"]


_REPLAY = (
    "Every certificate carries a ReplayBundle (checker id + version, policy table hash, "
    "library snapshot, runtime digest, seed). `veritas verify` re-derives the verdict "
    "offline on the assessor's hardware without contacting the vendor."
)
_CORE = (
    "Inconsistency is reported as a minimal unsat core, independently re-checked by a "
    "second code path before emission (see checkers/l2_smt.py::_verify_core)."
)
_LEDGER = (
    "Append-only hash-chained ledger with Merkle inclusion proofs; supersession, void and "
    "override are first-class recorded events rather than deletions."
)

STANDARDS: Dict[str, Standard] = {
    "iso26262": Standard(
        key="iso26262",
        name="ISO 26262-6:2018 (road vehicles — product development at the software level)",
        scope="Requirements-level consistency and traceability evidence only.",
        clauses=(
            Clause(
                "6.4.1", "Software safety requirements are consistent and unambiguous",
                "EVIDENCE_SUPPLIED", "machine_checked_proof",
                "Set-level satisfiability is decided in QF_LRA; contradictions return a minimal "
                "core in English. Ambiguity is a first-class verdict, not a lint warning. " + _CORE,
                "Consistency is proved over the formalisation. Faithfulness of the formalisation "
                "to intent is A3 and requires a named engineer's attestation.",
            ),
            Clause(
                "6.4.2", "Requirements are verifiable",
                "EVIDENCE_SUPPLIED", "process_record",
                "UNVERIFIABLE is emitted with the enumerated missing bindings — the exact list of "
                "measurements that would make the requirement decidable.",
                "A requirement outside the decidable fragment is reported as such, not verified.",
            ),
            Clause(
                "6.4.3", "Bidirectional traceability of requirements",
                "PARTIAL", "process_record",
                "The verification knowledge graph records derivation edges and computes the blast "
                "radius of any change. " + _LEDGER,
                "Traceability to design and test artefacts outside the graph is not supplied.",
            ),
            Clause(
                "8.4.3", "Verification results are reproducible",
                "EVIDENCE_SUPPLIED", "machine_checked_proof", _REPLAY, "",
            ),
            Clause(
                "9.4.2", "Freedom from interference between elements",
                "NOT_ADDRESSED", "", "",
                "Requires timing and memory partitioning analysis. VERITAS does not model "
                "execution.",
            ),
            Clause(
                "10.4.1", "Software unit testing", "NOT_ADDRESSED", "", "",
                "Out of scope: VERITAS verifies claims about artefacts, it does not execute them.",
            ),
            Clause(
                "11.4.1", "Hardware-software interface", "NOT_ADDRESSED", "", "",
                "Requires an HSI specification. Unit-dimension mismatches across an interface ARE "
                "caught (L0), but that is not the clause.",
            ),
        ),
    ),
    "do178c": Standard(
        key="do178c",
        name="DO-178C / ED-12C (airborne software) with DO-333 formal methods supplement",
        scope="Requirements-level objectives where formal analysis is a permitted method.",
        clauses=(
            Clause(
                "A-3.1", "High-level requirements comply with system requirements",
                "PARTIAL", "machine_checked_proof",
                "Entailment between a system-level bound and a derived allocation is decided at "
                "A0 when both are formalised.",
                "Compliance with system requirements not expressed as quantities is not decided.",
            ),
            Clause(
                "A-3.2", "High-level requirements are accurate and consistent",
                "EVIDENCE_SUPPLIED", "machine_checked_proof", _CORE, "",
            ),
            Clause(
                "A-3.7", "High-level requirements are verifiable",
                "EVIDENCE_SUPPLIED", "process_record",
                "UNVERIFIABLE carries the enumerated missing set.", "",
            ),
            Clause(
                "A-5.1", "Source code complies with low-level requirements",
                "NOT_ADDRESSED", "", "",
                "VERITAS does not read source code. This objective is unaffected by its use.",
            ),
            Clause(
                "DO-333 FM.6.2.1", "Formal analysis method is justified and sound",
                "EVIDENCE_SUPPLIED", "machine_checked_proof",
                "Decision procedures are exact-rational (no floating point in the trust path); "
                "eight machine-checked theorems pin the assurance algebra; unsat cores are "
                "re-checked by an independent path.",
                "Soundness argument covers QF_LRA and the unit/dimension system. Claims outside "
                "the fragment are declined, not approximated.",
            ),
            Clause(
                "DO-333 FM.6.2.2", "Formal analysis results are reproducible",
                "EVIDENCE_SUPPLIED", "machine_checked_proof", _REPLAY, "",
            ),
        ),
    ),
    "iec61508": Standard(
        key="iec61508",
        name="IEC 61508-3:2010 (functional safety — software requirements)",
        scope="Requirements specification and verification evidence.",
        clauses=(
            Clause(
                "7.2.2.3", "Software safety requirements specification is clear, precise, "
                "verifiable, testable, maintainable and feasible",
                "EVIDENCE_SUPPLIED", "machine_checked_proof",
                "AMBIGUOUS is emitted when independent formalisers reach different readings — a "
                "measured statement about the sentence rather than a reviewer's opinion.", "",
            ),
            Clause(
                "7.4.2.11", "Software design is verifiable", "PARTIAL", "process_record",
                "Obligation schemas detect required-but-absent judgments (MISSING_OBLIGATION).",
                "Only obligations for which a schema exists are detected.",
            ),
            Clause(
                "7.9.2.1", "Verification is planned and documented", "EVIDENCE_SUPPLIED",
                "process_record", _LEDGER, "",
            ),
            Clause(
                "Annex B Table B.5", "Modelling techniques", "NOT_ADDRESSED", "", "",
                "VERITAS proves properties of models; it does not build or validate them.",
            ),
        ),
    ),
    "euaiact": Standard(
        key="euaiact",
        name="EU AI Act (Reg. 2024/1689) — high-risk system obligations",
        scope="Evidence for AI systems whose outputs enter engineering decisions.",
        clauses=(
            Clause(
                "Art. 12", "Automatic recording of events (logging)",
                "EVIDENCE_SUPPLIED", "process_record",
                _LEDGER + " Model calls are content-addressed and replayable from a cassette, so "
                "the untrusted inputs to a decision are logged alongside the decision.", "",
            ),
            Clause(
                "Art. 13", "Transparency and provision of information to deployers",
                "EVIDENCE_SUPPLIED", "process_record",
                "Every certificate states its assurance class, its undischarged conditions and its "
                "residual risk. The system's declared limits are machine-generated "
                "(`veritas failure-matrix`) rather than marketing copy.", "",
            ),
            Clause(
                "Art. 14", "Human oversight",
                "EVIDENCE_SUPPLIED", "human_attestation",
                "Attestation is role-gated and is the only mechanism that discharges the "
                "faithfulness condition, at A3. No model output can raise an assurance class; "
                "the test suite asserts the absence of a code path that would.", "",
            ),
            Clause(
                "Art. 15", "Accuracy, robustness and cybersecurity",
                "PARTIAL", "sampled_with_interval",
                "ClaimBench reports measured precision/recall on a seeded-fault corpus that "
                "regenerates bit-identically. Adversarial robustness of the formalisation fleet is "
                "measured, not asserted.",
                "Cybersecurity claims are limited to the declared threat model; see "
                "docs/THREAT_MODEL.md.",
            ),
            Clause(
                "Art. 10", "Data and data governance", "NOT_ADDRESSED", "", "",
                "VERITAS trains nothing on customer data. The clause is therefore not addressed "
                "rather than satisfied — a distinction an assessor cares about.",
            ),
        ),
    ),
}


@dataclass
class EvidencePack:
    standard: Standard
    generated_utc: str
    subject: str
    #: Certificates, already rendered to dicts by the caller.
    certificates: Tuple[Dict[str, Any], ...] = ()
    ledger_root: str = ""
    ledger_size: int = 0
    coverage: float = 0.0
    counts: Dict[str, Any] = field(default_factory=dict)
    #: Digest of the model cassette, when the run used the untrusted plane.
    model_cassette_digest: str = ""
    veritas_version: str = ""
    completeness_declaration: str = ""

    @property
    def coverage_line(self) -> str:
        s, p, n = (
            len(self.standard.supplied),
            len(self.standard.partial),
            len(self.standard.not_addressed),
        )
        return f"{s} clause(s) with evidence, {p} partial, {n} not addressed, of {s + p + n} mapped"

    @property
    def content_digest(self) -> str:
        """Content address over the pack's *substance*, excluding `generated_utc`.

        Two packs asserting identical evidence about identical subjects share a
        digest even if generated a week apart. That is what makes "re-derive this
        yourself and compare" a operable instruction rather than an aspiration:
        the assessor compares this field, not the file's bytes.
        """
        body = self.to_json()
        body.pop("generated_utc", None)
        body.pop("content_digest", None)
        canon = json.dumps(body, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(canon.encode()).hexdigest()

    def to_json(self) -> Dict[str, Any]:
        return {
            "pack_version": 1,
            "standard": {"key": self.standard.key, "name": self.standard.name,
                         "scope": self.standard.scope},
            "generated_utc": self.generated_utc,
            "subject": self.subject,
            "veritas_version": self.veritas_version,
            "clauses": [c.as_dict() for c in self.standard.clauses],
            "coverage_summary": self.coverage_line,
            "certificates": list(self.certificates),
            "ledger": {"merkle_root": self.ledger_root, "size": self.ledger_size},
            "requirement_coverage": round(self.coverage, 4),
            "counts": self.counts,
            "model_cassette_digest": self.model_cassette_digest,
            "completeness_declaration": self.completeness_declaration,
        }

    def to_markdown(self) -> str:
        st = self.standard
        out = [
            f"# Evidence pack — {st.name}",
            "",
            f"**Subject:** {self.subject}  ",
            f"**Generated:** {self.generated_utc}  ",
            f"**Content digest:** `{self.content_digest}`  ",
            f"**VERITAS:** {self.veritas_version}  ",
            f"**Ledger root:** `{self.ledger_root or 'n/a'}` ({self.ledger_size} entries)  ",
            f"**Scope of this pack:** {st.scope}",
            "",
            "> This pack states what VERITAS *can* evidence and, with equal prominence, what it",
            "> cannot. Clauses marked `NOT_ADDRESSED` are unaffected by the use of this tool and",
            "> still require their normal evidence. A pack that claimed all of them would be",
            "> less useful to an assessor, not more.",
            "",
            f"**Summary:** {self.coverage_line}.",
            "",
            "| Clause | Objective | Status | Evidence class | Mechanism | Residual |",
            "|---|---|---|---|---|---|",
        ]
        for c in st.clauses:
            out.append(
                f"| `{c.ref}` | {c.title} | **{c.status}** | {c.evidence_kind or '—'} | "
                f"{c.mechanism or '—'} | {c.residual or '—'} |"
            )
        out += [
            "",
            "## Run record",
            "",
            f"* requirement coverage: {self.coverage:.0%}",
        ]
        for k, v in sorted(self.counts.items()):
            out.append(f"* {k}: {v}")
        if self.completeness_declaration:
            out += ["", f"* search completeness: {self.completeness_declaration}"]
        if self.model_cassette_digest:
            out += [
                "",
                "## Untrusted-plane record",
                "",
                f"Model calls used in this run are recorded at `{self.model_cassette_digest}`.",
                "Replaying that cassette reproduces every model output byte-for-byte, and every",
                "verdict is then re-derived locally by decision procedures. No model output was",
                "trusted; all of them are auditable.",
            ]
        out += [
            "",
            "## How to check this pack without trusting us",
            "",
            "```bash",
            "veritas verify certificate.json    # re-derives the verdict offline",
            "veritas ledger verify              # re-walks the hash chain and Merkle root",
            "```",
            "",
            "*Trust is conserved.*",
        ]
        return "\n".join(out)


def resolve_generated_utc(explicit: Optional[str] = None) -> str:
    """Timestamp for a pack, in decreasing order of determinism.

    An evidence pack is a document an assessor is invited to re-derive offline.
    If it embeds `datetime.now()`, two runs over byte-identical inputs produce
    different packs, and "re-derive it yourself" stops being a checkable claim --
    the assessor gets a mismatch they cannot distinguish from tampering.

    So: an explicit caller-supplied stamp wins; otherwise `SOURCE_DATE_EPOCH`
    (the reproducible-builds convention, already understood by every hermetic
    build system) is honoured; and only if neither is present do we fall back to
    wall-clock. `EvidencePack.content_digest` is computed over everything EXCEPT
    this field, so content addressability holds even in the wall-clock case.
    """
    if explicit:
        return explicit
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch:
        try:
            return datetime.fromtimestamp(int(epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (ValueError, OverflowError, OSError):
            pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_pack(
    standard_key: str,
    *,
    subject: str,
    certificates: Sequence[Dict[str, Any]] = (),
    ledger_root: str = "",
    ledger_size: int = 0,
    coverage: float = 0.0,
    counts: Optional[Dict[str, Any]] = None,
    model_cassette_digest: str = "",
    completeness_declaration: str = "",
    generated_utc: Optional[str] = None,
) -> EvidencePack:
    if standard_key not in STANDARDS:
        raise KeyError(
            f"unknown standard {standard_key!r}; known: {', '.join(sorted(STANDARDS))}"
        )
    from .. import __version__

    return EvidencePack(
        standard=STANDARDS[standard_key],
        generated_utc=resolve_generated_utc(generated_utc),
        subject=subject,
        certificates=tuple(certificates),
        ledger_root=ledger_root,
        ledger_size=ledger_size,
        coverage=coverage,
        counts=counts or {},
        model_cassette_digest=model_cassette_digest,
        veritas_version=__version__,
        completeness_declaration=completeness_declaration,
    )
