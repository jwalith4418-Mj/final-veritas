#!/usr/bin/env python3
"""How much of this could you get with a regex? Measured, on the same corpus.

"Precision 1.00 / recall 1.00" is not evidence until you know what a trivial
detector scores. If a hundred lines of regex reaches 0.95, this product is a
rounding error; if it reaches 0.25, the gap is the product. Nobody had measured
it, so the headline number meant nothing to a skeptic — which is the only kind
of reader who matters.

**The baseline is steelmanned on purpose.** It is not a strawman `grep` for the
word "shall". It parses the same sentence shapes VERITAS parses, groups bounds
by (entity, property), compares them numerically, and normalises the unit pairs
a competent engineer would think to handle. Making the baseline weak would prove
nothing; the interesting question is what a *good* regex still cannot do.

Run it:  python tools/baseline_bench.py
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from fractions import Fraction
from pathlib import Path
from typing import Dict, List, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from veritas.bench.seeded import CLASSES, generate_corpus

# The conversions a competent engineer writing this regex would include. Exact
# rationals, so the baseline is not disadvantaged by float error — the point is
# to test what regex *structurally* cannot do, not to win on rounding.
_TO_SI: Dict[str, Tuple[str, Fraction]] = {
    "kg": ("kg", Fraction(1)),
    "g": ("kg", Fraction(1, 1000)),
    "lb": ("kg", Fraction(45359237, 100000000)),
    "lbm": ("kg", Fraction(45359237, 100000000)),
    "n": ("N", Fraction(1)),
    "kn": ("N", Fraction(1000)),
    "lbf": ("N", Fraction(4448221615260, 1000000000000)),
    "w": ("W", Fraction(1)),
    "kw": ("W", Fraction(1000)),
    "mw": ("W", Fraction(1, 1000)),
    "v": ("V", Fraction(1)),
    "mv": ("V", Fraction(1, 1000)),
    "mpa": ("Pa", Fraction(1000000)),
    "kpa": ("Pa", Fraction(1000)),
    "pa": ("Pa", Fraction(1)),
    "mm": ("m", Fraction(1, 1000)),
    "cm": ("m", Fraction(1, 100)),
    "m": ("m", Fraction(1)),
    "in": ("m", Fraction(254, 10000)),
    "deg": ("deg", Fraction(1)),
    "s": ("s", Fraction(1)),
    "ms": ("s", Fraction(1, 1000)),
    # Added after the first run, which missed four bound conflicts for one
    # reason: kelvin was not in this table, so both bounds were silently
    # dropped. That failure mode is the finding — see the note in `main`.
    "k": ("K", Fraction(1)),
    "ma": ("A", Fraction(1, 1000)),
    "a": ("A", Fraction(1)),
}

_UPPER = re.compile(
    r"[Tt]he\s+(?P<prop>[a-z ]+?)\s+of\s+(?P<ent>[A-Za-z_][\w]*)\s+shall\s+not\s+exceed\s+"
    r"(?P<num>-?[\d.]+)\s*(?P<unit>[A-Za-z]+)"
)
_LOWER = re.compile(
    r"[Tt]he\s+(?P<prop>[a-z ]+?)\s+of\s+(?P<ent>[A-Za-z_][\w]*)\s+shall\s+be\s+at\s+least\s+"
    r"(?P<num>-?[\d.]+)\s*(?P<unit>[A-Za-z]+)"
)
_VALUE = re.compile(
    r"[Tt]he\s+(?P<prop>[a-z ]+?)\s+of\s+(?P<ent>[A-Za-z_][\w]*)\s+is\s+"
    r"(?P<num>-?[\d.]+)\s*(?P<unit>[A-Za-z]+)"
)


def _si(num: str, unit: str) -> Tuple[str, Fraction] | None:
    conv = _TO_SI.get(unit.lower())
    if conv is None:
        return None
    dim, factor = conv
    try:
        return dim, Fraction(num) * factor
    except (ValueError, ZeroDivisionError):
        return None


def baseline_findings(text: str) -> Set[str]:
    """Entities this detector believes carry a contradiction.

    Two things it does, and one it structurally cannot. It compares bounds on the
    same (entity, property) after unit normalisation, and it compares a stated
    value against those bounds. What it cannot do is notice that a *required*
    judgment is absent: `missing_obligation` has no sentence to match, so no
    pattern over sentences can find it. That is not a gap in this
    implementation — it is a gap in the approach.
    """
    uppers: Dict[Tuple[str, str], List[Tuple[str, Fraction]]] = defaultdict(list)
    lowers: Dict[Tuple[str, str], List[Tuple[str, Fraction]]] = defaultdict(list)
    values: Dict[Tuple[str, str], List[Tuple[str, Fraction]]] = defaultdict(list)

    for rx, sink in ((_UPPER, uppers), (_LOWER, lowers), (_VALUE, values)):
        for m in rx.finditer(text):
            si = _si(m.group("num"), m.group("unit"))
            if si is None:
                continue
            sink[(m.group("ent"), m.group("prop").strip())].append(si)

    found: Set[str] = set()
    for key, ups in uppers.items():
        ent = key[0]
        for udim, uval in ups:
            for ldim, lval in lowers.get(key, []):
                if udim == ldim and lval > uval:
                    found.add(ent)
            for vdim, vval in values.get(key, []):
                if vdim == udim and vval > uval:
                    found.add(ent)
    for key, lows in lowers.items():
        ent = key[0]
        for ldim, lval in lows:
            for vdim, vval in values.get(key, []):
                if vdim == ldim and vval < lval:
                    found.add(ent)
    return found


def main() -> int:
    defective, clean = generate_corpus(seed=1, n_docs=24)

    tp = fp = fn = 0
    per_class = {c: {"seeded": 0, "found": 0} for c in CLASSES}

    for doc in defective:
        truth = {d.entity for d in doc.defects}
        got = baseline_findings(doc.text)
        tp += len(truth & got)
        fn += len(truth - got)
        fp += len(got - truth)
        for d in doc.defects:
            per_class[d.cls]["seeded"] += 1
            if d.entity in got:
                per_class[d.cls]["found"] += 1

    false_alarms = sum(len(baseline_findings(d.text)) for d in clean)
    fp += false_alarms

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0

    veritas = json.loads(
        (Path(__file__).resolve().parents[1] / "web" / "data.json").read_text(encoding="utf-8")
    )["bench"]

    print("Baseline: a steelmanned regex detector, same corpus, same metric")
    print("=" * 70)
    print(f"{'':28} {'regex baseline':>16} {'VERITAS':>10}")
    print(f"{'precision':28} {precision:>16.2f} {veritas['precision']:>10.2f}")
    print(f"{'recall':28} {recall:>16.2f} {veritas['recall']:>10.2f}")
    print(f"{'false alarms on clean docs':28} {false_alarms:>16} {veritas['false_alarm']:>10.0f}")
    print()
    print("Recall by defect class - where the gap actually is:")
    for c in CLASSES:
        s, f = per_class[c]["seeded"], per_class[c]["found"]
        r = f / s if s else 0.0
        print(f"  {c:28} {f:>3}/{s:<3}  {r:>5.0%}")
    print()
    print("Read this honestly, because the result is not the flattering one:")
    print()
    print("  On every defect that is VISIBLE IN THE TEXT, a good regex ties VERITAS")
    print("  at 12/12. Unit conversion included - a lookup table handles it. The")
    print("  entire measured gap is one class, and it is the one with no sentence to")
    print("  match: `missing_obligation`, a judgment that was required and never")
    print("  written. No pattern over text can find an absence.")
    print()
    print("  Two things this corpus flatters the baseline on, stated so nobody")
    print("  quotes 0.75 as the whole story:")
    print()
    print("   1. The documents are TEMPLATE-GENERATED, which is the best possible")
    print("      case for a regex and the worst possible evidence for one. Real")
    print("      requirement prose varies in phrasing; the N-version compile plane")
    print("      exists for that, and this benchmark cannot measure it. Coverage on")
    print("      wild documents is kill-signal 1 and remains unmeasured.")
    print()
    print("   2. The baseline scored 0.62 until kelvin was added to its unit table -")
    print("      four bound conflicts that it dropped SILENTLY, with no output at")
    print("      all. That is the difference that survives on real documents: an")
    print("      unknown unit is an explicit UNVERIFIABLE here, and nothing there.")
    print("      A detector whose failures are invisible cannot be trusted with a")
    print("      merge gate, whatever it scores on a corpus you built for it.")
    print()
    print("  And neither number is a proof object. The baseline cannot say at what")
    print("  assurance it decided, cannot name a minimal core, and emits nothing a")
    print("  third party can re-check offline.")
    print()
    print("Reproduce: python tools/baseline_bench.py  |  veritas bench")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
