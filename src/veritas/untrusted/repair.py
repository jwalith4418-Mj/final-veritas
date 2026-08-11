"""
Counterexample-driven repair — the solver holds the pen.

This is the capability the rest of the system exists to make safe, and it is the
inversion that matters: everywhere else in the industry, a model proposes a fix
and a human decides whether to believe it. Here a model proposes a fix and a
**decision procedure decides whether it is a fix**, deterministically, before any
human sees it. The model is inside a loop whose exit condition it does not
control.

    unsat core ──▶ the model proposes an edit ──▶ CEL-V parser ──▶ LRA solver
         ▲                                                          │
         └────────────── rejection + fresh core ◀───────────────────┘

Three properties follow, and each is worth more than the loop itself:

* **A wrong proposal is free.** It is rejected by the same machinery that found
  the contradiction, with a reason, and the rejection is recorded. There is no
  configuration in which a bad repair reaches an artefact — so the interesting
  demo is not the loop succeeding, it is the loop *failing on round one and
  saying so*.
* **A right proposal is still not authority.** An accepted repair is a
  `RepairProposal` with assurance `UNTRUSTED`. Changing a requirement is an
  engineering decision; the only door out is `attest()` at A3, by a
  `design_authority`. VERITAS will not silently edit a specification, and the
  test suite pins the absence of a path that would.
* **The loop is honest about what it proved.** Solver acceptance means "this
  edit makes the set satisfiable", not "this is the right engineering choice".
  `RepairProposal.what_was_proved` says exactly that, in those words, and it is
  what gets printed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..celv import ParseError, Prop, parse_prop
from ..celv.ast import And
from ..celv.encode import OutOfFragment, encode_clause, to_dnf
from ..celv.lra import ResourceExceeded, is_satisfiable
from .client import ModelClient, Part
from .schemas import REPAIR_SCHEMA

SYSTEM = (
    "You repair inconsistent engineering requirement sets. You never state whether "
    "something is satisfiable, valid, proved or safe — a decision procedure does that, "
    "and it will check your work immediately.\n"
    "You are given a MINIMAL UNSATISFIABLE CORE: a set of propositions that cannot all "
    "hold at once. Propose edits that make the set satisfiable while preserving as much "
    "engineering intent as possible.\n"
    "Rules:\n"
    "1. `replacement` MUST be a single CEL-V proposition using the grammar "
    "`<Entity.property> <op> <number>[<unit>]`, op in {=, <=, <, >=, >}. No prose, no "
    "conjunctions, no explanation inside the field.\n"
    "2. `target` MUST be copied exactly from one of the core members you were given.\n"
    "3. Prefer the smallest change that could plausibly be defended at a design review: "
    "relaxing a derived limit beats relaxing a safety limit; changing an allocation beats "
    "changing a physical property.\n"
    "4. Keep units identical to the target. Never convert.\n"
    "5. Propose at most 3 alternatives, most defensible first.\n"
    "6. If a previous attempt was rejected, do not repeat it, and take the reported "
    "reason into account."
)


@dataclass(frozen=True)
class RepairProposal:
    """One candidate edit, and what the solver said about it."""

    target: str
    replacement: str
    rationale: str
    cost_driver: str = "none"
    round: int = 1
    #: "ACCEPTED" | "REJECTED_UNSAT" | "MALFORMED" | "OUT_OF_FRAGMENT" | "NOT_IN_CORE"
    status: str = "MALFORMED"
    detail: str = ""
    assurance: str = "UNTRUSTED"

    @property
    def accepted(self) -> bool:
        return self.status == "ACCEPTED"

    @property
    def what_was_proved(self) -> str:
        if not self.accepted:
            return "nothing — this edit was rejected before anyone saw it"
        return (
            "that the requirement set becomes satisfiable with this edit applied. "
            "NOT that the edit is the correct engineering choice: that is a design "
            "decision and requires attestation by a design_authority (A3)."
        )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "round": self.round,
            "target": self.target,
            "replacement": self.replacement,
            "rationale": self.rationale,
            "cost_driver": self.cost_driver,
            "status": self.status,
            "detail": self.detail,
            "assurance": self.assurance,
            "what_was_proved": self.what_was_proved,
        }


@dataclass
class RepairSession:
    core: Tuple[str, ...] = ()
    proposals: Tuple[RepairProposal, ...] = ()
    rounds: int = 0
    error: str = ""
    request_hashes: Tuple[str, ...] = ()
    usage: Dict[str, Any] = field(default_factory=dict)

    @property
    def accepted(self) -> Optional[RepairProposal]:
        for p in self.proposals:
            if p.accepted:
                return p
        return None

    @property
    def rejected(self) -> List[RepairProposal]:
        return [p for p in self.proposals if not p.accepted]

    @property
    def solved(self) -> bool:
        return self.accepted is not None

    def transcript(self) -> str:
        """The demo artefact: every attempt, including the ones that failed.

        Printed in full and on purpose. A repair loop that only shows its
        successes is a repair loop asking to be trusted.
        """
        lines = ["Repair loop — every attempt, including the rejected ones:", ""]
        for p in self.proposals:
            mark = "ACCEPT" if p.accepted else "REJECT"
            lines.append(f"  round {p.round}  [{mark}] {p.target}  ->  {p.replacement}")
            lines.append(f"            solver: {p.status}. {p.detail}")
            if p.rationale:
                lines.append(f"            model's rationale (untrusted): {p.rationale}")
            lines.append("")
        if self.solved:
            a = self.accepted
            assert a is not None
            lines.append(f"  Accepted after {self.rounds} round(s). What that proves:")
            lines.append(f"    {a.what_was_proved}")
        else:
            lines.append(f"  No accepted repair after {self.rounds} round(s). Nothing was applied.")
        return "\n".join(lines)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "core": list(self.core),
            "rounds": self.rounds,
            "solved": self.solved,
            "proposals": [p.as_dict() for p in self.proposals],
            "error": self.error,
            "request_hashes": list(self.request_hashes),
            "usage": self.usage,
        }


# --------------------------------------------------------------------------
# The deterministic half: does this edit actually work?
# --------------------------------------------------------------------------


def _satisfiable(props: Sequence[Prop]) -> Tuple[Optional[bool], str]:
    """(sat, method). `None` means undecided in-fragment — never guessed."""
    if not props:
        return True, "empty set is trivially satisfiable"
    conj = props[0] if len(props) == 1 else And(tuple(props))
    try:
        for clause in to_dnf(conj):
            r = is_satisfiable(encode_clause(clause).rows)
            if r.sat:
                return True, "LRA: a model exists"
        return False, "LRA: every clause is unsatisfiable"
    except OutOfFragment as e:
        return None, f"outside the decidable fragment: {e}"
    except ResourceExceeded as e:
        return None, f"resource budget exhausted: {e}"


def check_repair(core: Sequence[str], target: str, replacement: str) -> Tuple[str, str]:
    """Apply one edit to the core and decide it. Pure, deterministic, no model.

    Returns `(status, detail)`. This function is the entire authority in this
    module; everything above it is a proposal generator.
    """
    if target not in core:
        return "NOT_IN_CORE", f"{target!r} is not a member of the core it was asked to repair"
    try:
        new_prop = parse_prop(replacement)
    except ParseError as e:
        return "MALFORMED", f"replacement is not a CEL-V proposition: {e}"

    props: List[Prop] = []
    for member in core:
        if member == target:
            props.append(new_prop)
            continue
        try:
            props.append(parse_prop(member))
        except ParseError as e:
            return "MALFORMED", f"core member {member!r} does not parse: {e}"

    sat, method = _satisfiable(props)
    if sat is None:
        return "OUT_OF_FRAGMENT", method
    if sat:
        return "ACCEPTED", method
    return "REJECTED_UNSAT", f"the set is still unsatisfiable with this edit applied ({method})"


# --------------------------------------------------------------------------
# The loop
# --------------------------------------------------------------------------


def repair(
    client: ModelClient,
    core: Sequence[str],
    *,
    context: str = "",
    max_rounds: int = 3,
) -> RepairSession:
    """Ask, check, reject, re-ask. Exit on the solver's word, never the model's."""
    core = tuple(core)
    session = RepairSession(core=core)
    if len(core) < 2:
        session.error = "a repair loop needs an unsatisfiable core of at least two members"
        return session

    proposals: List[RepairProposal] = []
    hashes: List[str] = []
    history: List[str] = []

    for rnd in range(1, max_rounds + 1):
        session.rounds = rnd
        prompt = _prompt(core, context, history)
        reply = client.generate(SYSTEM, [Part(text=prompt)], schema=REPAIR_SCHEMA, thinking_budget=-1)
        hashes.append(reply.request_hash)
        if not reply.ok:
            session.error = reply.error
            break
        obj = reply.json()
        if not isinstance(obj, dict) or not isinstance(obj.get("repairs"), list):
            history.append("your previous reply did not match the required schema")
            continue

        round_had_candidate = False
        for raw in obj["repairs"]:
            if not isinstance(raw, dict):
                continue
            target = str(raw.get("target", "")).strip()
            replacement = str(raw.get("replacement", "")).strip()
            if not target or not replacement:
                continue
            round_had_candidate = True
            status, detail = check_repair(core, target, replacement)
            p = RepairProposal(
                target=target,
                replacement=replacement,
                rationale=str(raw.get("engineering_rationale", "")),
                cost_driver=str(raw.get("cost_driver", "none")),
                round=rnd,
                status=status,
                detail=detail,
            )
            proposals.append(p)
            if p.accepted:
                session.proposals = tuple(proposals)
                session.request_hashes = tuple(hashes)
                session.usage = client.ledger.as_dict()
                return session
            history.append(
                f"round {rnd}: you proposed replacing {target!r} with {replacement!r}. "
                f"The solver returned {status}: {detail} Do not propose this again."
            )
        if not round_had_candidate:
            history.append("your previous reply contained no usable repair; produce at least one")

    session.proposals = tuple(proposals)
    session.request_hashes = tuple(hashes)
    session.usage = client.ledger.as_dict()
    return session


def _prompt(core: Sequence[str], context: str, history: Sequence[str]) -> str:
    doc = ["MINIMAL UNSATISFIABLE CORE — these cannot all hold at once:"]
    doc += [f"  - {m}" for m in core]
    if context:
        doc += ["", "ENGINEERING CONTEXT:", context]
    if history:
        doc += ["", "PREVIOUS ATTEMPTS AND WHY THE SOLVER REJECTED THEM:"]
        doc += [f"  - {h}" for h in history]
    doc += ["", "Propose repairs. The solver will check each one before anyone reads it."]
    return "\n".join(doc)


def core_from_certificate(cert: Any) -> List[str]:
    """Pull the rendered minimal core out of a FAIL/CONTRADICTION certificate.

    Defensive by design: certificates from older versions, or from checkers that
    do not produce cores, simply yield an empty list rather than raising — a
    repair loop with nothing to repair is a no-op, not an incident.
    """
    v = getattr(cert, "verdict", None)
    witness = getattr(v, "witness", None) or {}
    out: List[str] = []
    for c in witness.get("cores", []) or []:
        for lit in c.get("core_literals", []) or []:
            if isinstance(lit, str) and lit not in out:
                out.append(lit)
    return out
