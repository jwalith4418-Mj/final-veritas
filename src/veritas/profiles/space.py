"""
The space profile (ARCHITECTURE §16.1, §9).

A profile is where the domain lives. The core is domain-neutral by construction;
everything in this file is a *policy* choice about commercial new-space, and every
line of it is arguable — which is the point. Profiles are the unit of dispute.

The beachhead is commercial new-space primes and their suppliers because that is
where supply-chain density (the `parties` term in the Convincing Cost Law, §17) is
high relative to programme size: a 40-person satellite company has ~12 suppliers
and ~3 external reviewers, so the leverage term (parties − 1) is large while the
sales cycle is short. Defence primes have higher density and a 19-month
procurement cycle; that is a year-3 market, not a year-1 one.

Obligation schemas encode "what a competent reviewer would have asked". They are
the mechanism behind MISSING_OBLIGATION — the finding that says *you did not ask
the question*, which is the failure mode that actually loses spacecraft. Nothing
in Ariane 5 flight 501 was an unproved theorem; the conversion was simply never
required to be in range.

Every schema below triggers off *properties present in the induced ontology*
(§3.1), not off keywords in prose. That is deliberate: a schema that fires on the
word "mass" is a grep, and inherits every failure mode of a grep. A schema that
fires on "an entity that has a `mass` property in kilograms and no discharged
CONSISTENCY judgment about its `mass_growth_allowance`" is a statement about the
graph, and is exactly as checkable as the graph is.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Dict, Optional, Tuple

from ..graph.obligations import ObligationSchema
from ..judgment.model import Kind


def _present(*names: str):
    def trigger(entity: str, props: Dict[str, Optional[Fraction]]) -> bool:
        return all(n in props for n in names)
    return trigger


THERMAL_EXPANSION = ObligationSchema(
    schema_id="space.thermal.expansion",
    description=(
        "An entity with both a dimensioned clearance and an operating temperature "
        "range must carry a discharged claim about its clearance at the range extremes."
    ),
    requires_properties=("clearance", "temperature_range"),
    required_kind=Kind.SATISFACTION,
    required_about="clearance_at_temperature_extremes",
    trigger=_present("clearance", "temperature_range"),
    rationale=(
        "A clearance stated at 20 degC is not a clearance in orbit. Every mechanical "
        "fit claim on a flight article carries an implicit 'over the qualification "
        "temperature range' that is almost never written down; if it is not written "
        "down, no checker can enforce it, and the interference appears at thermal-vac "
        "or later. ECSS-E-ST-31C §4.2."
    ),
)

MASS_BUDGET_CLOSURE = ObligationSchema(
    schema_id="space.mass.closure",
    description=(
        "An entity with a mass and a mass limit must carry a discharged claim about "
        "its mass growth allowance."
    ),
    requires_properties=("mass", "mass_limit"),
    required_kind=Kind.SATISFACTION,
    required_about="mass_growth_allowance",
    trigger=_present("mass", "mass_limit"),
    rationale=(
        "Mass at PDR is not mass at launch. AIAA S-120A exists because the growth is "
        "predictable in aggregate and denied in every individual case. A mass claim "
        "with no MGA claim beside it is a claim about today. Note that VERITAS "
        "separately refuses to bound a rollup from above unless its index family is "
        "declared complete (§4.1) — completeness and growth are different questions "
        "and both are asked."
    ),
)

MARGIN_STACKING = ObligationSchema(
    schema_id="space.margin.stacking",
    description=(
        "An entity claiming a margin must carry a COMPLIANCE judgment naming the "
        "stacking method used to compute it."
    ),
    requires_properties=("margin",),
    required_kind=Kind.COMPLIANCE,
    required_about="stacking_method",
    trigger=_present("margin"),
    rationale=(
        "Worst-case arithmetic and RSS differ by a factor that is routinely the whole "
        "margin. A margin number without its stacking method is not a claim; it is a "
        "mood. VERITAS can check either — it cannot guess which was meant. "
        "ECSS-E-ST-32-10C."
    ),
)

LINK_BUDGET_LOSSES = ObligationSchema(
    schema_id="space.link.losses",
    description=(
        "An entity with an Eb/N0 or link margin must carry a discharged claim about "
        "pointing loss."
    ),
    requires_properties=("link_margin",),
    required_kind=Kind.SATISFACTION,
    required_about="pointing_loss",
    trigger=_present("link_margin"),
    rationale=(
        "The three loss terms omitted from link budgets, in order of frequency, are "
        "pointing loss, polarisation mismatch, and rain attenuation at the worst-case "
        "elevation. Omitting them does not make them zero. ITU-R P.618; CCSDS 401.0-B. "
        "This schema demands only the first: a schema that demands three things is "
        "three schemas, and they should be able to fire and be overridden separately."
    ),
)

POWER_ECLIPSE = ObligationSchema(
    schema_id="space.power.eclipse",
    description=(
        "An entity with a power generation claim and a power consumption claim must "
        "carry a discharged claim about eclipse energy balance."
    ),
    requires_properties=("power_generated", "power_consumed"),
    required_kind=Kind.SATISFACTION,
    required_about="eclipse_energy_balance",
    trigger=_present("power_generated", "power_consumed"),
    rationale=(
        "Positive power balance in sunlight is not a claim about the spacecraft; it is "
        "a claim about the easy half of the orbit. ECSS-E-ST-20C."
    ),
)

INTERFACE_UNITS = ObligationSchema(
    schema_id="space.interface.units",
    description=(
        "An entity carrying a quantity supplied across an external interface must "
        "carry a COMPLIANCE judgment declaring the interface's unit system."
    ),
    requires_properties=("interface_quantity",),
    required_kind=Kind.COMPLIANCE,
    required_about="unit_system",
    trigger=_present("interface_quantity"),
    rationale=(
        "Mars Climate Orbiter. The defect was not a wrong number; it was an interface "
        "whose unit system was implicit on one side. L0 catches this the instant both "
        "sides are formalised — which only happens if someone is obliged to formalise "
        "both sides. MCO MIB Phase I Report (1999)."
    ),
)


SPACE_SCHEMAS: Tuple[ObligationSchema, ...] = (
    THERMAL_EXPANSION,
    MASS_BUDGET_CLOSURE,
    MARGIN_STACKING,
    LINK_BUDGET_LOSSES,
    POWER_ECLIPSE,
    INTERFACE_UNITS,
)


PROFILE_HONESTY = """\
This profile contains 6 obligation schemas. A real space programme has hundreds of
applicable requirements. The claim is NOT that these 6 constitute domain coverage.
The claim is:

  1. Each encodes a failure mode with a public post-mortem or a published standard,
     so its value is arguable from evidence rather than from authority. A customer
     who disagrees with one deletes it; profiles are the unit of dispute.

  2. Schema #7 onward must come from `distil_from_overrides` — from watching which
     MISSING_OBLIGATION findings engineers override and why — not from an
     ontologist. If, after 12 months, schemas are still hand-authored at a rate
     that scales with customer count, the ontology-maintenance objection has won
     and the economics of the profile layer do not close. That is this component's
     declared kill-signal (§16.5).

  3. Schemas trigger off properties in the induced ontology, never off keywords in
     prose. A keyword-triggered schema is a grep with a compliance budget.
"""
