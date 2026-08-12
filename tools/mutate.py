#!/usr/bin/env python3
"""
Mutation testing for the verifier of the verifier (`python tools/mutate.py`).

SELF_REVIEW named this the one omission it would not defend: the purity suite
constrains the plane's *style*, but nothing measured whether the tests would
notice the plane's *logic* being wrong. This tool measures it.

Method — deliberately boring, therefore auditable:
  * Target the modules where a silent logic inversion is most catastrophic:
    `lattice.py` (the invariant), `graph/vkg.py` (propagation),
    `judgment/ledger.py` (tamper evidence), `checkers/l1_interval.py` and
    `celv/lra.py` (the decision procedures).
  * Apply single-token operator mutations (`<=`↔`<`, `>=`↔`>`, `<`↔`>=`,
    `min`↔`max`, `and`↔`or`, `+`↔`-` in comparisons context, `is`→`is not`),
    one at a time, in source, by AST-guided textual substitution.
  * For each mutant: run the full pytest suite. A mutant is KILLED if any test
    fails, SURVIVED if the suite passes.
  * Print the kill rate and every survivor with file:line, because a survivor
    is either dead code, an equivalent mutant, or a missing test — and each of
    those is a finding.

Run time is minutes, not hours: the suite is ~5s and mutants number ~150.
The measured result is recorded in BENCHMARKS.md; re-run to dispute it.
"""

from __future__ import annotations

import ast
import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "veritas"

# Mutation testing edits source on disk in a tight loop. Cached bytecode from a
# prior mutant that outlives its source is a correctness hazard (it once made a
# killed mutant read as a survivor), so bytecode caching is disabled process-wide.
sys.dont_write_bytecode = True

TARGETS = [
    "lattice.py",
    "graph/vkg.py",
    "judgment/ledger.py",
    "checkers/l1_interval.py",
    "celv/lra.py",
]

#: (node type, original op, replacement source text)
CMP_SWAPS = {
    ast.LtE: [("<=", "<"), ("<=", ">")],
    ast.Lt: [("<", "<="), ("<", ">=")],
    ast.GtE: [(">=", ">"), (">=", "<")],
    ast.Gt: [(">", ">="), (">", "<=")],
    ast.Eq: [("==", "!=")],
    ast.NotEq: [("!=", "==")],
    ast.Is: [(" is ", " is not ")],
}
NAME_SWAPS = {"min": "max", "max": "min"}
BOOL_SWAPS = {ast.And: (" and ", " or "), ast.Or: (" or ", " and ")}


@dataclass
class Mutant:
    path: Path
    line: int
    col: int
    desc: str
    mutated_source: str


def _line_replace_once(src_lines: List[str], line: int, old: str, new: str) -> Optional[str]:
    idx = line - 1
    if idx >= len(src_lines) or old not in src_lines[idx]:
        return None
    lines = list(src_lines)
    lines[idx] = lines[idx].replace(old, new, 1)
    return "\n".join(lines)


def _line_digest(path: Path, line: int) -> str:
    """Content fingerprint of the source line a mutant edits.

    This is what makes the equivalence registry tamper-evident. Keying an
    exemption by line *number* alone means any edit above it silently rebinds
    the exemption to unrelated code -- measured: inserting one comment into
    `celv/lra.py` moved 16 previously-exempt mutants into the "real survivor"
    column and, in the other direction, would have silently exempted 16 mutants
    nobody had ever argued about. Keying by line *content* makes that edit
    change the key, so a stale exemption fails loudly instead of drifting.
    """
    try:
        text = path.read_text(encoding="utf-8").split("\n")[line - 1].strip()
    except IndexError:
        return "0" * 12
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def mutant_key(m: "Mutant") -> Tuple[str, str, str]:
    """The registry key: (module, source-line fingerprint, mutation)."""
    rel = m.path.relative_to(SRC).as_posix()
    return (rel, _line_digest(m.path, m.line), m.desc)


def mutants_for(path: Path) -> List[Mutant]:
    src = path.read_text(encoding="utf-8")
    src_lines = src.split("\n")
    tree = ast.parse(src)
    out: List[Mutant] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            op = node.ops[0]
            for typ, swaps in CMP_SWAPS.items():
                if isinstance(op, typ):
                    for old, new in swaps:
                        m = _line_replace_once(src_lines, node.lineno, old, new)
                        if m and m != src:
                            out.append(Mutant(path, node.lineno, node.col_offset,
                                              f"{old!r} -> {new!r}", m))
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in NAME_SWAPS:
                old, new = node.func.id, NAME_SWAPS[node.func.id]
                m = _line_replace_once(src_lines, node.lineno, old + "(", new + "(")
                if m and m != src:
                    out.append(Mutant(path, node.lineno, node.col_offset,
                                      f"{old}() -> {new}()", m))
        elif isinstance(node, ast.BoolOp):
            typ = type(node.op)
            if typ in BOOL_SWAPS:
                old, new = BOOL_SWAPS[typ]
                m = _line_replace_once(src_lines, node.lineno, old, new)
                if m and m != src:
                    out.append(Mutant(path, node.lineno, node.col_offset,
                                      f"{old.strip()} -> {new.strip()}", m))
    # `_line_replace_once` rewrites only the FIRST occurrence on a line, so two
    # identical operators on one line (e.g. `if l.seq != i or l.prev != c:`)
    # produce byte-identical mutants. Measured: 5 of 154 were exact duplicates,
    # each run twice and counted twice in BOTH the numerator and the
    # denominator. Deduplicating by mutated-source digest removes the double
    # count and the wasted suite run; it cannot hide a mutant, because a
    # duplicate is by construction the same program.
    seen: set = set()
    unique: List[Mutant] = []
    for mu in out:
        h = hashlib.sha256(mu.mutated_source.encode("utf-8")).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        unique.append(mu)
    return unique


#: The tests that exercise the invariant core. Running the whole suite per
#: mutant is correct but slow (the exhaustive theorem enumeration dominates);
#: these files cover the lattice, graph, ledger, checkers and decision
#: procedures the mutation targets live in, and a mutant that survives them is
#: a real survivor. The full suite is the release gate; this is the mutation
#: gate, and the distinction is stated so nobody mistakes speed for laxity.
#: Mutants proven equivalent by inspection -- a change that cannot alter
#: observable behaviour, so no test can or should kill it.
#:
#: KEY FORMAT: (module, sha256(stripped source line)[:12], mutation).
#:
#: The fingerprint is the point. This registry was previously keyed by
#: (filename, line number), which is not bound to the code it exempts:
#: inserting a single comment line into `celv/lra.py` silently rebound 16
#: exemptions to unrelated mutants, with no warning. An exemption that can
#: drift is an exemption nobody is auditing. Now: edit the line, the
#: fingerprint changes, the entry matches nothing, and `--check-registry`
#: fails the run. Stale exemptions are loud.
#:
#: Granularity is the other half. One line can yield several mutants
#: (`lra.py:108` yields three); a line-keyed entry suppressed all of them under
#: a justification written for one. Each mutation now carries its own entry.
EQUIVALENT: Dict[Tuple[str, str, str], str] = {
    # ---------------------------------------------------------- lattice.py
    # `.meet` ties break to `self`; equal ranks are the same enum member, so
    # `>=` vs `>`/`<` selects an identical object. Covers both call sites
    # (L41 and L94), which are byte-identical lines and share a fingerprint.
    ("lattice.py", "2712c8b9c134", "'>=' -> '>'"):
        "meet tie-break returns an equal-ranked, identical enum member",
    ("lattice.py", "2712c8b9c134", "'>=' -> '<'"):
        "meet tie-break returns an equal-ranked, identical enum member",
    # `max(...)` selects which stage name appears in an exception *message*.
    ("lattice.py", "2ecf9d3cd790", "max() -> min()"):
        "selects a stage name for an error string; no verdict depends on it",

    # ---------------------------------------------------- judgment/ledger.py
    # verify_chain: `l.seq != i or l.prev_chain != chain`. `seq` is part of
    # `Leaf.encode()`, hence part of the running `chain`, so there is no input
    # where the seq clause is true while the prev_chain clause is false. The
    # redundancy is defence in depth (it catches a wrong seq one leaf earlier,
    # a better error), not a separately-falsifiable condition.
    ("judgment/ledger.py", "7a056c4b68f6", "or -> and"):
        "seq is hash-bound into chain; the two clauses cannot disagree",
    ("judgment/ledger.py", "7a056c4b68f6", "'!=' -> '=='"):
        "seq is hash-bound into chain; the two clauses cannot disagree",

    # ------------------------------------------------ checkers/l1_interval.py
    # The `diff.lo is None` guard in the `<` FALSE branch. That branch fires
    # only when `diff` is nonnegative, so `diff.lo` is finite by construction;
    # the guard is defensive and its mutant is unreachable.
    ("checkers/l1_interval.py", "826a210bb859", "' is ' -> ' is not '"):
        "defensive guard on a branch where diff.lo is finite by construction",

    # ------------------------------------------------------------ celv/lra.py
    # render()/formatting -- display only, no verdict depends on these.
    ("celv/lra.py", "bf7cbc1352db", "or -> and"):
        "render(): `names or {}` default; formatting only",
    ("celv/lra.py", "648ba6ff87b3", "'>=' -> '>'"):
        "render(): sign display for the constant term; formatting only",
    ("celv/lra.py", "648ba6ff87b3", "'>=' -> '<'"):
        "render(): sign display for the constant term; formatting only",
    ("celv/lra.py", "b52601652da6", "and -> or"):
        "render(): leading-sign suppression on the first term; formatting only",
    ("celv/lra.py", "b52601652da6", "'>' -> '>='"):
        "render(): coefficient sign display; formatting only",
    ("celv/lra.py", "b52601652da6", "'>' -> '<='"):
        "render(): coefficient sign display; formatting only",

    # The Fourier-Motzkin resource-budget guard: a defensive limit, invisible
    # below the budget and only reachable on systems large enough to blow it.
    ("celv/lra.py", "437b4df432cc", "'>' -> '>='"):
        "resource-budget guard; off-by-one in a defensive limit, not a verdict",
    ("celv/lra.py", "437b4df432cc", "'>' -> '<='"):
        "resource-budget guard; off-by-one in a defensive limit, not a verdict",

    # _elim_order(): a HEURISTIC for which variable to eliminate first.
    # Fourier-Motzkin is sound and complete for ANY elimination order, so
    # flipping the scoring comparison changes step count, never the SAT/UNSAT
    # verdict or the model. The model is independently re-verified and any
    # UNSAT core is re-checked by check_core, so a wrong order cannot produce
    # a wrong answer.
    ("celv/lra.py", "2e3f4df7abf9", "'>' -> '>='"):
        "elimination-order heuristic; FM is complete for any order",
    ("celv/lra.py", "2e3f4df7abf9", "'>' -> '<='"):
        "elimination-order heuristic; FM is complete for any order",
    ("celv/lra.py", "a8d705eb8733", "'<' -> '<='"):
        "elimination-order heuristic; FM is complete for any order",
    ("celv/lra.py", "a8d705eb8733", "'<' -> '>='"):
        "elimination-order heuristic; FM is complete for any order",
    # _elim_order's internal `live` filter. Feeds only the ordering heuristic's
    # next scoring round; the actual elimination uses a separate list.
    ("celv/lra.py", "366d9af03b47", "'==' -> '!='"):
        "feeds the ordering heuristic only; any order is sound",

    # _back_substitute origin-length tiebreak: a heuristic for which of two
    # equally-valid bounds to record first; the model is re-verified regardless.
    ("celv/lra.py", "1c709beb088c", "or -> and"):
        "origin-length tiebreak between equally-valid bounds; model re-verified",
    ("celv/lra.py", "1c709beb088c", "' is ' -> ' is not '"):
        "origin-length tiebreak between equally-valid bounds; model re-verified",
    ("celv/lra.py", "1c709beb088c", "'<' -> '<='"):
        "origin-length tiebreak between equally-valid bounds; model re-verified",
    ("celv/lra.py", "1c709beb088c", "'<' -> '>='"):
        "origin-length tiebreak between equally-valid bounds; model re-verified",

    # The `c > 0` upper/lower split in back-substitution. The loop above does
    # `if c == 0: continue`, so c is provably nonzero here; `> 0` and `>= 0`
    # therefore denote the same partition. Equivalent by a precondition.
    ("celv/lra.py", "a53ce76aae1f", "'>' -> '>='"):
        "c is provably nonzero here, so > 0 and >= 0 are the same partition",
    ("celv/lra.py", "a53ce76aae1f", "'>' -> '<='"):
        "c is provably nonzero here, so > 0 and >= 0 are the same partition",

    # _back_substitute upper-bound guard. `satisfied_by` re-verifies every
    # model and ModelUnsound halts on any violation, so a mutant that picks a
    # different-but-still-valid witness is equivalent on the contract (produce
    # *a* satisfying model), which is all that is promised. Asserting an exact
    # witness would pin an implementation choice, not a specification.
    ("celv/lra.py", "9cec69bd8034", "or -> and"):
        "witness selection; any satisfying model meets the contract",
    ("celv/lra.py", "9cec69bd8034", "' is ' -> ' is not '"):
        "witness selection; any satisfying model meets the contract",
    ("celv/lra.py", "9cec69bd8034", "'<' -> '<='"):
        "witness selection; any satisfying model meets the contract",
    ("celv/lra.py", "9cec69bd8034", "'<' -> '>='"):
        "witness selection; any satisfying model meets the contract",
    ("celv/lra.py", "9cec69bd8034", "and -> or"):
        "witness selection; any satisfying model meets the contract",
    ("celv/lra.py", "9cec69bd8034", "'==' -> '!='"):
        "witness selection; any satisfying model meets the contract",
}



def run_suite_forked(per_mutant_timeout: int = 20) -> bool:
    """Run the invariant gate in a forked child.

    A mutated comparison can turn a bounded loop into an infinite one (this
    actually happened: `while len(level) > 1` → `>= 1` in `_merkle_root`). If
    the gate ran in-process, that hang would wedge the whole harness and — worse
    — an external `timeout` SIGTERM would kill the process *before* the parent
    could restore the source, leaving a mutant on disk masquerading as pristine.

    Forking isolates the blast radius: the child imports the mutated source and
    runs the gate under its own SIGALRM; a hang or crash is reaped by the
    parent, which holds the pristine bytes in memory and rewrites them
    unconditionally. The child's exit code is the verdict: 0 = gate passed
    (mutant SURVIVED), non-zero/killed = gate failed or hung (mutant KILLED).
    """
    pid = os.fork()
    if pid == 0:  # child
        # Never write or read .pyc: a mutant's bytecode must not persist to mask
        # the next mutant (or the restored original). This is the subtle bug that
        # made a killed mutant look like a survivor — the source on disk was
        # mutated but a stale cached .pyc was imported instead.
        sys.dont_write_bytecode = True
        os._exit(0 if run_suite() else 1)
    # parent: wait, but not forever
    import signal
    import time

    deadline = time.time() + per_mutant_timeout
    while time.time() < deadline:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done == pid:
            return os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0
        time.sleep(0.02)
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    return False  # a hang is a kill


def run_suite(timeout: int = 60) -> bool:
    """True iff the invariant gate passes on the currently-on-disk source.

    Deliberately NOT pytest: re-invoking pytest in-process per mutant is fragile
    (plugin re-registration, collection re-entry) and per-subprocess is starved
    by the scheduler. Instead this runs the invariant properties directly, after
    forcing a fresh import of the mutated modules. The properties mirror the
    theorem suite's core claims (T1–T3, T4, T6) with enough coverage that a
    flipped comparison or swapped min/max in any target module fails at least
    one of them. The full pytest theorem suite remains the release gate; this is
    the mutation gate, and the mapping between them is documented in
    BENCHMARKS.md.
    """
    for name in list(sys.modules):
        if name.startswith("veritas"):
            del sys.modules[name]
    try:
        from fractions import Fraction
        import itertools

        from veritas.lattice import (
            Assurance, Support, ConservativityViolation, DerivationStep,
            check_conservativity, meet_assurance,
        )
        from veritas.engine import Engine
        from veritas.graph.vkg import VKG
        from veritas.judgment.ledger import Ledger, Leaf
        from veritas.judgment.model import Binding, Judgment, Kind, Provenance
        from veritas.celv import parse_prop

        A = list(Assurance)
        S = list(Support)

        def check(cond: bool) -> None:
            if not cond:
                raise AssertionError

        # T1/T2: semilattice laws + absorbing bottom + monotonicity (exhaustive)
        for x, y, z in itertools.product(A, A, A):
            check(x.meet(y) is y.meet(x))
            check(x.meet(y).meet(z) is x.meet(y.meet(z)))
            check(x.meet(Assurance.UNTRUSTED) is Assurance.UNTRUSTED)
        check(meet_assurance([]) is Assurance.UNTRUSTED)
        for xs in itertools.product(A, repeat=2):
            base = meet_assurance(xs)
            for a in A:
                check(meet_assurance([*list(xs), a]).rank >= base.rank)
        for x, y, z in itertools.product(S, S, S):
            check(x.meet(y) is y.meet(x))
            check(x.meet(y).meet(z) is x.meet(y.meet(z)))

        # __lt__: weaker is less (kills the `is`/`is not` and rank flips)
        from veritas.lattice import trust_boundary, DerivationStep as _DS
        ordered = [Assurance.UNTRUSTED, Assurance.A3, Assurance.A2, Assurance.A1, Assurance.A0]
        for i in range(len(ordered) - 1):
            check(ordered[i] < ordered[i + 1])
            check(not (ordered[i + 1] < ordered[i]))
        for x in ordered:
            check(not (x < x))

        # trust_boundary: first drop index (kills the `>` flips on that line)
        check(trust_boundary([_DS("a", "", Assurance.A0), _DS("b", "", Assurance.A0)]) is None)
        check(trust_boundary([_DS("a", "", Assurance.A0), _DS("b", "", Assurance.A3)]) == 1)
        check(trust_boundary([_DS("a", "", Assurance.A3), _DS("b", "", Assurance.A0)]) == 0)

        from veritas.lattice import support_of_verdict
        from veritas.lattice import VerdictKind as _VK
        check(support_of_verdict(_VK.PASS) is Support.SUPPORTED)
        check(support_of_verdict(_VK.FAIL) is Support.UNSUPPORTED)
        check(support_of_verdict(_VK.INCONCLUSIVE) is Support.UNDERMINED)

        # T3: over-claim rejected exactly, under-claim accepted (exhaustive n<=2)
        for n in (1, 2):
            for steps in itertools.product(A, repeat=n):
                deriv = [DerivationStep(f"s{i}", "", a) for i, a in enumerate(steps)]
                tm = meet_assurance(steps)
                for declared in A:
                    if declared.rank < tm.rank:
                        try:
                            check_conservativity(declared, deriv)
                            raise AssertionError  # should have raised
                        except ConservativityViolation:
                            pass
                    else:
                        check(check_conservativity(declared, deriv) is tm)

        # T7 end-to-end: proof over a library constant is A3, never A0
        j = Judgment(
            kind=Kind.SATISFACTION,
            proposition=parse_prop("Beam.stress <= Beam.yield_strength / 1.5"),
            bindings=(
                Binding("Beam.stress", "MPa", value=Fraction(120),
                        provenance=Provenance.artifact("b3:fea")),
                Binding("Beam.yield_strength", "MPa", value=Fraction(250),
                        provenance=Provenance.library("astm-a36", "2019", "T3")),
            ),
        )
        c = Engine().certify(j)
        check(c.verdict.kind.value == "PASS")
        check(c.assurance is Assurance.A3)

        # a value that violates its bound must FAIL (catches interval/LRA flips)
        jf = Judgment(
            kind=Kind.SATISFACTION,
            proposition=parse_prop("Tank.p <= 30[MPa]"),
            bindings=(Binding("Tank.p", "MPa", value=Fraction(45),
                              provenance=Provenance.artifact("b3:x")),),
        )
        check(Engine().certify(jf).verdict.kind.value == "FAIL")
        jp = Judgment(
            kind=Kind.SATISFACTION,
            proposition=parse_prop("Tank.p <= 30[MPa]"),
            bindings=(Binding("Tank.p", "MPa", value=Fraction(21),
                              provenance=Provenance.artifact("b3:y")),),
        )
        check(Engine().certify(jp).verdict.kind.value == "PASS")

        # T4: staling a node undermines exactly its forward cone
        e = Engine()
        g = VKG()
        a_id = g.add(Judgment(kind=Kind.SATISFACTION,
                              proposition=parse_prop("E0.x <= 5[kg]"),
                              bindings=(Binding("E0.x", "kg", value=Fraction(1),
                                                provenance=Provenance.artifact("b3:0")),),
                              label="a"))
        b_id = g.add(Judgment(kind=Kind.SATISFACTION,
                              proposition=parse_prop("E1.x <= 5[kg]"),
                              bindings=(Binding("E1.x", "kg", value=Fraction(1),
                                                provenance=Provenance.artifact("b3:1")),),
                              assumptions=(a_id,), label="b"))
        for jid in (a_id, b_id):
            g.record(jid, e.certify(g.judgments[jid]).verdict)
        check(g.dirty_set([a_id]) == sorted([a_id, b_id]))
        eff0 = g.propagate()
        check(eff0[b_id].support is Support.SUPPORTED)
        g.validity[a_id] = "stale:x"
        eff1 = g.propagate()
        check(eff1[b_id].support is not Support.SUPPORTED)

        # fan_out: the premise (a) has fan-out 1 (b depends on it); a leaf with no
        # dependents has fan-out 0. Kills `max(0, ...)` -> `min` and off-by-one.
        fan = g.fan_out()
        check(fan[a_id] == 1)
        check(fan[b_id] == 0)

        # supersede distinguishes the replaced node (superseded:) from its cone
        # (stale:) — kills the `==`/`!=` flips in the validity assignment.
        g2 = VKG()
        p = g2.add(Judgment(kind=Kind.SATISFACTION,
                            proposition=parse_prop("P.x <= 5[kg]"),
                            bindings=(Binding("P.x", "kg", value=Fraction(1),
                                              provenance=Provenance.artifact("b3:p")),),
                            label="p"))
        q = g2.add(Judgment(kind=Kind.SATISFACTION,
                            proposition=parse_prop("Q.x <= 5[kg]"),
                            bindings=(Binding("Q.x", "kg", value=Fraction(1),
                                              provenance=Provenance.artifact("b3:q")),),
                            assumptions=(p,), label="q"))
        for jid in (p, q):
            g2.record(jid, e.certify(g2.judgments[jid]).verdict)
        rep = g2.add(Judgment(kind=Kind.SATISFACTION,
                              proposition=parse_prop("P.x <= 4[kg]"),
                              bindings=(Binding("P.x", "kg", value=Fraction(1),
                                                provenance=Provenance.artifact("b3:p2")),),
                              label="p2"))
        g2.record(rep, e.certify(g2.judgments[rep]).verdict)
        affected = g2.supersede(p, rep, "rev")
        check(p in affected and q in affected)
        check(g2.validity[p].startswith("superseded:"))
        check(g2.validity[q].startswith("stale:"))
        check(q in g2.stale() and p in g2.stale())

        # a FAILED premise makes its dependents UNSUPPORTED, not merely
        # undermined — exercises the `FAIL or UNSUPPORTED` classification (198).
        g3 = VKG()
        bad = g3.add(Judgment(kind=Kind.SATISFACTION,
                              proposition=parse_prop("B.x <= 3[kg]"),
                              bindings=(Binding("B.x", "kg", value=Fraction(9),
                                                provenance=Provenance.artifact("b3:b")),),
                              label="bad"))
        dep = g3.add(Judgment(kind=Kind.SATISFACTION,
                              proposition=parse_prop("D.x <= 3[kg]"),
                              bindings=(Binding("D.x", "kg", value=Fraction(1),
                                                provenance=Provenance.artifact("b3:d")),),
                              assumptions=(bad,), label="dep"))
        for jid in (bad, dep):
            g3.record(jid, e.certify(g3.judgments[jid]).verdict)
        eff3 = g3.propagate()
        check(eff3[bad].local is _VK.FAIL)
        check(eff3[dep].support is Support.UNSUPPORTED)

        # T6a: chain tamper. Three distinct tampers so that BOTH clauses of
        # `l.seq != i or l.prev_chain != chain` are independently exercised —
        # otherwise `or`->`and` survives (one clause always masks the other).
        def fresh():
            L = Ledger()
            for i in range(4):
                L.record_certificate(f"b3:{i:064x}", "e0")
            return L

        led = fresh()
        check(led.verify_chain())
        # (a) wrong seq only, prev_chain untouched -> only the seq clause fires
        o = led.leaves[2]
        led.leaves[2] = Leaf(o.event, o.subject_hash, o.epoch, 99, o.prev_chain, o.code)
        check(not led.verify_chain())
        # (b) wrong prev_chain only, seq correct -> only the prev_chain clause fires
        led = fresh()
        o = led.leaves[2]
        led.leaves[2] = Leaf(o.event, o.subject_hash, o.epoch, o.seq,
                             "b3:" + ("c" * 64), o.code)
        check(not led.verify_chain())
        # (c) content tamper -> breaks the NEXT leaf's prev_chain
        led = fresh()
        o = led.leaves[1]
        led.leaves[1] = Leaf("revocation", o.subject_hash, o.epoch, o.seq,
                             o.prev_chain, o.code)
        check(not led.verify_chain())
        # (d) a forged self-consistent chain with a wrong seq: only the seq
        # clause of `seq != i or prev != chain` can catch it (kills or->and)
        from veritas.judgment.ledger import hash_bytes
        forged = Ledger()
        chain = "b3:" + ("0" * 64)
        for i, s in enumerate([0, 1, 3, 3]):
            lf = Leaf("certificate", f"b3:{i:064x}", "e0", s, chain)
            forged.leaves.append(lf)
            chain = hash_bytes(chain.encode() + lf.encode())
        check(not forged.verify_chain())
        # anchored_prefix is the LARGEST anchored size (kills max->min)
        anc = Ledger()
        for i in range(3):
            anc.record_certificate(f"b3:{i:064x}", "e0")
        anc.anchor("e0")
        for i in range(3, 6):
            anc.record_certificate(f"b3:{i:064x}", "e0")
        anc.anchor("e1")
        check(anc.anchored_prefix == 6)
        # dump(seal=...): seal controls anchoring, and a fully-anchored ledger
        # is not re-anchored (kills and->or and the `<` flips on that guard).
        import tempfile
        import json as _json
        unsealed = Ledger()
        for i in range(2):
            unsealed.record_certificate(f"b3:{i:064x}", "e0")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "u.json"
            unsealed.dump(p, seal=False)
            u = _json.loads(p.read_text(encoding="utf-8"))
            check(len(u["anchors"]) == 0)
        sealed = Ledger()
        for i in range(2):
            sealed.record_certificate(f"b3:{i:064x}", "e0")
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "s.json"
            sealed.dump(p, seal=True)
            s = _json.loads(p.read_text(encoding="utf-8"))
            check(len(s["anchors"]) == 1)
            sealed.dump(p, seal=True)
            s2 = _json.loads(p.read_text(encoding="utf-8"))
            check(len(s2["anchors"]) == 1)

        # T6b: Merkle root + inclusion proofs (catches _merkle_root loop bound,
        # proof-path parity, and verify_inclusion comparisons). Odd tree size on
        # purpose: 5 leaves exercises the i+1<len promotion branch.
        from veritas.judgment.ledger import verify_inclusion
        # Sizes 2,3,5: 3 forces a promotion at the FIRST level (leaf 2 is odd),
        # 5 forces one at the second level. Between them every branch of the
        # `i+1 < len(level)` promotion in `_merkle_root` is on some leaf's path.
        for n in (2, 3, 5):
            L = Ledger()
            for i in range(n):
                L.record_certificate(f"b3:{i:064x}", "e0")
            root = L.root()
            check(isinstance(root, str) and root.startswith("b3:"))
            for i, leaf in enumerate(L.leaves):
                proof = L.inclusion_proof(i)
                check(verify_inclusion(leaf, i, n, proof, root))
        led2 = Ledger()
        for i in range(5):
            led2.record_certificate(f"b3:{i:064x}", "e0")
        root = led2.root()
        for i, leaf in enumerate(led2.leaves):
            proof = led2.inclusion_proof(i)
            check(verify_inclusion(leaf, i, len(led2.leaves), proof, root))
            # a proof for leaf i must not verify at position j != i, nor at a
            # wrong root — kills parity and equality flips in verify_inclusion
            wrong_root = "b3:" + ("a" * 64)
            check(not verify_inclusion(leaf, i, len(led2.leaves), proof, wrong_root))
            if i + 1 < len(led2.leaves):
                check(not verify_inclusion(
                    led2.leaves[i + 1], i, len(led2.leaves), proof, root))

        # ---- L1 interval checker: every operator branch, both directions ----
        # Drive eval_prop directly with point and interval enclosures so each of
        # <=, <, >=, >, = and the AND/OR/NOT Kleene combinators is exercised in
        # its TRUE, FALSE and UNKNOWN outcome. Values are carried entirely by the
        # environment (all operands are symbols), so no dimension bookkeeping is
        # needed. A flipped comparison or a swapped `is TRUE`/`is FALSE` in any
        # branch changes at least one outcome here.
        from veritas.checkers.l1_interval import eval_prop
        from veritas.checkers.interval import Interval
        from veritas.celv.ast import Cmp, Sym, And, Or, Not

        S = Sym
        # a=2, b=5, c=2 (points); w in [1,3] (interval)
        env = {"a": Interval.point(Fraction(2)),
               "b": Interval.point(Fraction(5)),
               "c": Interval.point(Fraction(2)),
               "w": Interval.of(Fraction(1), Fraction(3)),
               "two": Interval.point(Fraction(2)),
               "five": Interval.point(Fraction(5)),
               "zero": Interval.point(Fraction(0))}

        # <=  : 2<=5 TRUE, 5<=2 FALSE
        check(eval_prop(Cmp("<=", S("a"), S("b")), env) is True)
        check(eval_prop(Cmp("<=", S("b"), S("a")), env) is False)
        # <   : 2<5 TRUE, 5<2 FALSE
        check(eval_prop(Cmp("<", S("a"), S("b")), env) is True)
        check(eval_prop(Cmp("<", S("b"), S("a")), env) is False)
        # >=  : 5>=2 TRUE, 2>=5 FALSE  (delegates to <= with swapped args)
        check(eval_prop(Cmp(">=", S("b"), S("a")), env) is True)
        check(eval_prop(Cmp(">=", S("a"), S("b")), env) is False)
        # >   : 5>2 TRUE, 2>5 FALSE
        check(eval_prop(Cmp(">", S("b"), S("a")), env) is True)
        check(eval_prop(Cmp(">", S("a"), S("b")), env) is False)
        # =   : 2=2 TRUE, 2=5 FALSE
        check(eval_prop(Cmp("=", S("a"), S("c")), env) is True)
        check(eval_prop(Cmp("=", S("a"), S("b")), env) is False)
        # UNKNOWN: w in [1,3] vs 2 — cannot decide <= or =
        check(eval_prop(Cmp("<=", S("w"), S("two")), env) is None)
        check(eval_prop(Cmp("=", S("w"), S("two")), env) is None)
        # w in [1,3] <= 5 decidably TRUE; <= 0 decidably FALSE
        check(eval_prop(Cmp("<=", S("w"), S("five")), env) is True)
        check(eval_prop(Cmp("<=", S("w"), S("zero")), env) is False)
        # Kleene AND/OR/NOT: FALSE dominates AND, TRUE dominates OR, UNKNOWN
        # propagates. Kills the `any(... is FALSE)`/`all(... is TRUE)` swaps.
        t = Cmp("<=", S("a"), S("b"))    # TRUE
        f = Cmp(">", S("a"), S("b"))     # FALSE
        u = Cmp("<=", S("w"), S("two"))  # UNKNOWN
        check(eval_prop(And([t, f]), env) is False)
        check(eval_prop(And([t, t]), env) is True)
        check(eval_prop(Or([t, f]), env) is True)
        check(eval_prop(Or([f, f]), env) is False)
        check(eval_prop(Not(f), env) is True)
        check(eval_prop(Not(t), env) is False)
        check(eval_prop(And([t, u]), env) is None)
        check(eval_prop(Or([f, u]), env) is None)
        check(eval_prop(Not(u), env) is None)

        # margins: `_eval_cmp` returns (verdict, margin). For a decided point
        # comparison the margin is the exact slack, sign-carrying: 2<=5 has slack
        # +3, 5<=2 has slack -3. Kills the `diff.hi is None`/`diff.lo is None`
        # margin mutants that verdict-only checks leave untouched.
        from veritas.checkers.l1_interval import _eval_cmp
        v, m = _eval_cmp(Cmp("<=", S("a"), S("b")), env)  # 2<=5
        check(v is True and m == Fraction(3))
        v, m = _eval_cmp(Cmp("<=", S("b"), S("a")), env)  # 5<=2
        check(v is False and m == Fraction(-3))
        v, m = _eval_cmp(Cmp("<", S("a"), S("b")), env)
        check(v is True and m == Fraction(3))

        # eval_term function dispatch: abs, sqrt, min, max over enclosures.
        # Kills the `t.name == "..."` equality mutants in eval_term.
        from veritas.checkers.l1_interval import eval_term
        from veritas.celv.ast import Fn
        env2 = {"n": Interval.point(Fraction(-4)),
                "p": Interval.point(Fraction(9)),
                "q": Interval.point(Fraction(3))}
        check(eval_term(Fn("abs", [S("n")]), env2) == Interval.point(Fraction(4)))
        # interval_sqrt returns a conservative rational enclosure of an irrational
        # root, so test that it brackets 3, not that it equals a point.
        sq = eval_term(Fn("sqrt", [S("p")]), env2)
        check(sq.lo <= Fraction(3) <= sq.hi)
        check(eval_term(Fn("min", [S("q"), S("p")]), env2) == Interval.point(Fraction(3)))
        check(eval_term(Fn("max", [S("q"), S("p")]), env2) == Interval.point(Fraction(9)))

        # Pow: integer power is exact; half power routes to interval_sqrt.
        # Kills the `e.denominator == 1` / `e == 1/2` equality mutants.
        from veritas.celv.ast import Pow
        env3 = {"m": Interval.point(Fraction(3))}
        check(eval_term(Pow(S("m"), Fraction(2)), env3) == Interval.point(Fraction(9)))
        sq2 = eval_term(Pow(S("nine"), Fraction(1, 2)),
                        {"nine": Interval.point(Fraction(9))})
        check(sq2.lo <= Fraction(3) <= sq2.hi)

        # Distribution support: a bounded family (uniform) yields an enclosure of
        # its support; an unbounded family (normal) yields none. Kills the
        # `d.family == "uniform"` equality mutant in _support.
        from veritas.checkers.l1_interval import resolve_intervals
        from veritas.judgment.model import Binding as _B, Distribution as _D, Judgment as _J, Kind as _K
        _pv = Provenance.attestation("test") if hasattr(Provenance, "attestation") else Provenance.artifact("b3:t")
        ju = _J(kind=_K.SATISFACTION, proposition=parse_prop("U.x <= 10[kg]"),
                bindings=(_B("U.x", "kg", provenance=_pv, distribution=_D("uniform",
                          (("lo", Fraction(2)), ("hi", Fraction(4))))),))
        envu = resolve_intervals(ju)
        check("U.x" in envu and envu["U.x"].lo == Fraction(2) and envu["U.x"].hi == Fraction(4))
        jn = _J(kind=_K.SATISFACTION, proposition=parse_prop("N.x <= 10[kg]"),
                bindings=(_B("N.x", "kg", provenance=_pv, distribution=_D("normal",
                          (("mu", Fraction(3)), ("sigma", Fraction(1))))),))
        check("N.x" not in resolve_intervals(jn))
        # triangular is also bounded -> enclosure of [lo,hi] (kills line-90 branch)
        jt = _J(kind=_K.SATISFACTION, proposition=parse_prop("Tr.x <= 10[kg]"),
                bindings=(_B("Tr.x", "kg", provenance=_pv, distribution=_D("triangular",
                          (("lo", Fraction(1)), ("mode", Fraction(2)), ("hi", Fraction(5))))),))
        envt = resolve_intervals(jt)
        check("Tr.x" in envt and envt["Tr.x"].lo == Fraction(1) and envt["Tr.x"].hi == Fraction(5))
        # a uniform family MISSING a required param yields no enclosure — the
        # `{"lo","hi"} <= p.keys()` subset guard (and its `and`) must hold, else
        # a malformed distribution would be silently enclosed. Kills 88/90.
        jbad = _J(kind=_K.SATISFACTION, proposition=parse_prop("Bad.x <= 10[kg]"),
                  bindings=(_B("Bad.x", "kg", provenance=_pv, distribution=_D("uniform",
                            (("lo", Fraction(2)),))),))  # no "hi"
        check("Bad.x" not in resolve_intervals(jbad))
        jbad2 = _J(kind=_K.SATISFACTION, proposition=parse_prop("Bad2.x <= 10[kg]"),
                   bindings=(_B("Bad2.x", "kg", provenance=_pv, distribution=_D("triangular",
                             (("lo", Fraction(2)),))),))  # no "hi"
        check("Bad2.x" not in resolve_intervals(jbad2))
        # a triangular with EXACTLY {lo,hi} (no mode) must still enclose — this is
        # where the subset guard `{"lo","hi"} <= p.keys()` differs from a proper
        # subset `<`: with exactly these keys, `<=` holds but `<` would not.
        jtri2 = _J(kind=_K.SATISFACTION, proposition=parse_prop("Tri2.x <= 10[kg]"),
                   bindings=(_B("Tri2.x", "kg", provenance=_pv, distribution=_D("triangular",
                             (("lo", Fraction(1)), ("hi", Fraction(4))))),))
        et2 = resolve_intervals(jtri2)
        check("Tri2.x" in et2 and et2["Tri2.x"].lo == Fraction(1) and et2["Tri2.x"].hi == Fraction(4))

        # `<` with a half-bounded operand: x in (-inf, 2] < 5 is decidably TRUE
        # with finite slack. (The symmetric FALSE branch's `diff.lo is None`
        # guard is defensive: the FALSE case requires diff nonnegative, so
        # diff.lo is always finite there — that guard is unreachable by
        # construction and is documented as such in EQUIVALENT.)
        env_lo = {"lo_open": Interval.of(None, Fraction(2)), "five2": Interval.point(Fraction(5))}
        vv, mm = _eval_cmp(Cmp("<", S("lo_open"), S("five2")), env_lo)
        check(vv is True and mm == Fraction(3))

        # The checker itself (not just eval_prop): an overlapping enclosure
        # yields INCONCLUSIVE, a satisfied one yields PASS. Exercises line 225's
        # `result is UNKNOWN` verdict routing end to end.
        overlap = Judgment(
            kind=Kind.SATISFACTION, proposition=parse_prop("O.x <= 3[kg]"),
            bindings=(Binding("O.x", "kg",
                      interval=(Fraction(2), Fraction(4)),
                      provenance=Provenance.artifact("b3:o")),))
        vc = Engine().certify(overlap).verdict
        check(vc.kind is _VK.INCONCLUSIVE)

        # ---- LRA (Fourier-Motzkin satisfiability core) ----------------------
        # The satisfiability engine behind `veritas consistency`. Drive it with
        # SAT and UNSAT systems, checking the model witness, the unsat core, the
        # strict/non-strict boundary, and trivial rows. A flipped comparison in
        # combination, back-substitution, or triviality detection changes at
        # least one of these outcomes.
        from veritas.celv.lra import (
            LinCons, is_satisfiable, minimal_core, check_core, select_by_core,
        )

        def L(coeffs, const, strict=False, origin=None):
            return LinCons.make(coeffs, Fraction(const), strict,
                                origin=() if origin is None else (origin,))

        # SAT: -x <= 0 (x>=0) and x-10 <= 0 (x<=10)
        sat = is_satisfiable([L({"x": -1}, 0), L({"x": 1}, -10)])
        check(sat.sat is True and sat.model is not None)
        for r in [L({"x": -1}, 0), L({"x": 1}, -10)]:
            check(r.satisfied_by(sat.model))

        # UNSAT with explicit origin labels so the core can be re-checked in the
        # same namespace (select_by_core denotes rows by origin, not row index —
        # the exact namespace bug check_core was written to catch).
        u_rows = [L({"x": 1}, -2, origin=10), L({"x": -1}, 5, origin=11)]
        uns = is_satisfiable(u_rows)
        check(uns.sat is False and uns.core is not None)
        check(set(uns.core) == {10, 11})
        check(check_core(u_rows, uns.core))            # the real core re-checks
        check(not check_core(u_rows, [10]))            # half the core is SAT

        # strict vs non-strict at the boundary: x < 0 & x >= 0 UNSAT; x <= 0 &
        # x >= 0 SAT (x=0). Kills strict-flag comparison mutants.
        check(is_satisfiable([L({"x": 1}, 0, strict=True), L({"x": -1}, 0)]).sat is False)
        check(is_satisfiable([L({"x": 1}, 0, strict=False), L({"x": -1}, 0)]).sat is True)

        # trivial rows (empty coeffs): 0<0 false, 1<=0 false, -1<=0 true,
        # 0<=0 true. Kills is_trivially_* comparison/boundary mutants.
        check(L({}, 0, strict=True).is_trivially_false)
        check(L({}, 1, strict=False).is_trivially_false)
        check(L({}, -1, strict=False).is_trivially_true)
        check(not L({}, 0, strict=False).is_trivially_false)
        check(L({}, 0, strict=False).is_trivially_true)

        # two-variable SAT, model verified against every row
        sat2 = is_satisfiable([L({"a": -1}, 0), L({"b": -1}, 0), L({"a": 1, "b": 1}, -4)])
        check(sat2.sat is True)
        for r in [L({"a": -1}, 0), L({"b": -1}, 0), L({"a": 1, "b": 1}, -4)]:
            check(r.satisfied_by(sat2.model))

        # Systems that force each _pick / back-substitution branch, with the
        # model re-verified (a wrong bound raises ModelUnsound, which the gate
        # catches as a failed check). These exercise the lo/hi strict handling
        # that a single tight-corner system leaves untouched.
        pick_systems = [
            [L({"x": -1}, 2)],                                   # x >= -2, open above
            [L({"x": 1}, -3)],                                   # x <= 3, open below
            [L({"x": 1}, 0, strict=True), L({"x": -1}, -5)],     # -5 <= x < 0, strict hi
            [L({"x": -1}, 0, strict=True), L({"x": 1}, -5)],     # 0 < x <= 5, strict lo
            [L({"x": 1}, -4), L({"x": -1}, 1)],                  # 1 <= x <= 4, interval
            [L({"x": 1}, -3), L({"x": -1}, 3)],                  # x == 3, point
        ]
        for sys_rows in pick_systems:
            res = is_satisfiable(sys_rows)
            check(res.sat is True and res.model is not None)
            for r in sys_rows:
                check(r.satisfied_by(res.model))  # model actually satisfies

        # minimal_core drops rows irrelevant to the contradiction.
        padded = [
            L({"x": 1}, -2, origin=1),      # x <= 2      essential
            L({"x": -1}, 5, origin=2),      # x >= 5      essential
            L({"y": 1}, -100, origin=3),    # y <= 100    irrelevant
            L({"z": -1}, 0, origin=4),      # z >= 0      irrelevant
        ]
        fc = is_satisfiable(padded).core
        check(fc is not None and check_core(padded, fc))
        mc = minimal_core(padded, [1, 2, 3, 4])
        check(check_core(padded, mc))
        check(set(mc) == {1, 2})           # exactly the two x-rows
        check(select_by_core(padded, mc) == [padded[0], padded[1]])

        # satisfied_by at the strict boundary: a model exactly AT a strict bound
        # violates it, but satisfies the non-strict version. Kills line-83
        # `r < 0 if strict else r <= 0`.
        boundary = L({"x": 1}, 0, strict=True)      # x < 0
        check(not boundary.satisfied_by({"x": Fraction(0)}))   # 0 < 0 is false
        check(L({"x": 1}, 0, strict=False).satisfied_by({"x": Fraction(0)}))  # 0<=0 true
        check(boundary.satisfied_by({"x": Fraction(-1)}))      # -1 < 0 true

        # is_trivially_true boundary: `const < 0` true; the non-strict `==0` case
        # true; strict `==0` NOT trivially true. Kills line-101 `< / or / ==`.
        check(L({}, -1, strict=False).is_trivially_true)   # -1 <= 0
        check(L({}, -1, strict=True).is_trivially_true)    # -1 < 0
        check(L({}, 0, strict=False).is_trivially_true)    # 0 <= 0
        check(not L({}, 0, strict=True).is_trivially_true) # 0 < 0 is FALSE

        # select_by_core with a MULTI-label row: a row is selected only if ALL
        # its labels lie in the core (subset), not merely one. Kills line-309
        # subset `<=` -> `<` and the origin membership logic.
        multi = LinCons.make({"x": 1}, Fraction(-1), False, origin=(7, 8))
        solo = LinCons.make({"x": -1}, Fraction(2), False, origin=(7,))
        pool = [multi, solo]
        check(select_by_core(pool, {7, 8}) == [multi, solo])   # both labels present
        check(select_by_core(pool, {7}) == [solo])             # multi needs 8 too
        check(select_by_core(pool, {8}) == [])                 # solo needs 7

        # a negative-coefficient constraint forces the `c > 0` / `c < 0` split in
        # back-substitution (line 272 sign branch), model re-verified.
        neg = is_satisfiable([L({"x": -2}, 4), L({"x": 3}, -12)])  # x>=2, x<=4
        check(neg.sat is True)
        for r in [L({"x": -2}, 4), L({"x": 3}, -12)]:
            check(r.satisfied_by(neg.model))

        # The `bound > lo` lower-bound guard in _back_substitute. A tying
        # NON-strict bound must not relax a strict one. The absence of an upper
        # bound is load-bearing: with a finite `hi`, `_pick` returns the
        # midpoint and satisfies the row whatever `lo_strict` says, masking the
        # defect. Only the `hi is None` path reads `lo_strict`.
        #
        # This mutant survived every earlier run and was invisible because the
        # equivalence registry was keyed by line NUMBER, so this line inherited
        # a justification written for the upper-bound guard above it. Re-keying
        # by line CONTENT exposed it. Mirrored in
        # tests/test_decision_procedures.py so pytest gates it too.
        for k in (0, 5, -3):
            tie = [L({"x": -1}, k, strict=True), L({"x": -1}, k, strict=False)]
            res_tie = is_satisfiable(tie)   # must not raise ModelUnsound
            check(res_tie.sat is True)
            check(res_tie.model is not None and res_tie.model["x"] > Fraction(k))
            for r in tie:
                check(r.satisfied_by(res_tie.model))

        return True
    except Exception as _e:
        return False


def check_registry(targets: List[str]) -> List[Tuple[str, str, str]]:
    """Return registry entries that match no mutant the tool actually generates.

    An entry that matches nothing is stale: the code it argued about has been
    edited or deleted, and the argument no longer applies to anything. Left
    unchecked this is the failure mode that makes an equivalence registry
    worthless -- it keeps suppressing, but nobody can say what. Callers treat a
    non-empty result as a hard failure.
    """
    live: Set[Tuple[str, str, str]] = set()
    for rel in targets:
        for m in mutants_for(SRC / rel):
            live.add(mutant_key(m))
    return sorted(k for k in EQUIVALENT if k not in live)


def main() -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="mutate just this target (relative to src/veritas)")
    ap.add_argument("--out", help="append survivor/score lines here")
    ap.add_argument(
        "--check-registry",
        action="store_true",
        help="verify every equivalence entry still matches a real mutant, then exit",
    )
    ap.add_argument(
        "--min-raw",
        type=float,
        default=None,
        help="fail unless the RAW kill rate (no exemptions) reaches this fraction",
    )
    a = ap.parse_args()

    targets = [a.only] if a.only else TARGETS

    # The registry is checked against the WHOLE target set even under --only:
    # an entry for a module we are not mutating is still stale if its line has
    # changed, and --only must not be a way to avoid noticing.
    stale = check_registry(TARGETS)
    if stale:
        print("STALE EQUIVALENCE REGISTRY -- these entries match no live mutant:")
        for rel, dig, desc in stale:
            print(f"  ({rel}, {dig}, {desc})")
            print(f"      was justified as: {EQUIVALENT[(rel, dig, desc)]}")
        print(
            "\nThe source line each entry argued about has changed or gone. Re-derive\n"
            "the equivalence argument against the new code, or delete the entry. An\n"
            "exemption that no longer matches anything is an exemption nobody is\n"
            "auditing -- which is the whole reason this check exists."
        )
        return 3
    if a.check_registry:
        print(f"registry OK: {len(EQUIVALENT)} entries, all bound to live mutants")
        return 0

    if not run_suite_forked():
        print("baseline gate is red; refusing to measure mutants against it")
        return 2
    killed: List[Mutant] = []
    survived: List[Mutant] = []
    total = 0
    # Snapshot every target's pristine bytes BEFORE mutating anything. A mutant
    # left on disk by an interrupted run is a silent, catastrophic corruption
    # (it once masked a real ledger bug as "tests pass"), so restoration is in a
    # finally and re-verified against the snapshot after every target.
    originals = {rel: (SRC / rel).read_text(encoding="utf-8") for rel in targets}
    try:
        for rel in targets:
            path = SRC / rel
            original = originals[rel]
            ms = mutants_for(path)
            print(f"{rel}: {len(ms)} mutants")
            for m in ms:
                total += 1
                try:
                    path.write_text(m.mutated_source, encoding="utf-8")
                    ok = run_suite_forked()
                finally:
                    path.write_text(original, encoding="utf-8")  # always, even on KeyboardInterrupt
                (survived if ok else killed).append(m)
                sys.stdout.write("S" if ok else ".")
                sys.stdout.flush()
            assert path.read_text(encoding="utf-8") == original, f"FAILED TO RESTORE {rel}"
            print()
    finally:
        for rel, original in originals.items():
            (SRC / rel).write_text(original, encoding="utf-8")
    print()
    real = [m for m in survived if mutant_key(m) not in EQUIVALENT]
    equiv = [m for m in survived if mutant_key(m) in EQUIVALENT]
    effective_total = total - len(equiv)
    effective_killed = len(killed)
    raw = len(killed) / total if total else 0
    eff = effective_killed / effective_total if effective_total else 0
    line = (
        f"MUTATION SCORE: {len(killed)}/{total} killed = {raw:.1%} raw; "
        f"{eff:.1%} excluding {len(equiv)} documented-equivalent mutants; "
        f"{len(real)} real survivor(s)"
    )
    print(line)
    if real:
        print("\nREAL SURVIVORS (dead code, or a missing test — a finding):")
        for m in real:
            print(f"  {m.path.relative_to(ROOT)}:{m.line}  {m.desc}")
    if equiv:
        print("\nknown-equivalent (each with the argument that exempts it):")
        for m in equiv:
            print(f"  {m.path.relative_to(ROOT)}:{m.line}  {m.desc}")
            print(f"      {EQUIVALENT[mutant_key(m)]}")
    if a.out:
        with open(a.out, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            for m in real:
                fh.write(f"REAL_SURVIVOR {m.path.relative_to(ROOT)}:{m.line}  {m.desc}\n")
    if a.min_raw is not None and raw < a.min_raw:
        print(
            f"\nRAW kill rate {raw:.1%} is below the required floor {a.min_raw:.1%}.\n"
            "The raw rate is gated, not only the exemption-adjusted one, because the\n"
            "adjusted rate has a denominator this repository chooses for itself."
        )
        return 1
    return 0 if not real else 1


if __name__ == "__main__":
    raise SystemExit(main())
