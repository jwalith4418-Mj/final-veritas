"""
The compilation plane — untrusted, measured, fault-contained (ARCHITECTURE §8).

Position in the trust model: **below the assurance lattice.** Nothing in the
deterministic plane assumes compilation is correct. Outputs acquire standing only
through (a) semantic agreement evidence and (b) optional human attestation.

N-version formalisation with **semantic** comparison (§8.2):
  * N ≥ 3 heterogeneous formalisers — correlated training produces correlated
    errors, so heterogeneity is a requirement, not a preference;
  * candidates are canonicalised and compared semantically (SMT equivalence in
    decidable fragments, canonical-form equality outside them) — "the models
    agree" means *semantic* agreement, never string match;
  * no semantic majority → AMBIGUOUS with every candidate displayed. Ambiguity in
    the source is a finding — frequently the most valuable one;
  * **binding resolution is schema-enforced**: inventing a binding is
    unrepresentable in the IR (`Provenance` has no unsourced constructor).

Model independence as policy (§8.4) is enforced by `VendorQuota`, not documented.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Protocol, Sequence, Tuple

from ..celv import Prop, prop_id, render_prop
from ..celv.ast import And, Not
from ..judgment.model import Binding, Faithfulness, Judgment, Kind
from ..lattice import Assurance


@dataclass(frozen=True)
class Candidate:
    """One formaliser's proposal. Carries no standing on its own."""

    formalizer_id: str
    vendor: str
    proposition: Optional[Prop]
    bindings: Tuple[Binding, ...] = ()
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.proposition is not None and not self.error


class Formalizer(Protocol):
    id: str
    vendor: str

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate: ...


class VendorQuotaViolation(Exception):
    """§8.4: no vendor above 40% of traffic. Enforced, not documented."""


@dataclass
class VendorQuota:
    max_share: float = 0.40
    counts: Counter = field(default_factory=Counter)

    def record(self, vendor: str) -> None:
        self.counts[vendor] += 1

    def check(self) -> None:
        total = sum(self.counts.values())
        if total < 20:
            return  # not enough traffic for the share to be meaningful
        for v, c in self.counts.items():
            if c / total > self.max_share:
                raise VendorQuotaViolation(
                    f"vendor {v!r} holds {c / total:.0%} of formalisation traffic, above the "
                    f"{self.max_share:.0%} policy ceiling (ARCHITECTURE §8.4)"
                )


# --------------------------------------------------------------------------
# Semantic comparison (§4.4 machinery, used by §8.2)
# --------------------------------------------------------------------------


def semantically_equal(a: Prop, b: Prop, ctx_bindings: Sequence[Binding] = ()) -> Tuple[bool, str]:
    """Decide equivalence. Returns (equal, method).

    Inside decidable fragments: an SMT-style validity check of ``a ↔ b``, i.e.
    both ``a ∧ ¬b`` and ``b ∧ ¬a`` are UNSAT — class A0, with a proof object
    available. Outside them: canonical-form equality — **sound but incomplete**,
    and labelled as such.
    """
    if prop_id(a) == prop_id(b):
        return True, "canonical_equality"
    from ..celv.canonical import classify_fragment
    from ..celv.encode import OutOfFragment, encode_clause, to_dnf
    from ..celv.lra import ResourceExceeded, is_satisfiable

    if classify_fragment(a) != "QF_LRA" or classify_fragment(b) != "QF_LRA":
        return False, "canonical_inequality_incomplete"
    for x, y in ((a, b), (b, a)):
        target = And((x, Not(y)))
        try:
            for clause in to_dnf(target):
                r = is_satisfiable(encode_clause(clause).rows)
                if r.sat:
                    return False, "smt_countermodel"
        except (OutOfFragment, ResourceExceeded):
            return False, "canonical_inequality_incomplete"
    return True, "smt_equivalence"


# --------------------------------------------------------------------------
# N-version compiler
# --------------------------------------------------------------------------


@dataclass
class CompileResult:
    judgment: Optional[Judgment]
    faithfulness: Faithfulness
    #: True only when the fleet produced *two or more distinct readings*. This is a
    #: finding about the sentence: it means more than one thing.
    ambiguous: bool
    candidates: Tuple[Candidate, ...]
    method: str = ""
    #: Human-readable display of every candidate when AMBIGUOUS — the finding.
    display: Tuple[str, ...] = ()

    @property
    def assurance_ceiling(self) -> Assurance:
        return self.faithfulness.assurance_ceiling


class NVersionCompiler:
    def __init__(
        self,
        formalizers: Sequence[Formalizer],
        quota: Optional[VendorQuota] = None,
        min_n: int = 3,
    ) -> None:
        vendors = {f.vendor for f in formalizers}
        if len(formalizers) < min_n:
            raise ValueError(
                f"N-version formalisation requires N >= {min_n}; got {len(formalizers)}"
            )
        if len(vendors) < 2:
            raise ValueError(
                "heterogeneity is a requirement, not a preference: correlated training "
                "produces correlated errors (ARCHITECTURE §8.2). Use formalisers from "
                "at least two distinct vendors/architectures."
            )
        self.formalizers = list(formalizers)
        self.quota = quota or VendorQuota()

    def compile(
        self,
        statement: str,
        kind: Kind,
        hints: Optional[Dict[str, str]] = None,
        assumptions: Sequence[str] = (),
        statement_provenance=None,
        label: str = "",
    ) -> CompileResult:
        hints = hints or {}
        cands: List[Candidate] = []
        for f in self.formalizers:
            c = f.formalize(statement, hints)
            self.quota.record(f.vendor)
            cands.append(c)
        self.quota.check()

        good = [c for c in cands if c.ok]
        if not good:
            # Zero readings is not two readings. AMBIGUOUS is a finding about the
            # *sentence* — it means more than one thing — and requires at least two
            # distinct propositions to exist. When every member of the fleet fails,
            # the honest statement is "we could not read this", which blames our
            # coverage, not the engineer's writing. Reporting fleet failure as
            # ambiguity is defect §24.10 wearing one more costume, and it is the
            # precise mechanism by which a CI bot gets muted: annotate every prose
            # sentence in a document as AMBIGUOUS and the one true contradiction it
            # found drowns with the noise. (Defect #12; pinned by
            # tests/test_bench.py::test_prose_is_not_billed_as_ambiguity.)
            return CompileResult(
                None,
                Faithfulness(n_versions=len(cands), agreement=0),
                ambiguous=False,
                candidates=tuple(cands),
                method="all_failed",
                display=tuple(c.error or "<no proposition>" for c in cands),
            )

        # Group semantically.
        groups: List[List[Candidate]] = []
        methods: List[str] = []
        for c in good:
            placed = False
            for gi, g in enumerate(groups):
                assert c.proposition is not None and g[0].proposition is not None
                eq, m = semantically_equal(c.proposition, g[0].proposition)
                if eq:
                    g.append(c)
                    methods[gi] = m
                    placed = True
                    break
            if not placed:
                groups.append([c])
                methods.append("singleton")

        groups_sorted = sorted(
            range(len(groups)), key=lambda i: (-len(groups[i]), groups[i][0].formalizer_id)
        )
        top = groups[groups_sorted[0]]
        agreement = len(top)
        n = len(cands)

        # Semantic majority required. A tie is not a majority: fail closed.
        majority = agreement * 2 > n
        tie = len(groups) > 1 and len(groups[groups_sorted[1]]) == agreement
        if not majority or tie:
            # Two different reasons to emit no judgment, and they blame different
            # people. If the fleet produced two or more distinct readings, the
            # *sentence* means more than one thing: that is AMBIGUOUS, and it is a
            # finding about the requirement. If it produced one reading that too few
            # members could reach, the sentence may be perfectly clear and *our
            # fleet* is too weak to read it: that is not the engineer's defect, and
            # calling it ambiguity charges them for our coverage gap.
            #
            # Same error family as every defect in §24 — claiming more than the
            # evidence supports, this time about whose fault it is.
            distinct = len([g for g in groups if g[0].proposition is not None])
            return CompileResult(
                None,
                Faithfulness(
                    n_versions=n,
                    agreement=agreement,
                    dissent=tuple(sorted({c.formalizer_id for g in groups[1:] for c in g})),
                ),
                ambiguous=distinct > 1,
                candidates=tuple(cands),
                method="no_semantic_majority" if distinct > 1 else "insufficient_agreement",
                display=tuple(
                    render_prop(g[0].proposition)  # type: ignore[arg-type]
                    for g in groups
                    if g[0].proposition is not None
                ),
            )

        winner = top[0]
        assert winner.proposition is not None
        dissent = tuple(
            sorted({c.formalizer_id for g in groups for c in g if g is not top})
        )
        j = Judgment(
            kind=kind,
            proposition=winner.proposition,
            bindings=winner.bindings,
            assumptions=tuple(assumptions),
            statement=statement,
            statement_provenance=statement_provenance,
            faithfulness=Faithfulness(n_versions=n, agreement=agreement, dissent=dissent),
            label=label,
        )
        return CompileResult(
            j,
            j.faithfulness,
            ambiguous=False,
            candidates=tuple(cands),
            method=methods[groups_sorted[0]] if methods else "unanimous",
        )


def attest(j: Judgment, role: str, signer: str, signature: str) -> Judgment:
    """Discharge the faithfulness condition — at class **A3**, for that judgment.

    Nothing discharges it at A0–A2, ever (§6.2, §14.1). This function is
    therefore the *only* door out of the compilation plane, and it opens exactly
    one class wide.
    """
    from dataclasses import replace

    if role not in ATTESTATION_ROLES:
        raise ValueError(
            f"role {role!r} is not a gated attestation role; attestation is role-gated "
            f"(ARCHITECTURE §6.2). Known roles: {sorted(ATTESTATION_ROLES)}"
        )
    f = replace(j.faithfulness, attestation=f"{role}:{signer}:{signature}")
    return replace(j, faithfulness=f)


ATTESTATION_ROLES = {
    "responsible_engineer",
    "design_authority",
    "quality_assurance",
    "chief_engineer",
    "supplier_authorised_signatory",
}
