"""
Tabular ingestion (ARCHITECTURE §21.3).

"Excel?" — yes, Excel. The mass budget, the power budget, the link budget and the
thermal margin table live in a spreadsheet on a shared drive, and that is where
the double-counted 4 kg is. Refusing to meet the artifact where it lives is how
verification products die of purity.

A budget table maps to exactly one CEL-V construct: a **rollup with declared
completeness** (§4.1). The declaration is the point. A rollup over a family that
is not known to enumerate every contributor is *refused* rather than assumed
closed (`encode.rollup_to_cmp`) — which is precisely the defect class the
spreadsheet cannot detect about itself.

CSV in, judgments out. No xlsx dependency: `xlsx -> csv` is a one-line export
every engineer already knows, and taking a binary-format dependency into the
verification plane for the sake of saving that export would be an unforced error.
"""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Dict, List

from ..celv.ast import Rollup, Sym
from ..compile.corpus import resolve_unit, slug
from ..judgment.model import Binding, Judgment, Kind, Provenance


@dataclass
class BudgetRow:
    item: str
    value: Fraction
    unit: str
    source: str = ""


@dataclass
class Budget:
    name: str
    rows: List[BudgetRow]
    limit: Fraction
    limit_unit: str
    complete: bool
    #: Where the "is this family complete?" answer came from. `complete=True`
    #: without a stated basis is refused by `to_judgment`.
    completeness_basis: str = ""


def parse_budget_csv(
    text: str,
    name: str,
    limit: str,
    limit_unit: str,
    complete: bool,
    completeness_basis: str = "",
    doc: str = "budget.csv",
) -> Budget:
    """Expected columns (case-insensitive): item, value, unit[, source]."""
    rdr = csv.DictReader(io.StringIO(text))
    rows: List[BudgetRow] = []
    for i, rec in enumerate(rdr, start=2):
        low = {(k or "").strip().lower(): (v or "").strip() for k, v in rec.items()}
        item, value, unit = low.get("item"), low.get("value"), low.get("unit")
        if not item or not value or not unit:
            continue
        u = resolve_unit(unit)
        if u is None:
            raise ValueError(f"{doc}:{i}: unknown unit {unit!r} — inventing a unit is unrepresentable")
        rows.append(BudgetRow(item, Fraction(value), u, low.get("source", f"{doc}#L{i}")))
    lu = resolve_unit(limit_unit)
    if lu is None:
        raise ValueError(f"unknown limit unit {limit_unit!r}")
    return Budget(name, rows, Fraction(limit), lu, complete, completeness_basis)


def to_judgment(b: Budget, doc_hash: str = "") -> Judgment:
    """A budget table is a rollup judgment. Completeness must be *declared*.

    Refusing `complete=True` without a basis is the single most valuable thing
    this adapter does: "the sum of the rows I happen to have" is not "the sum of
    the contributors", and the gap between those two is where mass budgets go
    wrong.
    """
    if b.complete and not b.completeness_basis:
        raise ValueError(
            "declaring an index family complete requires a stated basis (e.g. 'CAD BOM "
            "export rev C, 41 of 41 parts'). Undeclared completeness is a type error, "
            "not a default (ARCHITECTURE §4.1)."
        )
    terms = []
    bindings: List[Binding] = []
    for r in b.rows:
        sym = f"{slug(b.name)}.{slug(r.item)}"
        terms.append(Sym(sym))
        bindings.append(
            Binding(
                symbol=sym,
                unit=r.unit,
                value=r.value,
                provenance=Provenance.doc(doc_hash or "budget", r.source),
            )
        )
    limit_sym = f"{slug(b.name)}.limit"
    bindings.append(
        Binding(
            symbol=limit_sym,
            unit=b.limit_unit,
            value=b.limit,
            provenance=Provenance.doc(doc_hash or "budget", "limit"),
        )
    )
    prop = Rollup(
        tuple(terms),
        "<=",
        Sym(limit_sym),
        complete=b.complete,
        family=slug(b.name),
    )
    return Judgment(
        kind=Kind.SATISFACTION,
        proposition=prop,
        bindings=tuple(bindings),
        statement=(
            f"{b.name}: {len(b.rows)} contributors must not exceed {b.limit}[{b.limit_unit}] "
            f"(family declared {'complete: ' + b.completeness_basis if b.complete else 'partial'})"
        ),
        label=f"budget:{slug(b.name)}",
    )


def detect_double_count(b: Budget) -> List[Dict[str, Any]]:
    """Flag rows whose item names collide after normalisation.

    Not a verification result — a *finding* about the table. Printed as such:
    the checker cannot know whether two rows named "Harness" are the same harness.
    """
    seen: Dict[str, List[BudgetRow]] = {}
    for r in b.rows:
        seen.setdefault(slug(r.item).lower(), []).append(r)
    return [
        {
            "normalised_item": k,
            "rows": [{"item": r.item, "value": str(r.value), "unit": r.unit, "source": r.source} for r in v],
            "note": (
                "two or more rows normalise to the same item name. If they are the same "
                "contributor, the budget double-counts; if not, rename them. VERITAS "
                "cannot decide which — that is a fact about your hardware, not your table."
            ),
        }
        for k, v in sorted(seen.items())
        if len(v) > 1
    ]
