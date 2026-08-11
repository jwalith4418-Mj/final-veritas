"""
ClaimBench — the seeded-fault corpus (part 1 of the benchmark; scoring is in
`harness.py`).

The review that matters most for a verification tool is the one it gives itself,
under ground truth it cannot argue with. This module *generates* requirement
documents with known, labelled defects injected at known sites, so that
`veritas ci`'s findings can be scored as an ordinary detector: recall per defect
class, precision against the seeded truth, false positives on clean material.

Design constraints, in order:

  1. **Deterministic without `random`.** The purity suite bans RNG imports in
     the plane; the generator uses the same counter-based-hash discipline as the
     L3 checker, so `--seed 7` is the same corpus on any machine forever, and a
     published benchmark number is replayable the way a certificate is.
  2. **Ground truth is per-entity and disjoint.** Each seeded defect owns its
     entity; detection maps cleanly to set intersection with no partial credit
     to argue about.
  3. **The corpus is adversarial to the honest failure mode.** Every document
     carries prose sentences the fleet cannot read. A detector that inflates its
     numbers by annotating prose fails the precision measurement here before it
     gets the chance to get muted in a customer's pull request.

What this deliberately is NOT: a claim about real-world coverage. These
sentences are drawn from the phrasings the shipped fleet can read; the measured
recall is therefore *recall given formalisation*, and the honest sentence to say
about it appears verbatim in the generated report. Coverage on real documents is
kill-signal 1 and cannot be manufactured here.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from fractions import Fraction
from typing import List, Sequence, Tuple

# --------------------------------------------------------------------- PRNG


def _digest(seed: int, *ctx: object) -> bytes:
    h = hashlib.blake2b(digest_size=16)
    h.update(str(seed).encode())
    for c in ctx:
        h.update(b"\x00")
        h.update(str(c).encode())
    return h.digest()


def _randint(seed: int, lo: int, hi: int, *ctx: object) -> int:
    """Uniform integer in [lo, hi], counter-based; same everywhere forever."""
    span = hi - lo + 1
    return lo + int.from_bytes(_digest(seed, *ctx), "big") % span


def _choice(seed: int, items: Sequence, *ctx: object):
    return items[_randint(seed, 0, len(items) - 1, "choice", *ctx)]


# ----------------------------------------------------------------- vocabulary

#: (property phrase, unit) pairs the shipped registry knows. The property phrase
#: is what appears in the sentence; slugging turns it into the ontology symbol.
_PROPS: Tuple[Tuple[str, str], ...] = (
    ("dry mass", "kg"),
    ("wet mass", "kg"),
    ("power draw", "W"),
    ("peak power", "W"),
    ("bus voltage", "V"),
    ("standby current", "mA"),
    ("envelope length", "mm"),
    ("clearance", "mm"),
    ("operating temperature", "K"),
    ("pointing accuracy", "deg"),
    ("slew time", "s"),
    ("total impulse", "N_s"),
)

_ENTITY_STEMS: Tuple[str, ...] = (
    "Bus", "Tank", "Radio", "ADCS", "Star_Tracker", "Reaction_Wheel",
    "Battery", "Solar_Array", "Thruster", "Payload", "Harness", "Antenna",
)

#: Prose the fleet cannot read — present in every document on purpose.
_NOISE: Tuple[str, ...] = (
    "The system shall be designed for maintainability over its operational lifetime.",
    "All interfaces shall be documented as agreed in the interface control document.",
    "The contractor shall follow the applicable quality assurance procedures.",
    "Design reviews shall be held at the milestones defined in the programme plan.",
    "The flight software shall be robust to single event upsets where practicable.",
    "Materials shall be selected in accordance with the approved parts list.",
)

#: Unit pairs with exact rational conversion factors in the registry, used to
#: seed defects that are invisible without correct conversion (the MCO class).
_CONVERTIBLE: Tuple[Tuple[str, str, Fraction], ...] = (
    # (bound unit, stated unit, exact factor stated->bound)
    ("kg", "lb", Fraction(45359237, 100000000)),
    ("N_s", "lbf_s", Fraction(44482216152605, 10000000000000)),
    ("mm", "in", Fraction(254, 10)),
)

#: The four seeded defect classes.
CLASSES: Tuple[str, ...] = (
    "bound_conflict",           # lower bound > upper bound on one symbol
    "value_violates_bound",     # a stated value outside a stated bound
    "unit_conversion_violation",  # violation visible only after exact unit conversion
    "missing_obligation",       # mass + mass_limit present, MGA claim absent
)


# ------------------------------------------------------------------ documents


@dataclass(frozen=True)
class SeededDefect:
    cls: str
    entity: str
    line_hint: str = ""


@dataclass
class BenchDoc:
    doc_id: int
    text: str
    defects: List[SeededDefect] = field(default_factory=list)
    #: sentence counts, for the coverage denominator
    n_readable: int = 0
    n_noise: int = 0


def _fmt(n: Fraction) -> str:
    if n.denominator == 1:
        return str(n.numerator)
    return str(n.numerator / n.denominator)  # display only; never re-parsed by us


def _upper(subj: str, prop: str, n: Fraction, unit: str) -> str:
    return f"The {prop} of {subj} shall not exceed {_fmt(n)} {unit}."


def _lower(subj: str, prop: str, n: Fraction, unit: str) -> str:
    return f"The {prop} of {subj} shall be at least {_fmt(n)} {unit}."


def _eq(subj: str, prop: str, n: Fraction, unit: str) -> str:
    return f"The {prop} of {subj} is {_fmt(n)} {unit}."


def generate_doc(seed: int, doc_id: int, defect_classes: Sequence[str]) -> BenchDoc:
    """One document: benign material + one seeded defect per requested class,
    each on its own entity, plus unreadable prose."""
    lines: List[str] = []
    defects: List[SeededDefect] = []
    used: set = set()
    n_readable = 0

    def entity(tag: str) -> str:
        for k in range(1, 100):
            stem = _choice(seed, _ENTITY_STEMS, doc_id, tag, k)
            name = f"{stem}_{_randint(seed, 1, 9, doc_id, tag, 'n', k)}"
            if name not in used:
                used.add(name)
                return name
        raise RuntimeError("entity space exhausted")

    # -- benign material: consistent bound pairs and satisfied values --------
    for i in range(3):
        e = entity(f"benign{i}")
        prop, unit = _choice(seed, _PROPS, doc_id, "bp", i)
        lo = Fraction(_randint(seed, 10, 60, doc_id, "lo", i))
        hi = lo + Fraction(_randint(seed, 20, 90, doc_id, "gap", i))
        lines.append(_lower(e, prop, lo, unit))
        lines.append(_upper(e, prop, hi, unit))
        n_readable += 2
        if i == 0:
            mid = lo + (hi - lo) / 2
            lines.append(_eq(e, prop, mid, unit))
            n_readable += 1

    # -- seeded defects ------------------------------------------------------
    for cls in defect_classes:
        if cls == "bound_conflict":
            e = entity(cls)
            prop, unit = _choice(seed, _PROPS, doc_id, cls)
            hi = Fraction(_randint(seed, 50, 150, doc_id, cls, "hi"))
            lo = hi + Fraction(_randint(seed, 10, 80, doc_id, cls, "d"))
            lines.append(_upper(e, prop, hi, unit))
            lines.append(_lower(e, prop, lo, unit))
            n_readable += 2
            defects.append(SeededDefect(cls, e))
        elif cls == "value_violates_bound":
            e = entity(cls)
            prop, unit = _choice(seed, _PROPS, doc_id, cls)
            hi = Fraction(_randint(seed, 40, 120, doc_id, cls, "hi"))
            v = hi + Fraction(_randint(seed, 5, 60, doc_id, cls, "d"))
            lines.append(_upper(e, prop, hi, unit))
            lines.append(_eq(e, prop, v, unit))
            n_readable += 2
            defects.append(SeededDefect(cls, e))
        elif cls == "unit_conversion_violation":
            e = entity(cls)
            bunit, sunit, factor = _choice(seed, _CONVERTIBLE, doc_id, cls)
            prop = {"kg": "wet mass", "N_s": "total impulse", "mm": "envelope length"}[bunit]
            hi = Fraction(_randint(seed, 100, 400, doc_id, cls, "hi"))
            # stated value, in the other unit, that converts to just above the bound
            v_bound_units = hi + Fraction(_randint(seed, 3, 40, doc_id, cls, "d"))
            v_stated = v_bound_units / factor
            lines.append(_upper(e, prop, hi, bunit))
            lines.append(_eq(e, prop, v_stated, sunit))
            n_readable += 2
            defects.append(SeededDefect(cls, e))
        elif cls == "missing_obligation":
            e = entity(cls)
            m = Fraction(_randint(seed, 15, 45, doc_id, cls, "m"))
            lines.append(_eq(e, "mass", m, "kg"))
            lines.append(_upper(e, "mass limit", m + Fraction(_randint(seed, 5, 25, doc_id, cls, "d")), "kg"))
            n_readable += 2
            defects.append(SeededDefect(cls, e))
        else:
            raise ValueError(f"unknown defect class {cls!r}")

    # -- prose noise ---------------------------------------------------------
    n_noise = _randint(seed, 2, 4, doc_id, "noise_n")
    for i in range(n_noise):
        lines.append(_choice(seed, _NOISE, doc_id, "noise", i))

    # deterministic interleave: rotate by a seeded offset rather than shuffle
    off = _randint(seed, 0, len(lines) - 1, doc_id, "rot")
    lines = lines[off:] + lines[:off]

    return BenchDoc(doc_id, "\n".join(lines), defects, n_readable, n_noise)


def generate_corpus(seed: int, n_docs: int) -> Tuple[List[BenchDoc], List[BenchDoc]]:
    """Return (defective_docs, clean_docs).

    Half the corpus is clean — the false-positive half. A detector scored only
    on documents known to contain defects has not been scored.
    """
    defective: List[BenchDoc] = []
    clean: List[BenchDoc] = []
    for d in range(n_docs):
        # every defective doc carries 1-3 classes, cycling so all classes appear
        k = 1 + (d % 3)
        classes = [CLASSES[(d + j) % len(CLASSES)] for j in range(k)]
        defective.append(generate_doc(seed, d, classes))
    for d in range(n_docs):
        clean.append(generate_doc(seed, 10_000 + d, []))
    return defective, clean
