"""
The Judgment Gate (ARCHITECTURE §19).

The V3 architecture entered *after* a decision was made: an artifact existed, and
VERITAS checked it. That is a real product and it is where revenue starts — but it
is the weaker half of the position, because it makes VERITAS an auditor of the
past rather than a component of the loop.

The gate closes that. It sits between an actor and its effect:

    intent -> candidate action -> Judgment Gate -> [PASS certificate] -> execute
                                        |
                                        +-> [anything else] -> refuse, with the
                                            enumerated reason and the missing set

Nothing speculative is added to do this. The gate is a thin function over
machinery that already exists: judgments (§2), the checker fleet (§6.3), the
verdict lattice (§7), certificates (§10). What changes is *when* it runs.

This is also the productised form of research line §20.3(6) ("verified
generation — constrained decoding against executable judgments, positioning
VERITAS as the pre-emission gate for agentic engineering"). The research line
asks how to make the *generator* obey the gate; the gate itself needs no
research — it needs only the courage to fail closed.

Deliberately **not** claimed: the gate does not explore futures, rank
counterfactuals, or govern. It answers exactly one question — *may this action
execute?* — and answers it with a certificate or a refusal.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Sequence, Tuple

from .engine import Engine
from .judgment.certificate import Certificate
from .judgment.model import Judgment
from .lattice import Assurance, VerdictKind


class GateRefusal(Exception):
    """The gate refused. Carries the enumerated reason — never a bare denial."""

    def __init__(self, message: str, report: Dict[str, Any]) -> None:
        super().__init__(message)
        self.report = report


@dataclass(frozen=True)
class GatePolicy:
    """What an action must satisfy before it may execute.

    `min_assurance` is the interesting dial. A gate that accepts A3 is a gate
    that accepts "the number matches a document". A gate that demands A0 will
    refuse most real actions — which is *information*, not a failure: it tells the
    operator exactly how much of their autonomy is actually justified.
    """

    min_assurance: Assurance = Assurance.A1
    require_supported: bool = True
    #: If True, a compiled (NL-derived) judgment must carry a human attestation.
    require_attestation_for_compiled: bool = True
    allow_inconclusive: bool = False
    name: str = "default"

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "min_assurance": self.min_assurance.value,
            "require_supported": self.require_supported,
            "require_attestation_for_compiled": self.require_attestation_for_compiled,
            "allow_inconclusive": self.allow_inconclusive,
        }


# The presets, and a warning about the dial that looks most important.
#
# `min_assurance` is a far weaker dial than it appears, and the reason is
# Conservativity itself: every judgment whose evidence is a document, a handbook
# or an FEA report meets down to A3, because that is what the evidence is worth.
# A0 and A1 are reachable only by CONSISTENCY judgments and by claims authored
# directly in CEL-V with no evidential bindings. So a policy demanding A1 of real
# engineering claims does not demand rigour — it demands the impossible, refuses
# everything, and gets switched off within a week.
#
# (This is not hypothetical: these presets were originally A0/A1/A3 and were
# calibrated against an earlier bug in `engine.py` that let a proof over a
# handbook constant report A0. Fixing the bug made DEFAULT refuse every real
# claim. The presets, not the fix, were wrong.)
#
# The dials that actually separate the tiers are therefore the *flags*: whether a
# dead premise blocks the action, whether a machine-translated requirement needs a
# human signature, and whether "I don't know" counts as "no".
STRICT = GatePolicy(
    min_assurance=Assurance.A3,
    require_supported=True,
    require_attestation_for_compiled=True,
    allow_inconclusive=False,
    name="strict",
)
#: Every premise must be supported and decided; machine translation need not be
#: individually signed, because requiring a signature per claim on day one is how
#: adoption dies. The N-version agreement evidence stands in its place, and the
#: certificate says so.
DEFAULT = GatePolicy(
    min_assurance=Assurance.A3,
    require_supported=True,
    require_attestation_for_compiled=False,
    allow_inconclusive=False,
    name="default",
)
#: Tolerates uncertainty; never tolerates refutation. "Advisory" means the gate
#: does not demand a human signature, a live premise, or a decision — an
#: INCONCLUSIVE passes. It does not mean a claim proved false may proceed: a
#: policy that permits a refuted precondition is not a lenient gate, it is a
#: broken one, and no dial in this file will produce that behaviour.
ADVISORY = GatePolicy(
    min_assurance=Assurance.UNTRUSTED,
    require_supported=False,
    require_attestation_for_compiled=False,
    allow_inconclusive=True,
    name="advisory",
)


@dataclass
class GateDecision:
    allowed: bool
    certificates: Tuple[Certificate, ...]
    reasons: Tuple[str, ...]
    policy: GatePolicy

    def as_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "policy": self.policy.as_dict(),
            "reasons": list(self.reasons),
            "certificates": [
                {"id": c.id, "verdict": c.verdict.kind.value, "assurance": c.assurance.value,
                 "reading": c.reading()}
                for c in self.certificates
            ],
        }


@dataclass
class JudgmentGate:
    engine: Engine
    policy: GatePolicy = field(default_factory=lambda: DEFAULT)

    def evaluate(self, preconditions: Sequence[Judgment]) -> GateDecision:
        certs: List[Certificate] = []
        reasons: List[str] = []
        for j in preconditions:
            c = self.engine.certify(j)
            certs.append(c)
            reasons.extend(self._faults(c))
        return GateDecision(not reasons, tuple(certs), tuple(reasons), self.policy)

    def _faults(self, c: Certificate) -> List[str]:
        out: List[str] = []
        label = c.judgment.label or c.judgment.id[:14]
        if c.verdict.kind is VerdictKind.FAIL:
            out.append(f"{label}: FAIL — {c.verdict.reason or 'counterexample found'}")
            return out
        if c.verdict.kind is VerdictKind.UNVERIFIABLE:
            miss = ", ".join(c.verdict.missing) or c.verdict.reason
            out.append(f"{label}: UNVERIFIABLE — missing: {miss}")
            return out
        if c.verdict.kind is VerdictKind.AMBIGUOUS:
            out.append(f"{label}: AMBIGUOUS source text — no semantic majority")
            return out
        if c.verdict.kind is VerdictKind.INCONCLUSIVE and not self.policy.allow_inconclusive:
            out.append(f"{label}: INCONCLUSIVE — {c.verdict.reason}")
            return out
        if c.assurance.rank > self.policy.min_assurance.rank:
            out.append(
                f"{label}: assurance {c.assurance.value} is weaker than the gate's "
                f"minimum {self.policy.min_assurance.value}"
            )
        f = c.judgment.faithfulness
        if self.policy.require_attestation_for_compiled and f.is_compiled and not f.attestation:
            out.append(
                f"{label}: compiled from natural language with {f.agreement}/{f.n_versions} "
                f"agreement and no human attestation; the faithfulness condition is "
                f"undischarged and this gate does not execute on undischarged conditions"
            )
        return out

    def guard(
        self,
        preconditions: Sequence[Judgment],
        action: Callable[[], Any],
    ) -> Tuple[Any, GateDecision]:
        """Execute `action` iff the gate allows. Fails closed, loudly.

        The refusal is the product. An agent that is told *"you may not act
        because Beam_42.margin is UNVERIFIABLE: yield_strength has no source"* has
        been given the one thing an autonomous system normally lacks: a reason.
        """
        d = self.evaluate(preconditions)
        if not d.allowed:
            raise GateRefusal(
                "judgment gate refused: " + "; ".join(d.reasons), d.as_dict()
            )
        return action(), d
