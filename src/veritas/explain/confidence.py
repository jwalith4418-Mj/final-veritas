"""
Explainable trust (ARCHITECTURE V4.2 §L5).

Most verification systems output "Verified". VERITAS certificates already carry
their entire derivation DAG, conditions, and frontier — this module turns that
into the answer to the question a reviewer actually asks:

    "What is the weakest assumption this verdict rests on?"

There is deliberately **no scalar confidence score**. A single 0.91 invites
exactly the trust-laundering the assurance lattice exists to prevent (what does
0.91 *mean*? averaged how?). Instead the report is structural:

  * the meet-determining derivation steps — the links that *set* the assurance
    class (removing any other step cannot change the badge; strengthening one
    of these can);
  * every undischarged condition, ordered with environment/distribution first
    (they expire — see lifecycle/temporal.py);
  * the frontier, with superseded entries flagged, because those are the
    dependencies whose change silently converts "proved" into "agreed with
    outdated evidence";
  * the missing set verbatim, when the verdict is UNVERIFIABLE.

Everything here is a pure function of the certificate plus the supersession
set. It adds no trust and removes none; it only makes the existing structure
legible — which is why it lives outside the trusted emission path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import FrozenSet, Tuple

from ..judgment.certificate import Certificate
from ..lattice import Assurance, ASSURANCE_MEANING


@dataclass(frozen=True)
class ConfidenceReport:
    certificate_hash: str
    verdict: str
    assurance: Assurance
    #: (stage, detail) of every derivation step whose class equals the meet
    weakest_links: Tuple[Tuple[str, str], ...]
    #: (type, text) of undischarged conditions, perishable types first
    undischarged: Tuple[Tuple[str, str], ...]
    #: (kind, ref, version, superseded?) for each frontier entry
    frontier: Tuple[Tuple[str, str, str, bool], ...]
    missing: Tuple[str, ...]

    @property
    def weakest_assumption(self) -> str:
        """One-line answer to 'what does this verdict most depend on?'."""
        if self.missing:
            return f"missing evidence: {', '.join(self.missing)}"
        stale = [r for _, r, _, s in self.frontier if s]
        if stale:
            return f"superseded dependency: {', '.join(stale)}"
        if self.weakest_links:
            stage, detail = self.weakest_links[0]
            return f"{stage} at {self.assurance.value}: {detail}"
        return f"assurance {self.assurance.value} with no undischarged residuals"


_PERISHABLE = ("environment", "distribution")


def explain(cert: Certificate, *, superseded: FrozenSet[str] = frozenset()) -> ConfidenceReport:
    meet = cert.assurance
    weakest = tuple(
        (s.stage, s.detail) for s in cert.derivation if s.assurance == meet
    )
    und = sorted(
        ((c.type, c.text) for c in cert.conditions if not c.discharged_by),
        key=lambda tc: (tc[0] not in _PERISHABLE, tc[0], tc[1]),
    )
    frontier = tuple(
        (f.kind, f.ref, f.version, f.ref in superseded) for f in cert.frontier
    )
    return ConfidenceReport(
        certificate_hash=cert.id,
        verdict=cert.verdict.kind.value,
        assurance=meet,
        weakest_links=weakest,
        undischarged=tuple(und),
        frontier=frontier,
        missing=tuple(cert.verdict.missing),
    )


def render_report(r: ConfidenceReport) -> str:
    lines = [
        f"Verdict: {r.verdict} at {r.assurance.value}",
        f"  ({ASSURANCE_MEANING[r.assurance]})",
        f"Weakest assumption: {r.weakest_assumption}",
    ]
    if r.weakest_links:
        lines.append("Meet-determining steps:")
        lines += [f"  - {stage}: {detail}" for stage, detail in r.weakest_links]
    if r.undischarged:
        lines.append("Undischarged conditions (load-bearing):")
        lines += [f"  - [{t}] {txt}" for t, txt in r.undischarged]
    if r.frontier:
        lines.append("Frontier:")
        lines += [
            f"  - {k} {ref}@{ver}" + ("  ** SUPERSEDED **" if s else "")
            for k, ref, ver, s in r.frontier
        ]
    if r.missing:
        lines.append("Missing: " + ", ".join(r.missing))
    return "\n".join(lines)
