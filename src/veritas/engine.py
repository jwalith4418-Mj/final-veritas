"""
The verification engine (ARCHITECTURE §10, §11.2, §13.2).

Verification is a **pure, content-addressed function**:

    verdict = F( C(J), bindings, checker_id, checker_version, policy_table_hash, seed )

Purity gives memoisation; content addressing gives cache keys; the dependency DAG
gives invalidation. This is the Bazel/Nix build-system discipline applied to
proofs.

The engine is also where the Conservativity invariant becomes executable: every
certificate's assurance is *computed* as the meet over its derivation DAG and
checked at emission. A certificate that violates the invariant is never
constructed — `ConservativityViolation` propagates out rather than degrading into
a weaker verdict.

Where bindings enter the meet (a precision the V3 text left implicit):

  * **Hypothetical use** (CONSISTENCY, SATISFACTION). The verdict is *entailment
    under Γ* — a theorem regardless of whether Γ is true. The binding's
    provenance is therefore a **condition**, not a derivation step.
  * **Evidential use** (PLAUSIBILITY, DISCHARGE). The verdict asserts agreement
    *with* the binding's source, so the source's class enters the meet.
  * **MISSING provenance** is neither: it yields UNVERIFIABLE with the missing
    set enumerated. There is no third state.
"""

from __future__ import annotations

import platform
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from .celv.canonical import hash_obj
from .checkers import REGISTRY
from .checkers.base import CheckRequest
from .checkers.l2_smt import SoundnessIncident
from .checkers.l4_library import DEFAULT_LIBRARY, CertifiedLibrary
from .compile.plane import CompileResult
from .graph.vkg import VKG
from .judgment.certificate import (
    Attestation,
    Certificate,
    Condition,
    FrontierEntry,
    ReplayBundle,
)
from .judgment.ledger import Ledger
from .judgment.model import Judgment, Kind, ProvenanceKind, Verdict
from .lattice import (
    Assurance,
    DerivationStep,
    VerdictKind,
    meet_assurance,
)
from .planner import DEFAULT_POLICY, PolicyTable, plan as make_plan
from .telemetry import (
    SolverState,
    global_certificate_feed,
    global_latency_monitor,
    global_solver_ticker,
)

#: Pinned so replay compares like with like. A digest mismatch is a *reported*
#: difference, not a silent one (§12).
RUNTIME_DIGEST = hash_obj(
    {
        "impl": platform.python_implementation(),
        "lang": "python",
        "major_minor": f"{sys.version_info.major}.{sys.version_info.minor}",
        "engine": "veritas.engine@1.0.0",
    }
)

#: The only judgment kind whose bindings are *hypotheses* rather than *evidence*.
#:
#: CONSISTENCY asks "can these propositions all be true at once?" — a question
#: about the propositions themselves. Its bindings are part of the system being
#: tested, not testimony about the world, so an UNSAT result is a theorem and the
#: provenance of the numbers is irrelevant to it.
#:
#: Every other kind asserts something about a real artifact *using* its bindings
#: as evidence, so the meet must include their provenance ceilings. Treating
#: SATISFACTION as hypothetical and putting the provenance in a footnote labelled
#: "conditions" was a real bug in this file: it emitted "PASS at A0" — the badge
#: meaning *proved* — for "Beam 42 meets a 1.5 factor of safety", on the strength
#: of a handbook constant and a number scraped out of an FEA report. That is
#: precisely the trust-laundering this system exists to prevent, dressed in this
#: system's own vocabulary. Conservativity is not a footnote.
HYPOTHETICAL_KINDS = (Kind.CONSISTENCY,)


@dataclass
class CacheStats:
    hits: int = 0
    misses: int = 0

    @property
    def ratio(self) -> float:
        t = self.hits + self.misses
        return self.hits / t if t else 0.0


@dataclass
class Engine:
    policy: PolicyTable = field(default_factory=lambda: DEFAULT_POLICY)
    library: CertifiedLibrary = field(default_factory=lambda: DEFAULT_LIBRARY)
    ledger: Ledger = field(default_factory=Ledger)
    epoch: str = "e0"
    seed: int = 0
    budget: int = 10_000
    timeout_steps: int = 20_000
    _cache: Dict[str, Verdict] = field(default_factory=dict)
    stats: CacheStats = field(default_factory=CacheStats)
    #: Publish per-check timings and a certificate feed to the process-global
    #: telemetry singletons. **Off by default, and that is a product decision.**
    #:
    #: The customer-facing measurement is `veritas ci --metrics`, which is
    #: computed in `adapters/ci.py` and does not read this plane at all. What
    #: this flag drives is the live dashboard — a surface no buyer has asked
    #: for, which was costing every `certify()` call a lock, a percentile
    #: sample and (before it was made lazy) a full Merkle recomputation. Profiled
    #: at 23% of certification and rising with uptime, in the one code path
    #: that has to be fast in a pull request.
    #:
    #: So the engine no longer pays for the demo. The demo opts in.
    telemetry: bool = False

    # -- the pure function -----------------------------------------------

    def cache_key(self, j: Judgment, checker_id: str) -> str:
        c = REGISTRY[checker_id]
        return hash_obj(
            {
                "judgment": j.normative,
                "checker_id": checker_id,
                "checker_version": c.version,
                "policy_table_hash": self.policy.hash,
                "library_snapshot": self.library.snapshot,
                "seed": self.seed,
                "timeout": self.timeout_steps,
            }
        )

    def run_checker(self, j: Judgment, checker_id: str) -> Verdict:
        key = self.cache_key(j, checker_id)
        hit = self._cache.get(key)
        if hit is not None:
            self.stats.hits += 1
            if self.telemetry:
                global_latency_monitor.record_cache_access(True)
            return hit
        self.stats.misses += 1
        if self.telemetry:
            global_latency_monitor.record_cache_access(False)
        checker = REGISTRY[checker_id]
        req = CheckRequest(
            judgment=j,
            seed=self.seed,
            timeout_steps=self.timeout_steps,
            library_snapshot=self.library.snapshot,
        )
        cat_name = f"{checker_id.lower().replace('.', '_')}_us"
        t0 = time.perf_counter_ns()
        v = checker.check(req)
        t1 = time.perf_counter_ns()
        lat_us = (t1 - t0) / 1000.0
        if not self.telemetry:
            self._cache[key] = v
            return v
        global_latency_monitor.record_us(cat_name, lat_us)

        st = (
            SolverState.SOLVED_SAT
            if v.kind == VerdictKind.PASS
            else (SolverState.SOLVED_UNSAT if v.kind == VerdictKind.FAIL else SolverState.CHECKING_SAT)
        )
        # NOTE: the core lives under the "cores" key; `"unsat_core"` is the *value*
        # of witness["type"], not a key. A line here read `witness.get("unsat_core")`
        # and so computed 0 unconditionally, then discarded it — the tick was
        # already reading the right key below, so nothing shipped wrong, but a
        # plausible-looking dead computation of a reported number is precisely the
        # thing this codebase does not leave lying around.
        global_solver_ticker.emit_tick(
            solver_id=checker_id,
            checker_level=checker_id.split(".")[0] if "." in checker_id else checker_id,
            solver_name=checker.__class__.__name__,
            proposition_expr=str(j.proposition),
            state=st,
            step_number=1,
            step_latency_us=lat_us,
            clauses_evaluated=len((v.witness or {}).get("cores", [])) if (v.witness or {}).get("cores") else 1,
            unsat_core_size=len((v.witness or {}).get("cores", [])),
            log_line=f"[{checker_id}] executed check: verdict={v.kind.value} in {lat_us:.1f}us",
        )
        self._cache[key] = v
        return v

    # -- certification ----------------------------------------------------

    def certify(
        self,
        j: Judgment,
        attestations: Sequence[Attestation] = (),
        record: bool = True,
    ) -> Certificate:
        """Run the plan, build the derivation, check Conservativity, emit."""
        p = make_plan(j, budget=self.budget, table=self.policy)
        derivation: List[DerivationStep] = [
            DerivationStep(
                "canonicalisation",
                f"C(J) = {j.id[:14]}; fragment {j.fragment}",
                Assurance.A0,
                "by-construction",
            ),
            DerivationStep(
                "planning",
                f"policy {self.policy.hash[:14]} -> {'>'.join(p.sequence)}",
                Assurance.A0,
                "not-applicable",
            ),
        ]
        conditions = self._conditions(j)
        results: List[Tuple[str, Verdict]] = []
        for cid in p.sequence:
            checker = REGISTRY[cid]
            if not checker.admits(j):
                derivation.append(
                    DerivationStep(cid, "not admitted for this kind/fragment", Assurance.A0, "not-applicable")
                )
                continue
            v = self.run_checker(j, cid)
            results.append((cid, v))
            derivation.append(
                DerivationStep(
                    cid,
                    f"{v.kind.value}"
                    + (f" ({v.reason})" if v.reason else "")
                    + f" at {v.assurance.value}",
                    v.assurance if v.kind in (VerdictKind.PASS, VerdictKind.FAIL) else Assurance.A0,
                    "not-applicable",
                )
            )
            # L0 is a gate: a dimensional defect makes every later verdict
            # meaningless, so stop rather than report a "sound" answer about a
            # nonsensical proposition.
            if cid == "L0.units" and v.kind is VerdictKind.FAIL:
                break

        verdict = self._select(j, results)
        derivation.append(
            DerivationStep(
                "verdict-selection",
                f"selected {verdict.checker or 'none'} -> {verdict.kind.value}",
                verdict.assurance if verdict.kind in (VerdictKind.PASS, VerdictKind.FAIL) else Assurance.A0,
                "not-applicable",
            )
        )
        if j.kind not in HYPOTHETICAL_KINDS:
            # Sorted, not authored-order. `Judgment.normative` already canonicalises
            # binding order, but the derivation did not — so two engineers writing
            # the same requirement set in a different order produced different
            # certificate ids for identical work. That silently breaks
            # content-addressing, the cache, and the ledger's claim that an id
            # denotes a judgment rather than a typing habit.
            for b in sorted(j.bindings, key=lambda b: b.symbol):
                if b.is_missing:
                    continue
                derivation.append(
                    DerivationStep(
                        "binding-evidential",
                        f"{b.symbol} is evidence from {b.provenance.kind.value}"
                        f"({b.provenance.locator})",
                        b.provenance.assurance_ceiling,
                        "not-applicable",
                    )
                )

        # Faithfulness of the NL -> CEL-V bridge is a member of the meet, not an
        # annotation beside it. A judgment compiled by an unattested formalizer
        # fleet cannot exceed UNTRUSTED however sound the checker that decided it.
        derivation.append(
            DerivationStep(
                "faithfulness",
                (
                    "authored directly in CEL-V; no NL bridge crossed"
                    if not j.faithfulness.is_compiled
                    else f"compiled by {j.faithfulness.n_versions} formalizers, "
                    f"agreement {j.faithfulness.agreement}"
                    + (", attested" if j.faithfulness.attestation else ", unattested")
                ),
                j.faithfulness.assurance_ceiling,
                "not-applicable",
            )
        )

        assurance = meet_assurance(s.assurance for s in derivation)
        if verdict.kind in (VerdictKind.UNVERIFIABLE, VerdictKind.AMBIGUOUS):
            assurance = Assurance.UNTRUSTED
            derivation.append(
                DerivationStep(
                    "no-verdict", verdict.reason or "no admissible checker", Assurance.UNTRUSTED
                )
            )

        replay = ReplayBundle(
            judgment=j.normative,
            seed=self.seed,
            checker_id=verdict.checker or "L0.units",
            checker_version=verdict.checker_version or REGISTRY["L0.units"].version,
            policy_table_hash=self.policy.hash,
            library_snapshot=self.library.snapshot,
            runtime_digest=RUNTIME_DIGEST,
            timeout_steps=self.timeout_steps,
        )
        cert = Certificate(
            judgment=j,
            verdict=verdict,
            assurance=assurance,
            conditions=tuple(conditions),
            derivation=tuple(derivation),
            replay=replay,
            frontier=tuple(self._frontier(j)),
            attestations=tuple(attestations),
            epoch=self.epoch,
        )
        cert_t0 = time.perf_counter_ns()
        if record:
            self.ledger.record_certificate(cert.id, self.epoch)
        cert_t1 = time.perf_counter_ns()
        gen_us = (cert_t1 - cert_t0) / 1000.0
        if not self.telemetry:
            return cert
        global_latency_monitor.record_us("engine_certify_us", gen_us)
        global_latency_monitor.increment_verifications()
        global_certificate_feed.emit_certificate(
            cert_id=cert.id,
            judgment_kind=j.kind.value,
            verdict=verdict.kind.value,
            assurance_level=assurance.value,
            proposition_reading=cert.reading(),
            replay_bundle_hash=replay.hash,
            generation_latency_us=gen_us,
            conservativity_verified=True,
        )
        return cert

    # -- helpers ----------------------------------------------------------

    def _conditions(self, j: Judgment) -> List[Condition]:
        out: List[Condition] = []
        f = j.faithfulness
        if f.is_compiled:
            out.append(
                Condition(
                    "faithfulness",
                    (
                        f"IF the formalisation faithfully renders the source statement "
                        f"(evidence: {f.agreement}/{f.n_versions} independent formalisers agreed "
                        f"semantically"
                        + (f"; attested by {f.attestation.split(':')[0]}" if f.attestation else "; not attested")
                        + ") THEN the verdict below holds."
                    ),
                    discharged_by=(f.attestation.split(":")[0] + " attestation (class A3)") if f.attestation else "",
                )
            )
        if j.kind in HYPOTHETICAL_KINDS:
            srcs = sorted(
                {
                    f"{b.symbol}<-{b.provenance.kind.value}"
                    for b in j.bindings
                    if not b.is_missing
                }
            )
            if srcs:
                out.append(
                    Condition(
                        "environment",
                        "The verdict is entailment under the recorded bindings; their "
                        "provenance is: " + ", ".join(srcs),
                    )
                )
        for b in j.bindings:
            if b.distribution is not None:
                out.append(
                    Condition(
                        "distribution",
                        f"{b.symbol} is assumed {b.distribution.family} with the declared "
                        f"parameters; the A2 bound is meaningless if that assumption is wrong.",
                    )
                )
            if b.provenance.kind is ProvenanceKind.ARTIFACT:
                out.append(
                    Condition(
                        "evidence",
                        f"{b.symbol} is taken from artifact {b.provenance.locator[:18]}; evidence "
                        f"integrity is assumed, attested and revocable — not proven.",
                    )
                )
        return out

    def _frontier(self, j: Judgment) -> List[FrontierEntry]:
        out: List[FrontierEntry] = [
            FrontierEntry("library", "certified.constants", self.library.snapshot[:18])
        ]
        for b in j.bindings:
            if b.provenance.kind is ProvenanceKind.LIBRARY:
                eid, _, ver = b.provenance.locator.partition("@")
                out.append(FrontierEntry("standard", eid, ver))
            elif b.provenance.kind is ProvenanceKind.ARTIFACT:
                out.append(FrontierEntry("artifact", b.provenance.locator[:18], "content-addressed"))
        for a in j.assumptions:
            out.append(FrontierEntry("certificate", a[:18], "upstream"))
        return out

    def _select(self, j: Judgment, results: Sequence[Tuple[str, Verdict]]) -> Verdict:
        """Soundest decisive verdict wins; sound disagreement is an incident.

        A FAIL from any sound checker is decisive. Among PASS results the
        strongest class is reported — that is not trust amplification: each
        checker independently established the same fact at its own class, and the
        meet over the derivation still bounds the certificate.
        """
        if not results:
            return Verdict(
                VerdictKind.UNVERIFIABLE,
                Assurance.UNTRUSTED,
                missing=tuple(j.missing),
                reason="NO_ADMISSIBLE_CHECKER",
            )
        # A gate-only checker answers a different question from the judgment's, so
        # its PASS is not a verdict about the judgment. Its FAIL still is.
        answering = [
            (cid, v)
            for cid, v in results
            if not REGISTRY[cid].gate_only or v.kind is VerdictKind.FAIL
        ]
        if not answering:
            return Verdict(
                VerdictKind.UNVERIFIABLE,
                Assurance.UNTRUSTED,
                missing=tuple(j.missing),
                reason=_why_unverifiable(results),
            )
        sound = [
            (cid, v)
            for cid, v in answering
            if v.assurance in (Assurance.A0, Assurance.A1)
            and v.kind in (VerdictKind.PASS, VerdictKind.FAIL)
        ]
        kinds = {v.kind for _, v in sound}
        if VerdictKind.PASS in kinds and VerdictKind.FAIL in kinds:
            raise SoundnessIncident(
                "two sound (A0/A1) checkers disagree on "
                + j.id[:14]
                + ": "
                + ", ".join(f"{cid}={v.kind.value}" for cid, v in sound)
                + ". Pipeline halts for this fragment (ARCHITECTURE §12)."
            )
        decisive = [(cid, v) for cid, v in answering if v.kind in (VerdictKind.PASS, VerdictKind.FAIL)]
        if decisive:
            fails = [(c, v) for c, v in decisive if v.kind is VerdictKind.FAIL]
            pool = fails or decisive
            return min(pool, key=lambda cv: cv[1].assurance.rank)[1]
        # No checker was decisive. Prefer the least-committal kind, then the
        # soundest checker, then the one that actually explains itself: L1's bare
        # "the enclosure overlaps" and L2's "here is a case that satisfies it and a
        # case that violates it" are the same verdict, and only one of them tells
        # the engineer what to do next.
        return min(
            answering,
            key=lambda cv: (
                _rank(cv[1].kind),
                cv[1].assurance.rank,
                0 if cv[1].witness else 1,
                cv[0],
            ),
        )[1]

    # -- graph-level -------------------------------------------------------

    def certify_graph(self, g: VKG) -> Dict[str, Certificate]:
        """Certify every judgment in dependency order, then propagate (§7.2)."""
        certs: Dict[str, Certificate] = {}
        for jid in g.topo_order():
            c = self.certify(g.judgments[jid])
            certs[jid] = c
            g.record(jid, c.verdict)
        return certs

    def recertify_dirty(self, g: VKG, changed: Sequence[str]) -> Dict[str, Certificate]:
        """Recheck only the forward cone: O(|affected|), not O(n) (§11.2)."""
        dirty = set(g.dirty_set(changed))
        certs: Dict[str, Certificate] = {}
        for jid in g.topo_order():
            if jid not in dirty:
                continue
            c = self.certify(g.judgments[jid])
            certs[jid] = c
            g.record(jid, c.verdict)
        return certs


_RANK = {
    VerdictKind.FAIL: 0,
    VerdictKind.PASS: 1,
    VerdictKind.INCONCLUSIVE: 2,
    VerdictKind.AMBIGUOUS: 3,
    VerdictKind.UNVERIFIABLE: 4,
}


def _rank(k: VerdictKind) -> int:
    return _RANK[k]


def _why_unverifiable(results: Sequence[Tuple[str, Verdict]]) -> str:
    """Never a bare "unverifiable": say which checker declined and why."""
    parts = [f"{cid}:{v.reason or v.kind.value}" for cid, v in results]
    return "NO_CHECKER_ANSWERED(" + ",".join(parts) + ")"


def certify_compile_result(
    engine: Engine, r: CompileResult, statement: str
) -> Optional[Certificate]:
    """AMBIGUOUS source text is a *finding*, not a certificate (§8.2)."""
    if r.judgment is None:
        return None
    return engine.certify(r.judgment)
