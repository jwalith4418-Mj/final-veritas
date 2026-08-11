"""
L2 — decision procedures over QF_LRA. Class **A0** (ARCHITECTURE §6.3).

Two kinds are served here:

* **CONSISTENCY** — is the conjunction (φ ∧ bindings ∧ assumption propositions)
  satisfiable? UNSAT yields a *minimal unsat core*, which is the object rendered
  as a plain-English contradiction report (the §15.2 CONSISTENCY product).
* **SATISFACTION** — does the artifact state entail φ? Decided by checking that
  (bindings ∧ Δ ∧ ¬φ) is UNSAT.

Proof objects are **independently re-checked** before the verdict is emitted
(§10.1: "verified by a checker not built by the producing solver's vendor").
Here that means: the core is re-derived by `lra.check_core`, which shares no
state with the search. A core that fails re-check is a soundness incident, not a
downgrade — it raises and blocks the release (§12).

`EXTERNAL_SOLVERS` is the cross-check hook of §12: any registered external
solver must agree with the native procedure, and disagreement between two sound
checkers halts the pipeline rather than being averaged.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from ..celv.ast import And, Cmp, Const, Not, Prop, Sym
from ..celv.encode import Encoding, OutOfFragment, encode_clause, to_dnf
from ..celv.lra import LinCons, ResourceExceeded, check_core, is_satisfiable, minimal_core
from ..celv.render import render_prop
from ..judgment.model import Judgment, Kind, Verdict
from ..lattice import Assurance, VerdictKind
from .base import CheckRequest, inconclusive, register, unverifiable


class SoundnessIncident(RuntimeError):
    """Two sound components disagreed, or a proof object failed re-checking.

    Deliberately *not* convertible into a verdict. Per ARCHITECTURE §12 this
    halts the pipeline for the fragment and is published with a postmortem.
    """


#: name -> f(rows) -> Optional[bool]  (True=SAT, False=UNSAT, None=unknown)
EXTERNAL_SOLVERS: Dict[str, Callable[[Sequence[LinCons]], Optional[bool]]] = {}


def binding_constraints(j: Judgment) -> List[Prop]:
    """Turn point/interval bindings into CEL-V equalities and bounds."""

    out: List[Prop] = []
    for b in j.bindings:
        if b.is_missing:
            continue
        sym = Sym(b.symbol)
        dim = b.dimension
        if b.value is not None:
            v = b.si_value
            assert v is not None
            out.append(Cmp("=", sym, Const(v, dim, b.unit)))
        elif b.interval is not None:
            iv = b.si_interval
            assert iv is not None
            out.append(Cmp(">=", sym, Const(iv[0], dim, b.unit)))
            out.append(Cmp("<=", sym, Const(iv[1], dim, b.unit)))
    return out


class L2LraChecker:
    id = "L2.lra"
    version = "1.0.0"
    level = "L2"
    gate_only = False
    assurance = Assurance.A0

    def admits(self, j: Judgment) -> bool:
        return j.kind in (Kind.CONSISTENCY, Kind.SATISFACTION) and j.fragment == "QF_LRA"

    def check(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        if j.kind is Kind.CONSISTENCY:
            return self._consistency(req)
        if j.kind is Kind.SATISFACTION:
            return self._satisfaction(req)
        return unverifiable(j, "KIND_NOT_ADMITTED", self)

    # -- CONSISTENCY -----------------------------------------------------

    def _consistency(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        conj: List[Prop] = list(binding_constraints(j))
        conj.append(j.proposition)
        target = And(tuple(conj)) if len(conj) > 1 else conj[0]
        try:
            clauses = to_dnf(target)
        except OutOfFragment as e:
            return unverifiable(j, f"OUT_OF_FRAGMENT:{e}", self)
        cores: List[Dict[str, Any]] = []
        for clause in clauses:
            try:
                enc = encode_clause(clause)
                r = is_satisfiable(enc.rows, max_constraints=req.timeout_steps)
            except OutOfFragment as e:
                return unverifiable(j, f"OUT_OF_FRAGMENT:{e}", self)
            except ResourceExceeded as e:
                return inconclusive(f"RESOURCE:{e}", self, Assurance.A0)
            if r.sat:
                return Verdict(
                    VerdictKind.PASS,
                    Assurance.A0,
                    proof={
                        "type": "sat_model",
                        "model": {k: str(v) for k, v in sorted((r.model or {}).items())},
                    },
                    checker=self.id,
                    checker_version=self.version,
                )
            core = minimal_core(enc.rows, r.core or [], max_constraints=req.timeout_steps)
            _verify_core(enc, core, req.timeout_steps)
            cores.append(
                {
                    "clause_literals": enc.literals,
                    "core_literals": [enc.literals[i] for i in core],
                    "core_indices": core,
                }
            )
        return Verdict(
            VerdictKind.FAIL,
            Assurance.A0,
            witness={"type": "unsat_core", "cores": cores, "explanation": _explain(cores)},
            reason="UNSATISFIABLE",
            proof={"type": "unsat_core", "cores": cores, "rechecked": True},
            checker=self.id,
            checker_version=self.version,
        )

    # -- SATISFACTION ----------------------------------------------------

    def _satisfaction(self, req: CheckRequest) -> Verdict:
        """Γ ⊨ φ?  Three-way, because entailment is three-way.

        The subtle and dangerous mistake — which this checker made — is to test
        only whether Γ ∧ ¬φ is satisfiable and report FAIL when it is. But a model
        of Γ ∧ ¬φ demonstrates *non-entailment*, not refutation. Given a declared
        uncertainty of x ∈ [5,15] and a requirement x ≤ 10, such a model exists
        (x = 15) and yet the requirement may well hold: the honest finding is that
        the engineer has not pinned x down far enough to decide, not that their
        design is broken.

        A tool that says FAIL there is over-claiming in the most expensive
        direction available — it sends someone to redesign a part that may be
        fine, and after the second false alarm it gets switched off. So:

            Γ ∧ ¬φ  UNSAT  ->  PASS          (φ is entailed)
            Γ ∧  φ  UNSAT  ->  FAIL          (¬φ is entailed: genuinely refuted)
            both    SAT    ->  INCONCLUSIVE  (with a witness for each side)

        Note the asymmetry with CONSISTENCY, which is a question about the
        propositions and therefore genuinely two-valued.
        """
        j = req.judgment
        if j.missing:
            return unverifiable(j, "MISSING_BINDINGS", self)
        premises: List[Prop] = list(binding_constraints(j))

        neg = self._solve(req, premises, Not(j.proposition))
        if neg is None:
            return unverifiable(j, "OUT_OF_FRAGMENT", self)
        if isinstance(neg, Verdict):
            return neg

        pos = self._solve(req, premises, j.proposition)
        if pos is None:
            return unverifiable(j, "OUT_OF_FRAGMENT", self)
        if isinstance(pos, Verdict):
            return pos

        neg_sat, neg_models, neg_cores = neg
        pos_sat, pos_models, pos_cores = pos

        if not neg_sat and not pos_sat:
            # Γ is itself contradictory: neither φ nor ¬φ is consistent with it.
            # Reporting FAIL would blame the requirement for a defect in the
            # premises, sending the engineer to fix the wrong artifact.
            return Verdict(
                VerdictKind.UNVERIFIABLE,
                Assurance.UNTRUSTED,
                reason="INCONSISTENT_PREMISES",
                witness={
                    "type": "inconsistent_premises",
                    "explanation": (
                        "The recorded bindings are mutually contradictory, so they "
                        "entail everything and establish nothing. The requirement is "
                        "not at fault; run a CONSISTENCY judgment over the bindings."
                    ),
                    "cores": neg_cores + pos_cores,
                },
                checker=self.id,
                checker_version=self.version,
            )

        if not neg_sat:
            return Verdict(
                VerdictKind.PASS,
                Assurance.A0,
                proof={
                    "type": "entailment_by_refutation",
                    "negation_unsat_cores": neg_cores,
                    "rechecked": True,
                },
                checker=self.id,
                checker_version=self.version,
            )

        if not pos_sat:
            return Verdict(
                VerdictKind.FAIL,
                Assurance.A0,
                witness={
                    "type": "counterexample",
                    "models": neg_models[:4],
                    "rendered": render_prop(j.proposition),
                    "explanation": (
                        "The recorded bindings entail the negation of this "
                        "requirement: there is no way to satisfy it consistently "
                        "with them."
                    ),
                },
                proof={
                    "type": "refutation_by_entailment",
                    "assertion_unsat_cores": pos_cores,
                    "rechecked": True,
                },
                reason="COUNTEREXAMPLE",
                checker=self.id,
                checker_version=self.version,
            )

        return Verdict(
            VerdictKind.INCONCLUSIVE,
            Assurance.A0,
            reason="NOT_DETERMINED_BY_PREMISES",
            witness={
                "type": "both_ways",
                "violating_model": neg_models[0] if neg_models else {},
                "satisfying_model": pos_models[0] if pos_models else {},
                "rendered": render_prop(j.proposition),
                "explanation": (
                    "The recorded bindings admit both outcomes: within the declared "
                    "ranges this requirement can hold and can fail. This is a finding "
                    "about the evidence, not about the design — narrow the bindings "
                    "or state the worst case explicitly."
                ),
            },
            checker=self.id,
            checker_version=self.version,
        )

    def _solve(self, req: CheckRequest, premises: List[Prop], goal: Prop):
        """(satisfiable, models, unsat_cores) for `premises ∧ goal`.

        Returns None if out of fragment, or a Verdict to propagate directly.
        """
        conj = [*premises, goal]
        target = And(tuple(conj)) if len(conj) > 1 else conj[0]
        try:
            clauses = to_dnf(target)
        except OutOfFragment:
            return None
        models: List[Dict[str, str]] = []
        cores: List[Dict[str, Any]] = []
        sat = False
        for clause in clauses:
            try:
                enc = encode_clause(clause)
                r = is_satisfiable(enc.rows, max_constraints=req.timeout_steps)
            except OutOfFragment:
                return None
            except ResourceExceeded as e:
                return inconclusive(f"RESOURCE:{e}", self, Assurance.A0)
            if r.sat:
                sat = True
                models.append({k: str(v) for k, v in sorted((r.model or {}).items())})
            else:
                core = minimal_core(enc.rows, r.core or [], max_constraints=req.timeout_steps)
                _verify_core(enc, core, req.timeout_steps)
                cores.append({"core_literals": [enc.literals[i] for i in core]})
        return sat, models, cores


def _verify_core(enc: Encoding, core: Sequence[int], budget: int) -> None:
    if not check_core(enc.rows, core, max_constraints=budget):
        raise SoundnessIncident(
            "an unsat core failed independent re-checking; per ARCHITECTURE §12 "
            "this halts the pipeline for this fragment"
        )
    for name, solver in EXTERNAL_SOLVERS.items():
        verdict = solver([enc.rows[i] for i in core])
        if verdict is True:
            raise SoundnessIncident(
                f"external sound checker {name!r} reports SAT for a core the native "
                f"procedure reports UNSAT. Disagreement between sound components is a "
                f"bug by definition, never a datum to average (ARCHITECTURE §12)."
            )


def _explain(cores: List[Dict[str, Any]]) -> str:
    """Plain-English contradiction report — the cheapest, highest-leverage
    product surface (ARCHITECTURE §15.2)."""
    lines = []
    for c in cores:
        lits = c["core_literals"]
        lines.append(
            "These "
            + str(len(lits))
            + " statements cannot all be true at once:\n  - "
            + "\n  - ".join(lits)
        )
    return "\n\n".join(lines)


CHECKER = register(L2LraChecker())
