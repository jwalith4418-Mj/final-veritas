"""
The Verified Knowledge Graph (ARCHITECTURE §3, §7.2, §11).

Documents are **views**, not the source of truth. The unit of tenancy is a
project graph: an ontology, provenance-bearing bindings, judgments, and evidence
objects, all content-addressed.

This module implements:
  * typed edges and their semantics (§3.2);
  * effective-verdict propagation as a meet over the dependency DAG (§7.2) —
    one `O(|V| + |E|)` pass;
  * the dirty set for incremental rechecking (§11.2) — forward reachability;
  * supersession / staleness propagation (§11.1), which uses the *same*
    reachability machinery rather than a special subsystem.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Iterable, List, Optional, Sequence, Set

from ..celv.dimensions import Dimension, lookup_unit
from ..judgment.model import EffectiveVerdict, Judgment, Verdict
from ..lattice import Support, VerdictKind, meet_support


class EdgeType(str, Enum):
    DEPENDS_ON = "depends_on"  # J2 ∈ Δ of J1 -> verdict + revocation propagation
    DISCHARGES = "discharges"  # evidence E claims to discharge assumption J
    REFINES = "refines"  # J1 is a stricter form of J2: ⟦J1⟧ ⊆ ⟦J2⟧
    CONTRADICTS = "contradicts"  # recorded UNSAT-core membership
    SUPERSEDES = "supersedes"  # versioning of bindings/judgments/standards


@dataclass(frozen=True)
class Edge:
    type: EdgeType
    src: str
    dst: str
    note: str = ""


class Cycle(Exception):
    """A dependency cycle. Judgments form a DAG; a cycle is a data defect and
    fails closed rather than being broken heuristically."""


@dataclass
class OntologyEntry:
    symbol: str
    unit: str
    description: str = ""
    entity: str = ""
    prop: str = ""

    @property
    def dimension(self) -> Dimension:
        return lookup_unit(self.unit).dimension


@dataclass
class Ontology:
    """Stable identifiers for entities/properties. Deliberately thin.

    ARCHITECTURE §3.1 note on cost: the ontology carries only what closure
    checking needs — a symbol, its unit, and its (entity, property) decomposition.
    Everything richer is a *profile* concern. This is the answer to "ontology
    maintenance becomes painful at scale": the core ontology is a units table
    with entity tags, and it is *derived from bindings*, not authored ahead of
    them (`Ontology.induce`).
    """

    entries: Dict[str, OntologyEntry] = field(default_factory=dict)

    def declare(self, symbol: str, unit: str, description: str = "") -> "Ontology":
        entity, _, prop = symbol.rpartition(".")
        self.entries[symbol] = OntologyEntry(symbol, unit, description, entity, prop)
        return self

    def entities(self) -> Dict[str, List[OntologyEntry]]:
        out: Dict[str, List[OntologyEntry]] = defaultdict(list)
        for e in self.entries.values():
            out[e.entity].append(e)
        return dict(out)

    def property_of(self, entity: str, prop: str) -> Optional[OntologyEntry]:
        return self.entries.get(f"{entity}.{prop}")

    @staticmethod
    def induce(judgments: Iterable[Judgment]) -> "Ontology":
        """Build the ontology *from the bindings actually used*.

        This inverts the usual order (author an ontology, then populate it) and
        is what keeps the VKG's marginal cost near zero for a new project.
        """
        o = Ontology()
        for j in judgments:
            for b in j.bindings:
                if b.symbol not in o.entries:
                    o.declare(b.symbol, b.unit, b.provenance.citation)
        return o


@dataclass
class VKG:
    """A project graph."""

    ontology: Ontology = field(default_factory=Ontology)
    judgments: Dict[str, Judgment] = field(default_factory=dict)
    edges: List[Edge] = field(default_factory=list)
    #: judgment id -> local verdict
    verdicts: Dict[str, Verdict] = field(default_factory=dict)
    #: judgment id -> validity epoch marker ("current" | "stale:<reason>")
    validity: Dict[str, str] = field(default_factory=dict)

    # -- construction ----------------------------------------------------

    def add(self, j: Judgment) -> str:
        jid = j.id
        self.judgments[jid] = j
        self.validity.setdefault(jid, "current")
        for b in j.bindings:
            if b.symbol not in self.ontology.entries:
                self.ontology.declare(b.symbol, b.unit, b.provenance.citation)
        for a in j.assumptions:
            self.edges.append(Edge(EdgeType.DEPENDS_ON, jid, a))
        return jid

    def link(self, t: EdgeType, src: str, dst: str, note: str = "") -> None:
        self.edges.append(Edge(t, src, dst, note))

    def record(self, jid: str, v: Verdict) -> None:
        self.verdicts[jid] = v

    # -- topology --------------------------------------------------------

    def _deps(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = defaultdict(list)
        for e in self.edges:
            if e.type is EdgeType.DEPENDS_ON:
                out[e.src].append(e.dst)
        return out

    def _rdeps(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = defaultdict(list)
        for e in self.edges:
            if e.type is EdgeType.DEPENDS_ON:
                out[e.dst].append(e.src)
        return out

    def topo_order(self) -> List[str]:
        """Dependencies first. Raises `Cycle` on a cyclic graph."""
        deps = self._deps()
        indeg: Dict[str, int] = {j: 0 for j in self.judgments}
        for src, ds in deps.items():
            for d in ds:
                if d in indeg:
                    indeg[src] = indeg.get(src, 0) + 1
        q = deque(sorted(j for j, k in indeg.items() if k == 0))
        order: List[str] = []
        rdeps = self._rdeps()
        indeg = dict(indeg)
        while q:
            n = q.popleft()
            order.append(n)
            for m in sorted(rdeps.get(n, ())):
                if m in indeg:
                    indeg[m] -= 1
                    if indeg[m] == 0:
                        q.append(m)
        if len(order) != len(self.judgments):
            missing = sorted(set(self.judgments) - set(order))
            raise Cycle(f"dependency cycle involving {missing[:4]}")
        return order

    # -- §7.2 propagation ------------------------------------------------

    def propagate(self) -> Dict[str, EffectiveVerdict]:
        """Effective verdicts as a meet over the dependency DAG. O(|V| + |E|)."""
        order = self.topo_order()
        deps = self._deps()
        eff: Dict[str, EffectiveVerdict] = {}
        for jid in order:
            local = self.verdicts.get(jid)
            local_kind = local.kind if local else VerdictKind.UNVERIFIABLE
            sups: List[Support] = []
            for d in deps.get(jid, ()):
                de = eff.get(d)
                if de is None:
                    sups.append(Support.UNDERMINED)  # unknown assumption: fail closed
                    continue
                # An assumption contributes its *effective* status, so a dead
                # premise three levels down still reaches the top.
                if de.local is VerdictKind.PASS and de.support is Support.SUPPORTED:
                    sups.append(Support.SUPPORTED)
                elif de.local is VerdictKind.FAIL or de.support is Support.UNSUPPORTED:
                    sups.append(Support.UNSUPPORTED)
                else:
                    sups.append(Support.UNDERMINED)
            if self.validity.get(jid, "current") != "current":
                sups.append(Support.UNDERMINED)
            eff[jid] = EffectiveVerdict(local_kind, meet_support(sups))
        return eff

    # -- §11.2 incremental engine ----------------------------------------

    def dirty_set(self, changed: Iterable[str]) -> List[str]:
        """Forward-reachable set from changed nodes: O(|affected|), not O(n).

        This is the single reason a one-constant change in a 10⁴-claim graph
        rechecks its cone in seconds instead of rechecking everything.
        """
        rdeps = self._rdeps()
        seen: Set[str] = set()
        q = deque(changed)
        while q:
            n = q.popleft()
            if n in seen:
                continue
            seen.add(n)
            for m in rdeps.get(n, ()):
                if m not in seen:
                    q.append(m)
        return sorted(seen)

    def judgments_using(self, symbol: str) -> List[str]:
        return sorted(
            jid for jid, j in self.judgments.items() if symbol in set(j.free_symbols)
        )

    # -- §11.1 supersession ----------------------------------------------

    def supersede(self, old_jid: str, new_jid: str, reason: str) -> List[str]:
        """Mark `old` superseded by `new` and stale its forward cone.

        Nothing is deleted: currency and history are different queries. The
        return value is the set of certificates that transition to STALE.
        """
        self.link(EdgeType.SUPERSEDES, new_jid, old_jid, reason)
        affected = self.dirty_set([old_jid])
        for a in affected:
            # "This claim was replaced" and "this claim's premise was replaced" are
            # different facts and prompt different actions: one is done, the other
            # is a re-check. Marking the whole cone `stale` collapses them.
            self.validity[a] = (
                f"superseded:{reason}" if a == old_jid else f"stale:{reason}"
            )
        return affected

    def stale(self) -> List[str]:
        return sorted(k for k, v in self.validity.items() if v != "current")

    # -- §3.2 contradiction edges ----------------------------------------

    def record_contradiction(self, core_ids: Sequence[str], note: str = "") -> None:
        for i, a in enumerate(core_ids):
            for b in core_ids[i + 1 :]:
                self.link(EdgeType.CONTRADICTS, a, b, note)

    # -- centrality (used by §8.3 attestation allocation) ------------------

    def fan_out(self) -> Dict[str, int]:
        """Number of judgments transitively depending on each judgment.

        ARCHITECTURE §8.3(3): "attestation effort is allocated by graph
        centrality, not uniformly." This is the function that decides where a
        human signature is worth buying.
        """
        return {jid: max(0, len(self.dirty_set([jid])) - 1) for jid in self.judgments}
