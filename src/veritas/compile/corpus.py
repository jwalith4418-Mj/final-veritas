"""
The formalisation corpus (ARCHITECTURE §13.3 asset #1).

"Abstracted sentence-pattern → CEL-V templates, customer-identifying content
stripped by construction."

The stripping is structural, not procedural: a `Pattern` stores a *regex over
part-of-speech-like slots* and a CEL-V template string. Neither can hold a
customer sentence, an entity name, or a number — the slots are filled at match
time and discarded. `Pattern.as_dict()` is therefore safe to ship in a shared
corpus, and `test_corpus_privacy.py` asserts it.

This module is also what makes the offline / air-gapped path real: a template
formaliser needs no model at all. It is the N=1 baseline every LLM formaliser is
measured against on ClaimBench.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from ..celv.dimensions import UNIT_REGISTRY

#: Surface spellings -> registry symbols. Extending this table is how a profile
#: adds vocabulary without touching core semantics (§5.3).
UNIT_ALIASES: Dict[str, str] = {
    "mpa": "MPa", "megapascal": "MPa", "megapascals": "MPa", "n/mm2": "MPa", "n/mm^2": "MPa",
    "gpa": "GPa", "gigapascal": "GPa", "kpa": "kPa", "pa": "Pa", "pascal": "Pa", "pascals": "Pa",
    "kg": "kg", "kilogram": "kg", "kilograms": "kg", "kgs": "kg",
    "g": "g", "gram": "g", "grams": "g", "t": "t", "tonne": "t", "tonnes": "t",
    "lb": "lb", "lbs": "lb", "pound": "lb", "pounds": "lb",
    "m": "m", "metre": "m", "metres": "m", "meter": "m", "meters": "m",
    "mm": "mm", "millimetre": "mm", "millimetres": "mm", "millimeter": "mm", "millimeters": "mm",
    "cm": "cm", "km": "km", "in": "in", "inch": "in", "inches": "in", "ft": "ft", "feet": "ft",
    "s": "s", "sec": "s", "second": "s", "seconds": "s", "ms": "ms",
    "min": "min", "minute": "min", "minutes": "min", "h": "h", "hr": "h", "hour": "h", "hours": "h",
    "k": "K", "kelvin": "K", "degc": "degC", "°c": "degC", "c": "degC", "celsius": "degC",
    "degf": "degF", "°f": "degF", "fahrenheit": "degF",
    "n": "N", "newton": "N", "newtons": "N", "kn": "kN", "kilonewton": "kN", "kilonewtons": "kN",
    "j": "J", "joule": "J", "joules": "J", "kj": "kJ", "mj": "MJ",
    "w": "W", "watt": "W", "watts": "W", "kw": "kW", "mw": "MW",
    "v": "V", "volt": "V", "volts": "V", "a": "A", "amp": "A", "amps": "A", "ampere": "A",
    "ma": "mA", "ohm": "Ohm", "ohms": "Ohm", "hz": "Hz", "hertz": "Hz",
    "m2": "m2", "m^2": "m2", "mm2": "mm2", "mm^2": "mm2", "m3": "m3", "m^3": "m3",
    "%": "%", "percent": "%",
    "m/s": "m_per_s", "m/s2": "m_per_s2", "m/s^2": "m_per_s2",
    "kg/m3": "kg_per_m3", "kg/m^3": "kg_per_m3",
    # currency and counting, for the tender profile. Counts are dimensionless:
    # three annexures is a pure number, and "1" is where pure numbers live.
    "inr": "INR", "rs": "INR", "rs.": "INR", "rupee": "INR", "rupees": "INR", "₹": "INR",
    "usd": "USD", "$": "USD", "dollar": "USD", "dollars": "USD",
    "eur": "EUR", "€": "EUR", "euro": "EUR", "euros": "EUR",
    "count": "1", "counts": "1", "no": "1", "nos": "1", "number": "1",
    "year": "1", "years": "1", "works": "1", "documents": "1", "annexures": "1",
    "w/mk": "W_per_mK", "1/k": "per_K", "/k": "per_K",
}


def resolve_unit(text: str) -> Optional[str]:
    t = text.strip().lower()
    if t in UNIT_ALIASES:
        return UNIT_ALIASES[t]
    if text.strip() in UNIT_REGISTRY:
        return text.strip()
    return None


@dataclass(frozen=True)
class Pattern:
    """An abstracted sentence pattern. Holds no customer content by construction."""

    pattern_id: str
    #: A regex with named groups drawn from {subject, prop, num, unit, num2, unit2}.
    regex: str
    #: A CEL-V template using {subject}, {prop}, {num}, {unit} placeholders.
    template: str
    relation: str  # "upper_bound" | "lower_bound" | "equality" | "range" | "rollup"
    support: int = 0  # how many independent documents this pattern matched

    def as_dict(self) -> Dict[str, Any]:
        # Note: no field here can hold a matched string. Shipping this is safe.
        return {
            "pattern_id": self.pattern_id,
            "regex": self.regex,
            "template": self.template,
            "relation": self.relation,
            "support": self.support,
        }


_NUM = r"(?P<num>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
_NUM2 = r"(?P<num2>-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
_UNIT = r"(?P<unit>[A-Za-z°%][A-Za-z°%/^0-9]*)"
_UNIT2 = r"(?P<unit2>[A-Za-z°%][A-Za-z°%/^0-9]*)"
_SUBJ = r"(?P<subject>[A-Za-z][\w \-]*?)"
_PROP = r"(?P<prop>[A-Za-z][\w \-]*?)"

CORE_PATTERNS: List[Pattern] = [
    Pattern(
        "upper.shall_not_exceed",
        rf"\bthe\s+{_PROP}\s+of\s+{_SUBJ}\s+(?:shall|must|will)\s+not\s+exceed\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} <= {num}[{unit}]",
        "upper_bound",
    ),
    Pattern(
        "upper.shall_be_less_than",
        rf"\bthe\s+{_PROP}\s+of\s+{_SUBJ}\s+(?:shall|must|will)\s+be\s+(?:less\s+than|below|under)\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} < {num}[{unit}]",
        "upper_bound",
    ),
    Pattern(
        "upper.max",
        rf"\b{_SUBJ}\s+{_PROP}\s+(?:is\s+)?(?:limited\s+to|capped\s+at|at\s+most|max(?:imum)?(?:\s+of)?)\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} <= {num}[{unit}]",
        "upper_bound",
    ),
    Pattern(
        "lower.at_least",
        rf"\bthe\s+{_PROP}\s+of\s+{_SUBJ}\s+(?:shall|must|will)\s+be\s+(?:at\s+least|no\s+less\s+than|greater\s+than\s+or\s+equal\s+to)\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} >= {num}[{unit}]",
        "lower_bound",
    ),
    Pattern(
        "lower.exceed",
        rf"\bthe\s+{_PROP}\s+of\s+{_SUBJ}\s+(?:shall|must|will)\s+exceed\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} > {num}[{unit}]",
        "lower_bound",
    ),
    Pattern(
        "lower.min",
        rf"\b{_SUBJ}\s+{_PROP}\s+(?:is\s+)?(?:at\s+least|min(?:imum)?(?:\s+of)?)\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} >= {num}[{unit}]",
        "lower_bound",
    ),
    Pattern(
        "range.between",
        rf"\bthe\s+{_PROP}\s+of\s+{_SUBJ}\s+(?:is|shall\s+be|must\s+be)\s+between\s+{_NUM}\s*{_UNIT}\s+and\s+{_NUM2}\s*{_UNIT2}\b",
        "{subject}.{prop} >= {num}[{unit}] and {subject}.{prop} <= {num2}[{unit2}]",
        "range",
    ),
    Pattern(
        "eq.is",
        rf"\bthe\s+{_PROP}\s+of\s+{_SUBJ}\s+(?:is|equals|=)\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} = {num}[{unit}]",
        "equality",
    ),
    Pattern(
        "eq.measured",
        rf"\b{_SUBJ}\s+{_PROP}\s+(?:was\s+)?measured\s+(?:at|as)\s+{_NUM}\s*{_UNIT}\b",
        "{subject}.{prop} = {num}[{unit}]",
        "equality",
    ),
]


@dataclass
class Corpus:
    patterns: List[Pattern] = field(default_factory=lambda: list(CORE_PATTERNS))

    def match(self, sentence: str) -> Optional[Tuple[Pattern, Dict[str, str]]]:
        s = " ".join(sentence.strip().rstrip(".").split())
        for p in self.patterns:
            m = re.search(p.regex, s, re.IGNORECASE)
            if m:
                return p, {k: v for k, v in m.groupdict().items() if v is not None}
        return None

    def as_dict(self) -> Dict[str, Any]:
        return {"patterns": [p.as_dict() for p in self.patterns]}


def slug(text: str) -> str:
    """Turn a matched noun phrase into a stable ontology symbol component."""
    t = re.sub(r"[^\w\s]", "", text.strip())
    t = re.sub(r"\s+", "_", t.strip())
    return t


DEFAULT_CORPUS = Corpus()
