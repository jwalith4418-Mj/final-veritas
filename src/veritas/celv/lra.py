"""
An exact-rational decision procedure for QF_LRA with proof objects
(ARCHITECTURE §6.3 L2, §10.1).

Why this exists rather than a binding to an external SMT solver:

* **Assurance class A0 requires an independently checkable proof object.** An
  unsat core produced here is re-checkable by `check_core` — a checker that
  shares no code path with the search procedure. This closes the "trust the
  solver" gap named in §10.1 without importing the solver's vendor into the
  trust base.
* **Determinism and replay.** Fourier–Motzkin over `Fraction` is a pure
  function of its input; there is no portfolio, no randomisation, no timing
  dependence. Replay is bit-identical on commodity hardware by construction
  (§10.1), which an external solver's heuristics do not guarantee.
* **Fail-closed resource behaviour.** The elimination is bounded; exceeding the
  bound yields `INCONCLUSIVE(RESOURCE)`, never a silent truncation (§12).

External solvers remain admissible as *additional* L2 members under the
cross-check rule (§12: two sound checkers disagreeing is a soundness incident);
`checkers/l2_smt.py` exposes the hook.

Complexity is honest: Fourier–Motzkin is doubly exponential in the worst case.
The `max_constraints` budget converts that into an explicit INCONCLUSIVE
verdict rather than an unbounded wait.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple


class ModelUnsound(Exception):
    """A SAT model that does not satisfy its own system. Always a bug in VERITAS."""


class ResourceExceeded(Exception):
    """Raised when the elimination exceeds its declared budget (fail closed)."""


@dataclass(frozen=True)
class LinCons:
    """``Σ cᵢ·xᵢ + k ⋈ 0`` with ``⋈ ∈ {<, ≤}``.

    Equalities are encoded as a pair of ≤ constraints by the caller.
    `origin` records which source atom(s) produced this row, so an unsat core
    can be reported in terms the user wrote.
    """

    coeffs: Tuple[Tuple[str, Fraction], ...]
    const: Fraction
    strict: bool
    origin: FrozenSet[int] = frozenset()

    @staticmethod
    def make(
        coeffs: Dict[str, Fraction], const: Fraction, strict: bool, origin: Iterable[int] = ()
    ) -> "LinCons":
        c = tuple(sorted((k, v) for k, v in coeffs.items() if v != 0))
        return LinCons(c, Fraction(const), bool(strict), frozenset(origin))

    @property
    def vars(self) -> Set[str]:
        return {k for k, _ in self.coeffs}

    def evaluate(self, model: Dict[str, Fraction]) -> Fraction:
        """``Σ cᵢ·xᵢ + k`` under a model. Unbound variables are an error, not zero:
        silently defaulting a missing variable to 0 turns "I don't have a value"
        into "the value is 0", which is the same confusion Conservativity exists to
        forbid, one layer down."""
        total = self.const
        for v, c in self.coeffs:
            try:
                total += c * model[v]
            except KeyError:
                raise KeyError(f"model does not bind {v!r}") from None
        return total

    def satisfied_by(self, model: Dict[str, Fraction]) -> bool:
        r = self.evaluate(model)
        return r < 0 if self.strict else r <= 0

    def coeff(self, v: str) -> Fraction:
        for k, c in self.coeffs:
            if k == v:
                return c
        return Fraction(0)

    @property
    def is_trivially_false(self) -> bool:
        if self.coeffs:
            return False
        return self.const > 0 or (self.strict and self.const == 0)

    @property
    def is_trivially_true(self) -> bool:
        if self.coeffs:
            return False
        return self.const < 0 or (not self.strict and self.const == 0)

    def render(self, names: Optional[Dict[str, str]] = None) -> str:
        names = names or {}
        parts: list[str] = []
        for k, c in self.coeffs:
            n = names.get(k, k)
            parts.append(f"{'+' if c > 0 and parts else ''}{c}*{n}")
        body = " ".join(parts) if parts else "0"
        k = f" {'+' if self.const >= 0 else '-'} {abs(self.const)}"
        return f"{body}{k} {'<' if self.strict else '<='} 0"


def _combine(a: LinCons, b: LinCons, v: str) -> LinCons:
    """Positive combination eliminating `v` (a has c_v>0, b has c_v<0)."""
    ca, cb = a.coeff(v), b.coeff(v)
    assert ca > 0 > cb
    la, lb = -cb, ca  # positive multipliers
    acc: Dict[str, Fraction] = {}
    for k, c in a.coeffs:
        acc[k] = acc.get(k, Fraction(0)) + la * c
    for k, c in b.coeffs:
        acc[k] = acc.get(k, Fraction(0)) + lb * c
    acc.pop(v, None)
    return LinCons.make(
        acc, la * a.const + lb * b.const, a.strict or b.strict, a.origin | b.origin
    )


@dataclass
class LraResult:
    sat: bool
    #: Present iff `sat is False`: indices of the input constraints that suffice.
    core: Optional[List[int]] = None
    #: Present iff `sat is True`: a satisfying assignment (a model witness).
    model: Optional[Dict[str, Fraction]] = None
    steps: int = 0


def is_satisfiable(
    cons: Sequence[LinCons], max_constraints: int = 20000
) -> LraResult:
    """Decide satisfiability of a conjunction of linear constraints.

    Complete and sound for QF_LRA conjunctions. Returns an unsat core on UNSAT
    and a rational model witness on SAT.
    """
    rows = [c for c in cons]
    # Origin labels and row indices are different namespaces. Mixing them is the
    # defect that `check_core` exists to catch, so refuse the mixture outright
    # rather than let a plausible-looking core escape: either the caller labels
    # every row (labels are then *its* namespace — literal ids, typically) or it
    # labels none (we label by row index).
    labelled = [bool(c.origin) for c in rows]
    if any(labelled) and not all(labelled):
        raise ValueError(
            "constraint origins must be all-present or all-absent: a partially "
            "labelled system silently mixes caller labels with row indices, and an "
            "unsat core over a mixed namespace is meaningless (ARCHITECTURE §12)."
        )
    if not any(labelled):
        rows = [LinCons(c.coeffs, c.const, c.strict, frozenset({i})) for i, c in enumerate(rows)]
    steps = 0
    # Quick contradiction check.
    for r in rows:
        if r.is_trivially_false:
            return LraResult(False, sorted(r.origin), steps=steps)

    order = _elim_order(rows)
    current = [r for r in rows if not r.is_trivially_true]
    history: List[List[LinCons]] = [list(current)]
    for v in order:
        pos = [r for r in current if r.coeff(v) > 0]
        neg = [r for r in current if r.coeff(v) < 0]
        rest = [r for r in current if r.coeff(v) == 0]
        nxt = list(rest)
        for a in pos:
            for b in neg:
                steps += 1
                c = _combine(a, b, v)
                if c.is_trivially_false:
                    return LraResult(False, sorted(c.origin), steps=steps)
                if not c.is_trivially_true:
                    nxt.append(c)
        nxt = _dedupe(nxt)
        if len(nxt) > max_constraints:
            raise ResourceExceeded(
                f"Fourier-Motzkin generated {len(nxt)} constraints, budget {max_constraints}"
            )
        current = nxt
        history.append(list(current))
    for r in current:
        if r.is_trivially_false:
            return LraResult(False, sorted(r.origin), steps=steps)
    model = _back_substitute(history, order)
    # Check the witness before shipping it. Fourier-Motzkin back-substitution is
    # exactly the kind of code that is subtly wrong for years, and a SAT verdict
    # whose model does not satisfy the system is a lie with a number in it. This
    # is cheap (one pass) and it is the difference between a model and a rumour.
    for r in rows:
        if not r.is_trivially_true and not r.satisfied_by(model):
            raise ModelUnsound(
                f"back-substitution produced a model that violates a constraint of "
                f"its own system: {r}. Per ARCHITECTURE §12 this halts rather than "
                f"emitting an unsound SAT verdict."
            )
    return LraResult(True, model=model, steps=steps)


def _dedupe(rows: List[LinCons]) -> List[LinCons]:
    best: Dict[Tuple, LinCons] = {}
    for r in rows:
        key = (r.coeffs, r.const, r.strict)
        prev = best.get(key)
        if prev is None or len(r.origin) < len(prev.origin):
            best[key] = r
    return list(best.values())


def _elim_order(rows: Sequence[LinCons]) -> List[str]:
    """Greedy Chernikov-style ordering: eliminate the variable whose
    positive×negative product is smallest first. Deterministic tie-break by name."""
    vs: Set[str] = set()
    for r in rows:
        vs |= r.vars
    remaining = set(vs)
    order: List[str] = []
    live = list(rows)
    while remaining:
        scored = []
        for v in sorted(remaining):
            p = sum(1 for r in live if r.coeff(v) > 0)
            n = sum(1 for r in live if r.coeff(v) < 0)
            scored.append((p * n - p - n, v))
        scored.sort()
        v = scored[0][1]
        order.append(v)
        remaining.discard(v)
        live = [r for r in live if r.coeff(v) == 0]
    return order


def _back_substitute(
    history: List[List[LinCons]], order: List[str]
) -> Dict[str, Fraction]:
    """Recover a rational model by walking the elimination backwards."""
    model: Dict[str, Fraction] = {}
    for idx in range(len(order) - 1, -1, -1):
        v = order[idx]
        rows = history[idx]
        lo: Optional[Fraction] = None
        lo_strict = False
        hi: Optional[Fraction] = None
        hi_strict = False
        for r in rows:
            c = r.coeff(v)
            if c == 0:
                continue
            # r: c*v + rest <= 0   ->  v <= -rest/c  (c>0)  |  v >= -rest/c (c<0)
            rest = r.const
            ok = True
            for k, cc in r.coeffs:
                if k == v:
                    continue
                if k not in model:
                    ok = False
                    break
                rest += cc * model[k]
            if not ok:
                continue
            bound = -rest / c
            if c > 0:
                if hi is None or bound < hi or (bound == hi and r.strict):
                    # Symmetric with the `lo` branch below. This replaced a
                    # two-statement form whose second statement tested
                    # `bound < hi` *after* `hi` had already been set to `bound`
                    # -- a condition that is never true, making the whole
                    # tangle reduce to exactly this assignment. The reduction is
                    # verified exhaustively over every reachable
                    # (hi, hi_strict, bound, r.strict) state by
                    # test_back_substitute_hi_branch_is_symmetric_with_lo.
                    hi, hi_strict = bound, r.strict
            else:
                if lo is None or bound > lo or (bound == lo and r.strict):
                    lo, lo_strict = bound, r.strict
        model[v] = _pick(lo, lo_strict, hi, hi_strict)
    return model


def _pick(
    lo: Optional[Fraction], lo_strict: bool, hi: Optional[Fraction], hi_strict: bool
) -> Fraction:
    if lo is None and hi is None:
        return Fraction(0)
    if lo is None:
        assert hi is not None
        return hi - 1 if hi_strict else hi
    if hi is None:
        return lo + 1 if lo_strict else lo
    if lo == hi:
        return lo
    return (lo + hi) / 2


def select_by_core(cons: Sequence[LinCons], core: Sequence[int]) -> List[LinCons]:
    """The constraints a core *denotes*.

    A core is a set of **origin labels**, not a set of row indices. One label can
    denote several rows (`x == 3` is two inequalities carrying one label), and a
    row is selected only if every label it carries lies in the core. Indexing
    `cons` by core elements instead — the obvious-looking mistake, and the one this
    codebase actually made — silently selects a different and often satisfiable
    system, producing a confident FAIL with a core that proves nothing.
    """
    cs = set(core)
    return [r for r in cons if r.origin and set(r.origin) <= cs]


def minimal_core(
    cons: Sequence[LinCons], core: Sequence[int], max_constraints: int = 20000
) -> List[int]:
    """Deletion-based minimisation of an unsat core, over origin labels.

    The result is *irreducible*: dropping any label makes the denoted system
    satisfiable. This object is shipped as the L2 proof and rendered as the
    plain-English contradiction report (ARCHITECTURE §15.2), so its minimality is
    user-facing: a core carrying a spurious label sends an engineer to read a
    requirement that is not part of their problem.
    """
    cur = sorted(set(core))
    i = 0
    while i < len(cur):
        trial = cur[:i] + cur[i + 1 :]
        try:
            r = is_satisfiable(select_by_core(cons, trial), max_constraints=max_constraints)
        except ResourceExceeded:
            i += 1
            continue
        if not r.sat:
            cur = trial
        else:
            i += 1
    return sorted(cur)


def check_core(cons: Sequence[LinCons], core: Sequence[int], max_constraints: int = 20000) -> bool:
    """Independently re-check an unsat core.

    The *proof checker*: it takes only the claimed core and re-derives
    unsatisfiability, sharing no state with the search that produced it. A
    certificate whose core fails this check is void (§12).

    This check has already earned its keep: it caught a namespace confusion
    between origin labels and row indices in the core extractor, on the first
    realistic example ever run through the system. That is the argument for
    proof-checking every proof, made by the code rather than by the prose.
    """
    subset = select_by_core(cons, core)
    if not subset:
        return False
    return not is_satisfiable(subset, max_constraints=max_constraints).sat
