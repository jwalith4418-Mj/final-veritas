"""
L4 — certified data & standards libraries. Class **A3** (Attested)
(ARCHITECTURE §6.3, §13.3 asset #2).

The guarantee is exactly *agreement with the named evidence*, not truth. Every
verdict carries the dataset version and the citation.

This module is also the executable form of the **certified constant library** —
"versioned, citation-grade, licensable, and exactly the boring asset labs never
maintain" (§13.3). It is content-addressed and snapshot-pinned: a certificate
names the snapshot hash it was checked against, so a later revision produces
STALE rather than silently changing history (§11.1).

Conflicting entries never resolve by precedence: they yield AMBIGUOUS_EVIDENCE
with both citations (§12).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..celv.canonical import hash_obj
from ..celv.dimensions import lookup_unit
from ..judgment.model import Judgment, Kind, Verdict
from ..lattice import Assurance, VerdictKind
from .base import CheckRequest, register, unverifiable
from .interval import Interval


@dataclass(frozen=True)
class LibraryEntry:
    entry_id: str
    symbol: str
    unit: str
    lo: Fraction
    hi: Fraction
    version: str
    citation: str
    standard: str = ""

    def si_interval(self) -> Tuple[Fraction, Fraction]:
        u = lookup_unit(self.unit)
        return (u.to_si(self.lo), u.to_si(self.hi))

    def as_dict(self) -> Dict[str, Any]:
        return {
            "entry_id": self.entry_id,
            "symbol": self.symbol,
            "unit": self.unit,
            "lo": [self.lo.numerator, self.lo.denominator],
            "hi": [self.hi.numerator, self.hi.denominator],
            "version": self.version,
            "citation": self.citation,
            "standard": self.standard,
        }


class CertifiedLibrary:
    """A content-addressed, versioned snapshot of certified constants."""

    def __init__(self, entries: Optional[List[LibraryEntry]] = None) -> None:
        self.entries: List[LibraryEntry] = list(entries or [])

    def add(self, e: LibraryEntry) -> "CertifiedLibrary":
        self.entries.append(e)
        return self

    def lookup(self, symbol: str) -> List[LibraryEntry]:
        return sorted(
            (e for e in self.entries if e.symbol == symbol),
            key=lambda e: (e.entry_id, e.version),
        )

    @property
    def snapshot(self) -> str:
        return hash_obj([e.as_dict() for e in sorted(self.entries, key=lambda e: (e.symbol, e.entry_id, e.version))])

    @staticmethod
    def load(path: str | Path) -> "CertifiedLibrary":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return CertifiedLibrary(
            [
                LibraryEntry(
                    entry_id=d["entry_id"],
                    symbol=d["symbol"],
                    unit=d["unit"],
                    lo=Fraction(str(d["lo"])),
                    hi=Fraction(str(d["hi"])),
                    version=d["version"],
                    citation=d["citation"],
                    standard=d.get("standard", ""),
                )
                for d in data["entries"]
            ]
        )

    def dump(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps({"entries": [e.as_dict() for e in self.entries]}, indent=2)
        , encoding="utf-8")


#: The default in-house snapshot. Small on purpose: §13.3 says the library is a
#: compounding asset built from customer history, not a launch-day dataset.
DEFAULT_LIBRARY = CertifiedLibrary(
    [
        LibraryEntry(
            "astm.a36.yield", "material.A36.yield_strength", "MPa",
            Fraction(250), Fraction(280), "2019", "ASTM A36/A36M-19", "ASTM A36",
        ),
        LibraryEntry(
            "astm.a36.E", "material.A36.youngs_modulus", "GPa",
            Fraction(190), Fraction(210), "2019", "ASTM A36/A36M-19", "ASTM A36",
        ),
        LibraryEntry(
            "al.6061t6.yield", "material.Al6061T6.yield_strength", "MPa",
            Fraction(240), Fraction(276), "2021", "ASM Handbook Vol.2", "AMS 4027",
        ),
        LibraryEntry(
            "al.6061t6.cte", "material.Al6061T6.cte", "per_K",
            Fraction(233, 10**7), Fraction(236, 10**7), "2021", "ASM Handbook Vol.2",
        ),
        LibraryEntry(
            "ti.6al4v.yield", "material.Ti6Al4V.yield_strength", "MPa",
            Fraction(880), Fraction(950), "2020", "AMS 4911", "AMS 4911",
        ),
        LibraryEntry(
            "si.g0", "constant.standard_gravity", "m_per_s2",
            Fraction(980665, 100000), Fraction(980665, 100000), "2019", "BIPM SI Brochure 9th ed.",
        ),
    ]
)


class L4LibraryChecker:
    id = "L4.library"
    version = "1.0.0"
    level = "L4"
    gate_only = False
    assurance = Assurance.A3

    def __init__(self, library: Optional[CertifiedLibrary] = None) -> None:
        self.library = library or DEFAULT_LIBRARY

    def admits(self, j: Judgment) -> bool:
        return j.kind is Kind.PLAUSIBILITY

    def check(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        cited: List[Dict[str, Any]] = []
        env: Dict[str, Interval] = {}
        for b in j.bindings:
            hits = self.library.lookup(b.symbol)
            if not hits:
                continue
            spans = {(e.si_interval()) for e in hits}
            if len(spans) > 1:
                return Verdict(
                    VerdictKind.UNVERIFIABLE,
                    Assurance.UNTRUSTED,
                    reason="AMBIGUOUS_EVIDENCE",
                    witness={
                        "type": "conflicting_certified_data",
                        "symbol": b.symbol,
                        "entries": [e.as_dict() for e in hits],
                    },
                    checker=self.id,
                    checker_version=self.version,
                )
            e = hits[0]
            lo, hi = e.si_interval()
            env[b.symbol] = Interval.of(lo, hi)
            cited.append({"entry": e.entry_id, "version": e.version, "citation": e.citation})
        if not cited:
            return unverifiable(j, "NO_CERTIFIED_DATA_FOR_SYMBOLS", self)

        # Point/interval bindings the document asserts are checked *against* the
        # certified span. This is the "is the stated number consistent with the
        # cited standard?" question — an A3 promise, printed as such.
        findings = []
        for b in j.bindings:
            if b.symbol not in env:
                continue
            span = env[b.symbol]
            if b.value is not None:
                v = b.si_value
                assert v is not None
                ok = (span.lo is None or v >= span.lo) and (span.hi is None or v <= span.hi)
                if not ok:
                    findings.append(
                        {"symbol": b.symbol, "stated": str(v), "certified_span": str(span)}
                    )
            elif b.interval is not None:
                iv = b.si_interval
                assert iv is not None
                ok = (span.lo is None or iv[0] >= span.lo) and (span.hi is None or iv[1] <= span.hi)
                if not ok:
                    findings.append(
                        {"symbol": b.symbol, "stated": f"[{iv[0]}, {iv[1]}]", "certified_span": str(span)}
                    )
        if findings:
            return Verdict(
                VerdictKind.FAIL,
                Assurance.A3,
                witness={"type": "certified_data_mismatch", "findings": findings, "cited": cited},
                reason="OUTSIDE_CERTIFIED_SPAN",
                checker=self.id,
                checker_version=self.version,
            )
        return Verdict(
            VerdictKind.PASS,
            Assurance.A3,
            proof={
                "type": "certified_data_agreement",
                "cited": cited,
                "snapshot": self.library.snapshot,
                "guarantee": "agreement with the named evidence, not truth",
            },
            checker=self.id,
            checker_version=self.version,
        )


CHECKER = register(L4LibraryChecker())
