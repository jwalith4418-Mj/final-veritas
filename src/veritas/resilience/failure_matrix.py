"""
The failure matrix (ARCHITECTURE V4.2 §L3).

"How does the system fail?" is answered here as *data*, not prose: one row per
(subsystem, failure mode), each with a detection mechanism that names an actual
artifact in the codebase, a recovery strategy, the operational state the failure
maps to, and the user-visible impact. `docs/FAILURE_MATRIX.md` is *generated*
from this table (`tools/gen_failure_matrix.py`), so the document cannot drift
from the code — the same discipline the architecture doc applies to theorems.

Two design rules:

  * Every recovery strategy must terminate in a state from
    `resilience.state.OperationalState` — no free-text "degraded" hand-waving.
  * Every detection mechanism must be *checkable*: a named exception, a named
    verifier function, or a named test. A failure the system cannot detect is
    listed too, with detection "NONE (declared residual)" — an honest residual
    beats an imagined detector.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple

from .state import OperationalState


@dataclass(frozen=True)
class FailureMode:
    subsystem: str
    mode: str
    detection: str
    recovery: str
    degraded_state: OperationalState
    impact: str


FAILURE_MATRIX: Tuple[FailureMode, ...] = (
    FailureMode(
        "checker (L0–L5)",  # noqa: RUF001 - en-dash is an intentional range label, not a compared value
        "crash / timeout mid-check",
        "checkers are pure functions; a raised exception or exhausted timeout_steps is the detection",
        "verdict INCONCLUSIVE with reason code; planner falls through to next admissible checker in the plan",
        OperationalState.CURRENT,
        "weaker-or-equal assurance on that judgment; never a silently wrong verdict",
    ),
    FailureMode(
        "checker (L2 SMT)",
        "solver returns 'unknown'",
        "SoundnessIncident / INCONCLUSIVE reason code in checkers/l2_smt.py",
        "fall through per plan; L1 interval enclosure or L3 Monte Carlo bound the answer at lower assurance",
        OperationalState.CURRENT,
        "A0 unattainable for that proposition; certificate says so explicitly",
    ),
    FailureMode(
        "checker fleet",
        "two independent checkers disagree on the same judgment",
        "resilience/differential.py::differential_check raises DifferentialIncident",
        "release-blocking: quarantine both checker versions, replay bundle attached to incident",
        OperationalState.QUORUM_INCOMPLETE,
        "affected certificates flagged; no new certificates from either checker until resolved",
    ),
    FailureMode(
        "engine",
        "declared assurance exceeds derivation meet",
        "lattice.check_conservativity raises ConservativityViolation at emission",
        "certificate is never constructed; defect is release-blocking",
        OperationalState.REVOKED,
        "none to customers — the invariant is checked before anything leaves",
    ),
    FailureMode(
        "ledger",
        "storage corruption / truncation",
        "judgment/ledger.py::verify_chain raises LedgerCorruption",
        "restore from last externally anchored checkpoint; certificates remain offline-verifiable up to that root",
        OperationalState.CONDITIONALLY_TRUSTED,
        "history after last anchor unverifiable via this ledger copy; certificates themselves unaffected",
    ),
    FailureMode(
        "ledger anchor",
        "external transparency log unavailable",
        "anchor publish fails (operational alert)",
        "queue anchors; widen the rewrite-vulnerability window bound reported in audits",
        OperationalState.REPLAY_PENDING,
        "inclusion proofs delayed; emission continues",
    ),
    FailureMode(
        "replay",
        "runtime digest mismatch on replay host",
        "engine RUNTIME_DIGEST comparison in the replay bundle",
        "reported difference, not silent acceptance; rerun on matching runtime",
        OperationalState.REPLAY_PENDING,
        "bit-identical replay deferred; verdict unchanged",
    ),
    FailureMode(
        "frontier",
        "library/standard/upstream certificate superseded",
        "graph/vkg.py::supersede + dirty_set; lifecycle/temporal.py caps assurance at A3",
        "counterfactual engine orders revalidation; scheduler prioritises by risk-adjusted trust gain",
        OperationalState.CONDITIONALLY_TRUSTED,
        "effective assurance capped at A3 until recheck completes",
    ),
    FailureMode(
        "certificates",
        "shelf life exceeded (statistical / attested claims)",
        "lifecycle/temporal.py::effective_state (age vs DecayPolicy)",
        "STALE within grace → scheduled recheck; past grace → EVIDENCE_EXPIRED",
        OperationalState.STALE,
        "consumers see effective assurance, not the emission-time badge",
    ),
    FailureMode(
        "compile plane",
        "formalizer cannot read a sentence",
        "coverage metric; sentence enters the unread set",
        "learning/distill.py motif loop proposes corpus patterns offline; human attestation gates adoption",
        OperationalState.CURRENT,
        "UNVERIFIABLE with enumerated missing set — a product output, not an error",
    ),
    FailureMode(
        "clock",
        "caller supplies wrong age_days",
        "NONE (declared residual) — the lifecycle plane is deterministic and trusts its time input",
        "pair deployments with an attested time source; residual is listed in THREAT_MODEL.md",
        OperationalState.CURRENT,
        "decay computed against wrong instant; bounded by anchor cadence in disputes",
    ),
    FailureMode(
        "signing",
        "attestation key compromised",
        "NONE at emission (declared residual); revocation arrives via supersession events",
        "supersede all certificates attested by the key; counterfactual engine computes blast radius",
        OperationalState.REVOKED,
        "blast radius enumerable in one query; ledger prevents silent history rewrite",
    ),
)


def render_failure_matrix() -> str:
    """Render the matrix as the markdown table used by docs/FAILURE_MATRIX.md."""
    lines = [
        "# VERITAS Failure Matrix",
        "",
        "Generated from `veritas.resilience.failure_matrix.FAILURE_MATRIX` — do not edit by hand.",
        "",
        "| Subsystem | Failure mode | Detection | Recovery | Degraded state | User-visible impact |",
        "|---|---|---|---|---|---|",
    ]
    for f in FAILURE_MATRIX:
        lines.append(
            f"| {f.subsystem} | {f.mode} | {f.detection} | {f.recovery} | `{f.degraded_state.value}` | {f.impact} |"
        )
    lines.append("")
    return "\n".join(lines)
