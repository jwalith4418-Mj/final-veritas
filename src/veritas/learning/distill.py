"""
The learning plane (`veritas distill`).

The strategic observation this module answers: a verification substrate that
only *executes* is replaceable by anyone with the spec; a substrate that
*accumulates* is not. Every infrastructure company that became unremovable owns
a compounding asset that grows with use. For VERITAS that asset is precisely
two corpora, and this module is the machine that grows them:

  1. **Coverage motifs** — the anonymised *shapes* of sentences the fleet could
     not read, ranked by frequency. Each motif is a candidate pattern for the
     formalizer corpus. Coverage is the declared existential metric
     (kill-signal 1); this is the loop that moves it, and each customer's
     unread sentences make the fleet better for the next customer.
  2. **Contradiction archetypes** — the structural signatures of real
     contradictions (which relation pair, same or cross unit, value-vs-bound or
     bound-vs-bound), with all numbers, names and values removed. These are the
     "engineering failure signatures" a competitor with unlimited capital
     cannot reproduce, because they emerge from usage, not from code.

Placement in the trust architecture — this matters more than the features:

  * **Off the verdict path, by construction.** Nothing here feeds a checker at
    runtime. A distilled motif becomes a corpus `Pattern` only through the same
    door everything else enters the trusted plane: a human attests it, and the
    N-version machinery still requires independent agreement on every sentence
    the new pattern reads. Distillation proposes; it never judges. If this
    module is deleted, every certificate VERITAS has ever emitted is unchanged.
  * **Anonymised at the shape level.** Numbers become `<NUM>`, recognised units
    become `<UNIT>`, capitalised identifiers become `<NAME>`. What leaves the
    customer's site is a grammar fact ("someone phrases upper bounds as
    'X is capped at N unit'"), not an engineering fact.
  * **Deterministic and dependency-free**, like everything else in the plane,
    so the distillation itself is replayable and disputable.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

from ..celv.dimensions import UNIT_REGISTRY

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
_CORE_LINE_RE = re.compile(
    r"^\s*-\s*(?P<sym>[\w.]+)\s*(?P<op>=|<=|>=|<|>)\s*(?P<num>[\d./-]+)\[(?P<unit>[^\]]+)\]"
)


def _shape(sentence: str) -> str:
    """Abstract a sentence to its motif: numbers, units and names removed."""
    s = sentence.strip()
    s = _NUM_RE.sub("<NUM>", s)
    tokens = s.split()
    out: List[str] = []
    for t in tokens:
        bare = t.strip(".,;:()")
        if bare in UNIT_REGISTRY:
            out.append(t.replace(bare, "<UNIT>"))
        elif bare[:1].isupper() and len(bare) > 1 and not bare.isupper() and out:
            # mid-sentence capitalised identifier: an entity name, not grammar
            out.append(t.replace(bare, "<NAME>"))
        else:
            out.append(t)
    return " ".join(out)


@dataclass(frozen=True)
class Motif:
    shape: str
    count: int


@dataclass(frozen=True)
class Archetype:
    """A contradiction's structure with everything proprietary removed."""

    relation: str  # e.g. ">= vs <=", "= vs <="
    cross_unit: bool
    arity: int  # statements in the minimal core
    count: int = 1

    @property
    def key(self) -> Tuple[str, bool, int]:
        return (self.relation, self.cross_unit, self.arity)


@dataclass
class DistillReport:
    runs: int = 0
    statements_seen: int = 0
    statements_formalised: int = 0
    motifs: List[Motif] = field(default_factory=list)
    archetypes: List[Archetype] = field(default_factory=list)

    @property
    def coverage(self) -> float:
        return (
            self.statements_formalised / self.statements_seen
            if self.statements_seen
            else 0.0
        )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "runs": self.runs,
            "statements_seen": self.statements_seen,
            "statements_formalised": self.statements_formalised,
            "coverage": round(self.coverage, 4),
            "coverage_motifs": [
                {"shape": m.shape, "count": m.count} for m in self.motifs
            ],
            "contradiction_archetypes": [
                {
                    "relation": a.relation,
                    "cross_unit": a.cross_unit,
                    "core_size": a.arity,
                    "count": a.count,
                }
                for a in self.archetypes
            ],
        }


def _archetype_of(core_lines: Sequence[str]) -> Archetype | None:
    parsed = []
    for line in core_lines:
        m = _CORE_LINE_RE.match(line)
        if m:
            parsed.append((m.group("op"), m.group("unit")))
    if len(parsed) < 2:
        return None
    ops = " vs ".join(sorted(op for op, _ in parsed))
    units = {u for _, u in parsed}
    return Archetype(relation=ops, cross_unit=len(units) > 1, arity=len(parsed))


def distill(metrics: Iterable[Dict[str, Any]]) -> DistillReport:
    r = DistillReport()
    shapes: Counter = Counter()
    arch: Counter = Counter()
    arch_obj: Dict[Tuple[str, bool, int], Archetype] = {}
    for m in metrics:
        r.runs += 1
        r.statements_seen += int(m.get("statements_seen", 0))
        r.statements_formalised += int(m.get("statements_formalised", 0))
        for s in m.get("unformalisable_statements", []) + m.get("unread_statements", []):
            shapes[_shape(s)] += 1
        for core in m.get("contradiction_cores", []):
            a = _archetype_of(core)
            if a is not None:
                arch[a.key] += 1
                arch_obj[a.key] = a
    r.motifs = [Motif(s, c) for s, c in shapes.most_common()]
    r.archetypes = sorted(
        (
            Archetype(a.relation, a.cross_unit, a.arity, count=c)
            for k, c in arch.items()
            for a in (arch_obj[k],)
        ),
        key=lambda a: (-a.count, a.relation),
    )
    return r


def distill_paths(paths: Sequence[Path]) -> DistillReport:
    return distill(json.loads(p.read_text(encoding="utf-8")) for p in paths)


def render_report(r: DistillReport) -> str:
    lines = [
        "DISTILLATION — what these runs can teach the platform",
        "-" * 70,
        f"runs: {r.runs}   statements: {r.statements_seen}   "
        f"coverage: {r.coverage:.0%}",
        "",
        "Coverage motifs (anonymised shapes the fleet could not read;",
        "each is a candidate corpus pattern — UNTRUSTED until a human",
        "attests it, and N-version agreement still applies after that):",
    ]
    if not r.motifs:
        lines.append("  (none — every statement was read or agreed on)")
    for m in r.motifs[:12]:
        lines.append(f"  {m.count:>4}x  {m.shape}")
    lines += [
        "",
        "Contradiction archetypes (structure only; no numbers, names or",
        "values leave the site — a grammar of how requirements go wrong):",
    ]
    if not r.archetypes:
        lines.append("  (none recorded)")
    for a in r.archetypes[:12]:
        xu = "cross-unit" if a.cross_unit else "same-unit"
        lines.append(f"  {a.count:>4}x  {a.relation}  ({xu}, core of {a.arity})")
    lines += [
        "",
        "Why this exists: execution is copyable; accumulation is not. Every",
        "customer's unread sentences and contradiction structures make the",
        "platform measurably better for the next customer, while the verdict",
        "path stays deterministic and untouched. Deleting this module changes",
        "no certificate ever emitted — that asymmetry is the design.",
    ]
    return "\n".join(lines)
