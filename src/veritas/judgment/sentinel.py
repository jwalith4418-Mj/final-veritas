"""
The sentinel decomposition (V5 Primitive I — the falsifiability projection).

A V4 certificate is retrospective: entailment against evidence-at-emission.
Every purchased decision is prospective. The sentinel primitive redefines the
temporal reading of a claim by decomposing it against a declared **sensor
ontology** S — the set of observables the organisation can actually watch:

    watched(φ, S)   symbols of φ covered by S — trust for this part is
                    "not yet falsified under declared active surveillance";
    residue(φ, S)   symbols beyond S — no observation the declaring
                    organisation can make would ever contradict this part.

The residue is not hidden and not decayed by fiat: it is a **first-class
printed field**. Shelf-life decay (lifecycle plane) is the fallback that
applies *only to residue*, because residue is precisely where surveillance
cannot substitute for the calendar.

**Law (Residue Monotonicity), tested:** enlarging S can only shrink the
residue. This is Conservativity's temporal generalisation — a declaration may
never claim a smaller residue than its sensors support — and it prices sensors:
the value of instrumenting a new observable is exactly the criticality-weighted
residue it retires, which competes in the scheduler's currency with "run a
check".

Every V4.2 certificate is, in this vocabulary, the degenerate sentinel with
S = ∅: residue = everything, surveillance = none. That sentence is the honest
description of the status quo, which is why migration is grandfathering, not
conversion.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import FrozenSet, Tuple

from ..celv.canonical import hash_obj
from .certificate import Certificate
from .model import Judgment


@dataclass(frozen=True)
class SensorOntology:
    """The declared observables. Versioned, content-addressed data — the same
    governance discipline as the decay policy and the planner table."""

    version: str
    #: symbol names whose real-world values this deployment actively watches,
    #: each mapped to the watcher binding (feed id / log subscription)
    watchers: Tuple[Tuple[str, str], ...]

    @property
    def symbols(self) -> FrozenSet[str]:
        return frozenset(s for s, _ in self.watchers)

    @property
    def id(self) -> str:
        return hash_obj({"v": self.version, "watchers": list(self.watchers)})


EMPTY_SENSORS = SensorOntology(version="0", watchers=())


@dataclass(frozen=True)
class SentinelDecomposition:
    """The three-way temporal reading of one judgment against one sensor set."""

    judgment_id: str
    sensors_id: str
    watched: Tuple[str, ...]
    residue: Tuple[str, ...]
    #: exact fraction of the judgment's symbols that are unwatchable
    residue_fraction: Fraction

    @property
    def fully_watched(self) -> bool:
        return not self.residue

    def reading(self) -> str:
        """The honest sentence printed on the certificate."""
        if not self.watched and not self.residue:
            return "propositional claim; no quantities to watch"
        if self.fully_watched:
            return (
                "all quantities under declared surveillance — trusted while not "
                "falsified by the named watchers"
            )
        pct = self.residue_fraction
        return (
            f"{pct.numerator}/{pct.denominator} of quantities are unwatchable "
            f"({', '.join(self.residue)}): no observation this deployment can make "
            "would contradict that portion; calendar decay applies to it"
        )


def decompose(j: Judgment, sensors: SensorOntology = EMPTY_SENSORS) -> SentinelDecomposition:
    syms = sorted(set(j.free_symbols))
    watched = tuple(s for s in syms if s in sensors.symbols)
    residue = tuple(s for s in syms if s not in sensors.symbols)
    frac = Fraction(len(residue), len(syms)) if syms else Fraction(0)
    return SentinelDecomposition(
        judgment_id=j.id,
        sensors_id=sensors.id,
        watched=watched,
        residue=residue,
        residue_fraction=frac,
    )


def decompose_certificate(cert: Certificate,
                          sensors: SensorOntology = EMPTY_SENSORS) -> SentinelDecomposition:
    return decompose(cert.judgment, sensors)


def residue_retired_by(j: Judgment, sensors: SensorOntology, new_symbol: str,
                       watcher: str) -> Fraction:
    """How much residue would instrumenting `new_symbol` retire? The sensor
    market's price signal, in the same exact-fraction currency as margins."""
    before = decompose(j, sensors).residue_fraction
    grown = SensorOntology(
        version=sensors.version + "+",
        watchers=tuple(sorted(set(sensors.watchers) | {(new_symbol, watcher)})),
    )
    after = decompose(j, grown).residue_fraction
    return before - after
