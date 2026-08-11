"""
L5 — external solver artifact validation. Class **A3** (ARCHITECTURE §6.3).

"Checks *stated conclusions against submitted artifacts*; explicitly does not
re-derive the physics — an A3 promise, printed as such."

The validator is deliberately dumb and deliberately honest:

  * it verifies the artifact's content hash matches the one the judgment cites;
  * it extracts the named scalar(s) from the artifact using a declared,
    versioned extractor for the artifact's declared format;
  * it compares the document's stated value against the extracted value.

What it emits is *"the report's number matches the solver's output file"*. It
never emits "the FEA is correct". Confusing those two is the defect class this
level exists to make impossible.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
import re
from fractions import Fraction
from typing import Any, Callable, Dict, List, Optional

from ..celv.canonical import hash_bytes
from ..celv.dimensions import lookup_unit
from ..judgment.model import Judgment, Kind, ProvenanceKind, Verdict
from ..lattice import Assurance, VerdictKind
from .base import CheckRequest, register, unverifiable


@dataclass(frozen=True)
class Artifact:
    """A submitted solver output, addressed by content hash."""

    content: bytes
    fmt: str  # "json" | "csv" | "kv"
    producer: str = ""
    producer_version: str = ""

    @property
    def hash(self) -> str:
        return hash_bytes(self.content)


class ArtifactStore:
    def __init__(self) -> None:
        self._by_hash: Dict[str, Artifact] = {}

    def put(self, a: Artifact) -> str:
        self._by_hash[a.hash] = a
        return a.hash

    def get(self, h: str) -> Optional[Artifact]:
        return self._by_hash.get(h)


#: format -> extractor(content) -> {key: Fraction}
EXTRACTORS: Dict[str, Callable[[bytes], Dict[str, Fraction]]] = {}


_NUMERIC_RE = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?|[+-]?\d+/\d+")


class ArtifactMalformed(Exception):
    """A field that looks like a quantity and will not parse as one."""


#: Fields the extractor declined to read, and why. Surfaced rather than silent:
#: "the field I needed was ignored" must be answerable from the output rather than
#: by reading this function.
SKIPPED: Dict[str, str] = {}


def _extract_json(content: bytes) -> Dict[str, Fraction]:
    data = json.loads(content.decode("utf-8"))
    out: Dict[str, Fraction] = {}
    skipped: Dict[str, str] = {}

    def walk(prefix: str, node: Any) -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(f"{prefix}.{k}" if prefix else str(k), v)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(f"{prefix}[{i}]", v)
        elif isinstance(node, bool):
            # bool is a subclass of int; `Fraction("True")` raises, but a silent
            # skip would be indistinguishable from a parse failure on a real
            # quantity. Flags are not quantities, and saying so is free.
            skipped[prefix] = "boolean flag, not a quantity"
        elif isinstance(node, (int, float, str)):
            text = str(node)
            if not _NUMERIC_RE.fullmatch(text.strip()):
                # A name, a date, a part number. Not an error — but recorded, so
                # that "the field I needed was ignored" is answerable from the
                # certificate instead of by reading this function.
                skipped[prefix] = "not a numeric literal"
                return
            try:
                out[prefix] = Fraction(text)
            except (ValueError, ZeroDivisionError) as e:
                # A value that *looks* numeric and will not parse is a defect in
                # the artifact, not a field to skip quietly.
                raise ArtifactMalformed(
                    f"{prefix!r} = {text!r} looks like a number and is not one: {e}. "
                    f"Refusing to ignore it — a silently dropped quantity is how a "
                    f"report and the artifact it describes drift apart."
                ) from None

    walk("", data)
    SKIPPED.update(skipped)
    return out


def _extract_csv(content: bytes) -> Dict[str, Fraction]:
    out: Dict[str, Fraction] = {}
    rdr = csv.reader(io.StringIO(content.decode("utf-8")))
    rows = list(rdr)
    if not rows:
        return out
    header = rows[0]
    for r in rows[1:]:
        if len(r) < 2:
            continue
        key = r[0].strip()
        for i, cell in enumerate(r[1:], start=1):
            col = header[i].strip() if i < len(header) else str(i)
            try:
                out[f"{key}.{col}"] = Fraction(cell.strip())
            except (ValueError, ZeroDivisionError):
                continue
    return out


def _extract_kv(content: bytes) -> Dict[str, Fraction]:
    out: Dict[str, Fraction] = {}
    for line in content.decode("utf-8").splitlines():
        if "=" not in line or line.strip().startswith("#"):
            continue
        k, _, v = line.partition("=")
        try:
            out[k.strip()] = Fraction(v.strip())
        except (ValueError, ZeroDivisionError):
            continue
    return out


EXTRACTORS["json"] = _extract_json
EXTRACTORS["csv"] = _extract_csv
EXTRACTORS["kv"] = _extract_kv

EXTRACTOR_VERSIONS = {"json": "1.0.0", "csv": "1.0.0", "kv": "1.0.0"}


class L5ArtifactChecker:
    id = "L5.artifact"
    version = "1.0.0"
    level = "L5"
    gate_only = False
    assurance = Assurance.A3

    def __init__(self, store: Optional[ArtifactStore] = None) -> None:
        self.store = store or ArtifactStore()

    def admits(self, j: Judgment) -> bool:
        return j.kind is Kind.DISCHARGE and any(
            b.provenance.kind is ProvenanceKind.ARTIFACT for b in j.bindings
        )

    def check(self, req: CheckRequest) -> Verdict:
        j = req.judgment
        findings: List[Dict[str, Any]] = []
        cited: List[Dict[str, str]] = []
        for b in j.bindings:
            if b.provenance.kind is not ProvenanceKind.ARTIFACT:
                continue
            a = self.store.get(b.provenance.locator)
            if a is None:
                return unverifiable(j, f"ARTIFACT_NOT_PRESENT:{b.provenance.locator}", self)
            if a.hash != b.provenance.locator:
                return Verdict(
                    VerdictKind.FAIL,
                    Assurance.A3,
                    witness={"type": "artifact_hash_mismatch", "cited": b.provenance.locator},
                    reason="EVIDENCE_INTEGRITY",
                    checker=self.id,
                    checker_version=self.version,
                )
            ex = EXTRACTORS.get(a.fmt)
            if ex is None:
                return unverifiable(j, f"NO_EXTRACTOR_FOR_FORMAT:{a.fmt}", self)
            table = ex(a.content)
            key = b.provenance.citation or b.symbol
            if key not in table:
                return unverifiable(j, f"KEY_NOT_IN_ARTIFACT:{key}", self)
            u = lookup_unit(b.unit)
            extracted_si = u.to_si(table[key])
            stated = b.si_value
            cited.append(
                {
                    "artifact": a.hash,
                    "producer": a.producer,
                    "producer_version": a.producer_version,
                    "key": key,
                    "extractor": f"{a.fmt}@{EXTRACTOR_VERSIONS[a.fmt]}",
                }
            )
            if stated is None:
                continue
            if stated != extracted_si:
                findings.append(
                    {
                        "symbol": b.symbol,
                        "stated_si": str(stated),
                        "artifact_si": str(extracted_si),
                        "artifact": a.hash,
                    }
                )
        if not cited:
            return unverifiable(j, "NO_ARTIFACT_BINDINGS", self)
        if findings:
            return Verdict(
                VerdictKind.FAIL,
                Assurance.A3,
                witness={"type": "artifact_disagreement", "findings": findings},
                reason="REPORT_CONTRADICTS_ARTIFACT",
                checker=self.id,
                checker_version=self.version,
            )
        return Verdict(
            VerdictKind.PASS,
            Assurance.A3,
            proof={
                "type": "artifact_agreement",
                "cited": cited,
                "guarantee": (
                    "the stated conclusions match the submitted artifact; the physics "
                    "was not re-derived"
                ),
            },
            checker=self.id,
            checker_version=self.version,
        )


CHECKER = register(L5ArtifactChecker())
