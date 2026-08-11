"""
The long-context pre-filter — how this scales to a real programme, honestly.

Checking a requirement set for contradictions is pairwise in the worst case. At
40 requirements that is nothing. At 12,000 — a real aircraft programme — the
O(n²) SMT calls are the whole cost, and almost all of them are between statements
that share no quantity and could not possibly conflict.

A long-context model can hold can hold the entire specification at once and
propose *which pairs are worth deciding*. That is a search heuristic, not a
verdict, and the distinction is the entire design:

    model:   unsound and fast   — proposes candidate pairs, may miss some
    Solver:  sound and slower   — decides every pair it is given, misses none

A false positive from the heuristic costs one SMT call. A false negative costs a
**missed contradiction**, which is exactly the failure this product exists to
prevent. So the pre-filter is not allowed to lie about what it skipped:

* every run reports `completeness`, which is `EXHAUSTIVE` or `HEURISTIC`;
* in `HEURISTIC` mode the certificate-facing summary says how many pairs were
  *never examined*, in those words;
* the deterministic **symbol-overlap** filter runs first and independently. Any
  pair sharing a free symbol is examined regardless of what the model said, so the
  model can only ever *add* pairs to a sound baseline, never remove one. The model's
  contribution is the pairs that conflict through a shared physical quantity
  under two different names — which is the class of defect that costs money and
  the class a symbol filter cannot see.

The result is a system whose worst case is "we did the sound thing more slowly"
rather than "we quietly stopped looking".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Any, Dict, Optional, Sequence, Set, Tuple

from .client import ModelClient, Part
from .schemas import PREFILTER_SCHEMA

SYSTEM = (
    "You are a search heuristic in front of a theorem prover. You do not decide "
    "anything; you shortlist.\n"
    "Given a numbered list of engineering requirements, return pairs that could "
    "constrain THE SAME PHYSICAL QUANTITY and therefore might contradict — especially "
    "pairs that use different names, different units, or different levels of assembly "
    "for the same thing ('bus dry mass' vs 'structure + avionics + harness mass').\n"
    "Rules:\n"
    "1. Recall matters far more than precision. A wrong pair costs one solver call. A "
    "missed pair costs a missed defect. When unsure, include it.\n"
    "2. `a` and `b` are the integer indices shown in the list.\n"
    "3. Do not state whether the pair actually conflicts. That is not your job and you "
    "would be overruled."
)

#: Above this many requirements the exhaustive pairwise sweep stops being free.
EXHAUSTIVE_LIMIT = 120


@dataclass
class PrefilterResult:
    pairs: Tuple[Tuple[int, int], ...] = ()
    #: "EXHAUSTIVE" — every pair will be decided. "HEURISTIC" — some were skipped.
    completeness: str = "EXHAUSTIVE"
    n_statements: int = 0
    total_pairs: int = 0
    from_symbol_overlap: int = 0
    from_model: int = 0
    unexamined: int = 0
    error: str = ""
    usage: Dict[str, Any] = field(default_factory=dict)

    @property
    def reduction(self) -> float:
        return 1.0 - (len(self.pairs) / self.total_pairs) if self.total_pairs else 0.0

    def declaration(self) -> str:
        """The sentence that must appear next to any result derived from this."""
        if self.completeness == "EXHAUSTIVE":
            return (
                f"Search was EXHAUSTIVE: all {self.total_pairs} statement pairs were decided "
                f"by the solver. No pair was skipped."
            )
        return (
            f"Search was HEURISTIC: {len(self.pairs)} of {self.total_pairs} pairs were decided "
            f"by the solver ({self.from_symbol_overlap} selected by deterministic symbol "
            f"overlap, {self.from_model} added by the model pre-filter). "
            f"{self.unexamined} pairs were NEVER EXAMINED and no claim is made about them. "
            f"Run with --exhaustive to remove this caveat at O(n^2) cost."
        )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "completeness": self.completeness,
            "n_statements": self.n_statements,
            "total_pairs": self.total_pairs,
            "examined_pairs": len(self.pairs),
            "unexamined": self.unexamined,
            "from_symbol_overlap": self.from_symbol_overlap,
            "from_model": self.from_model,
            "reduction": round(self.reduction, 4),
            "declaration": self.declaration(),
            "error": self.error,
            "usage": self.usage,
        }


def symbol_overlap_pairs(symbol_sets: Sequence[Set[str]]) -> Set[Tuple[int, int]]:
    """The sound baseline: any two statements sharing a free symbol.

    Deterministic, no model, no network. This runs whether or not a model is
    available, which is why an unavailable model degrades recall of *aliased*
    conflicts and nothing else.
    """
    out: Set[Tuple[int, int]] = set()
    for i, j in combinations(range(len(symbol_sets)), 2):
        if symbol_sets[i] & symbol_sets[j]:
            out.add((i, j))
    return out


def prefilter(
    client: Optional[ModelClient],
    statements: Sequence[str],
    symbol_sets: Sequence[Set[str]],
    *,
    exhaustive: bool = False,
) -> PrefilterResult:
    n = len(statements)
    total = n * (n - 1) // 2
    res = PrefilterResult(n_statements=n, total_pairs=total)

    if exhaustive or n <= EXHAUSTIVE_LIMIT:
        res.pairs = tuple(combinations(range(n), 2))
        res.completeness = "EXHAUSTIVE"
        res.from_symbol_overlap = len(res.pairs)
        return res

    base = symbol_overlap_pairs(symbol_sets)
    res.from_symbol_overlap = len(base)
    selected: Set[Tuple[int, int]] = set(base)

    if client is not None and client.live:
        listing = "\n".join(f"[{i}] {s}" for i, s in enumerate(statements))
        reply = client.generate(
            SYSTEM, [Part(text=listing)], schema=PREFILTER_SCHEMA, thinking_budget=-1
        )
        res.usage = reply.usage.as_dict(client.config.model)
        if reply.ok:
            obj = reply.json()
            if isinstance(obj, dict) and isinstance(obj.get("candidate_pairs"), list):
                for raw in obj["candidate_pairs"]:
                    if not isinstance(raw, dict):
                        continue
                    try:
                        a, b = int(raw["a"]), int(raw["b"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if a == b or not (0 <= a < n and 0 <= b < n):
                        continue
                    selected.add((min(a, b), max(a, b)))
            else:
                res.error = "pre-filter reply did not match schema; using symbol overlap only"
        else:
            res.error = reply.error

    res.pairs = tuple(sorted(selected))
    res.from_model = len(selected) - len(base)
    res.completeness = "HEURISTIC"
    res.unexamined = total - len(res.pairs)
    return res
