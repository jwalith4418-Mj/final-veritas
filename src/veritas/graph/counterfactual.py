"""
The counterfactual engine (ARCHITECTURE V4.2 §L6).

The VKG already had the primitives — dependency edges, dirty-set reachability,
supersession propagation. What it lacked was the *question interface* a fleet
operator actually needs:

    "If OpenSSL is revoked tonight, what fraction of my certified artifacts
     become invalid, in what order do I revalidate, and what does each one's
     trust degrade to in the meantime?"

`what_if` answers that **without mutating the graph**: it is a pure query over
a hypothetical revocation set, so it can be run speculatively (procurement
decisions, incident tabletop exercises) as well as reactively.

Semantics: every judgment forward-reachable from a hypothetically revoked node
via DEPENDS_ON/DISCHARGES/REFINES edges is *affected*. Its interim reading is
CONDITIONALLY_TRUSTED — usable, capped, queued — matching the lifecycle plane's
treatment of superseded frontier refs, so the reactive and speculative paths
cannot disagree about what a revocation means. Revalidation order is the
topological order restricted to the affected set: upstream first, so each
recheck runs against already-rechecked dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable, List, Tuple

from ..resilience.state import OperationalState
from .vkg import VKG


@dataclass(frozen=True)
class CounterfactualReport:
    revoked: Tuple[str, ...]
    #: judgment ids affected (excluding the revoked nodes themselves)
    affected: Tuple[str, ...]
    #: topologically ordered revalidation worklist (upstream first)
    revalidation_order: Tuple[str, ...]
    #: |affected| / |judgments|, exact
    blast_fraction: Fraction
    interim_state: OperationalState = OperationalState.CONDITIONALLY_TRUSTED

    @property
    def blast_radius(self) -> int:
        return len(self.affected)


def what_if(vkg: VKG, revoked: Iterable[str]) -> CounterfactualReport:
    """Pure counterfactual: which judgments lose standing if `revoked` fall?

    `revoked` may name judgment ids or graph node ids that appear as edge
    sources/destinations. Unknown ids contribute nothing (asking about a
    dependency the graph never recorded is answerable: blast radius zero).
    """
    revoked_t = tuple(sorted(set(revoked)))
    dirty = set(vkg.dirty_set(revoked_t))
    affected = dirty - set(revoked_t)

    order = tuple(j for j in vkg.topo_order() if j in affected)
    total = len(vkg.judgments) if vkg.judgments else 1
    return CounterfactualReport(
        revoked=revoked_t,
        affected=tuple(sorted(affected)),
        revalidation_order=order,
        blast_fraction=Fraction(len(affected), total),
    )


def rank_by_blast(vkg: VKG) -> List[Tuple[str, int]]:
    """Every node's blast radius, largest first — the fleet's concentration-of-
    risk view. The top entries are the dependencies whose compromise hurts most;
    they are where differential checking and shorter shelf lives buy the most
    risk reduction per unit cost (see scheduler.py)."""
    out = [(jid, what_if(vkg, [jid]).blast_radius) for jid in vkg.judgments]
    out.sort(key=lambda t: (-t[1], t[0]))
    return out
