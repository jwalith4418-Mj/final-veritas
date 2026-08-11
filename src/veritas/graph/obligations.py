"""
Coverage obligations — known unknowns, formally (ARCHITECTURE §3.3).

    Obligations(ontology, profile) \\ DischargedJudgments(graph) = MISSING_OBLIGATION

`MISSING_OBLIGATION` is a first-class finding, distinct from UNVERIFIABLE. Its
guarantee is exact and honest: *relative to the declared schema*, nothing
required is absent. Discovery of unknowns outside every declared schema is an
impossibility (§14.3); growing the schema corpus is the moat asset (§13.3) and
the mechanism is `ObligationSchema` + `distil_from_overrides`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..judgment.model import Kind
from .vkg import VKG


@dataclass(frozen=True)
class ObligationSchema:
    """A predicate over the ontology that *generates* required judgments.

    Example (ClaimIR/Space): "for every structural entity with operating ΔT > τ,
    a SATISFACTION judgment on thermal-expansion stress must exist and be
    discharged."

    `trigger` is a pure predicate over an entity's property table; it is data,
    not code, in the profile format — the callable here is the compiled form.
    """

    schema_id: str
    description: str
    #: entity property names that must all be present for the trigger to apply
    requires_properties: Tuple[str, ...]
    #: the kind of judgment the schema demands
    required_kind: Kind
    #: the property the required judgment must mention
    required_about: str
    #: pure predicate: (entity, {prop: value_or_None}) -> bool
    trigger: Callable[[str, Dict[str, Optional[Fraction]]], bool] = lambda e, p: True
    rationale: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "schema_id": self.schema_id,
            "description": self.description,
            "requires_properties": list(self.requires_properties),
            "required_kind": self.required_kind.value,
            "required_about": self.required_about,
            "rationale": self.rationale,
        }


@dataclass(frozen=True)
class MissingObligation:
    schema_id: str
    entity: str
    required_kind: str
    required_about: str
    explanation: str

    def as_dict(self) -> Dict[str, str]:
        return {
            "finding": "MISSING_OBLIGATION",
            "schema_id": self.schema_id,
            "entity": self.entity,
            "required_kind": self.required_kind,
            "required_about": self.required_about,
            "explanation": self.explanation,
        }


def _entity_values(graph: VKG, entity: str) -> Dict[str, Optional[Fraction]]:
    out: Dict[str, Optional[Fraction]] = {}
    for j in graph.judgments.values():
        for b in j.bindings:
            ent, _, prop = b.symbol.rpartition(".")
            if ent != entity:
                continue
            if b.value is not None:
                out[prop] = b.si_value
            elif b.interval is not None:
                iv = b.si_interval
                out[prop] = iv[1] if iv else None
            else:
                out.setdefault(prop, None)
    return out


def obligations(graph: VKG, schemas: Sequence[ObligationSchema]) -> List[MissingObligation]:
    """Compute the MISSING_OBLIGATION set. Deterministic; O(entities × schemas)."""
    ents = graph.ontology.entities()
    out: List[MissingObligation] = []
    for schema in sorted(schemas, key=lambda s: s.schema_id):
        for entity in sorted(ents):
            if not entity:
                continue
            props = _entity_values(graph, entity)
            if not all(p in props for p in schema.requires_properties):
                continue
            if not schema.trigger(entity, props):
                continue
            if _discharged(graph, entity, schema):
                continue
            out.append(
                MissingObligation(
                    schema.schema_id,
                    entity,
                    schema.required_kind.value,
                    schema.required_about,
                    (
                        f"Schema {schema.schema_id} requires a {schema.required_kind.value} "
                        f"judgment about {entity}.{schema.required_about}; none exists in this "
                        f"graph. {schema.rationale}"
                    ),
                )
            )
    return out


def _discharged(graph: VKG, entity: str, schema: ObligationSchema) -> bool:
    target = f"{entity}.{schema.required_about}"
    for jid, j in graph.judgments.items():
        if j.kind is not schema.required_kind:
            continue
        if target not in set(j.free_symbols):
            continue
        eff = graph.verdicts.get(jid)
        if eff is None:
            # Not yet certified. Keep looking: another judgment may discharge this
            # obligation. Returning False here would let whichever uncertified
            # judgment happened to be first in iteration order mask a real
            # discharge, making the finding depend on dict ordering.
            continue
        from ..lattice import VerdictKind

        if eff.kind is VerdictKind.PASS:
            return True
    return False


# --------------------------------------------------------------------------
# Schema distillation from the override ledger (§13.3 asset #5, §15.3 line 3)
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class OverrideRecord:
    """A human reversal of a verdict. Every one becomes a regression test."""

    judgment_id: str
    entity: str
    about: str
    original: str
    corrected: str
    reviewer_role: str
    rationale: str


def distil_from_overrides(
    overrides: Sequence[OverrideRecord], min_support: int = 3
) -> List[ObligationSchema]:
    """Propose obligation schemas from repeated human corrections.

    This is the *proposal* half of §15.3 line 3 ("distilling closure schemas from
    expert review history **with human ratification**"). It returns proposals; it
    cannot install them. Ratification is `ratify`.
    """
    counts: Dict[Tuple[str, str], List[OverrideRecord]] = {}
    for o in overrides:
        counts.setdefault((o.about, o.reviewer_role), []).append(o)
    proposals: List[ObligationSchema] = []
    for (about, role), recs in sorted(counts.items()):
        if len(recs) < min_support:
            continue
        proposals.append(
            ObligationSchema(
                schema_id=f"distilled.{about}.{role}",
                description=(
                    f"{len(recs)} independent {role} reviews added a missing judgment about "
                    f"'{about}'."
                ),
                requires_properties=(),
                required_kind=Kind.SATISFACTION,
                required_about=about,
                rationale=f"Distilled from {len(recs)} override records; requires ratification.",
            )
        )
    return proposals


@dataclass
class SchemaRegistry:
    """Only ratified schemas are used by `obligations`."""

    ratified: List[ObligationSchema] = field(default_factory=list)
    proposed: List[ObligationSchema] = field(default_factory=list)

    def propose(self, s: ObligationSchema) -> None:
        self.proposed.append(s)

    def ratify(self, schema_id: str, ratifier: str) -> ObligationSchema:
        for i, s in enumerate(self.proposed):
            if s.schema_id == schema_id:
                self.ratified.append(s)
                return self.proposed.pop(i)
        raise KeyError(f"no proposed schema {schema_id!r}")
