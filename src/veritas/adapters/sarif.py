"""
SARIF 2.1.0 output (ARCHITECTURE §21.1).

The product entry point is not a new UI. It is the code-review surface engineers
already have. SARIF is the OASIS standard that GitHub Code Scanning, GitLab,
Azure DevOps and every major IDE already ingest — so a VERITAS finding appears as
an inline annotation on the pull request that changed the requirement, with no
integration work by the customer beyond a workflow file.

This is the cheapest possible switching cost *inward* (one YAML file) and it is
deliberately paired with the cheapest possible switching cost *outward*
(certificates export; §5.2). A trust vendor that locks its customers in has
already lost the argument it is selling.

Mapping, chosen so that a reviewer never has to learn VERITAS vocabulary:
  FAIL                -> error
  AMBIGUOUS           -> warning  (a finding about the *source text*)
  UNVERIFIABLE        -> warning  (the enumerated missing set)
  MISSING_OBLIGATION  -> warning
  INCONCLUSIVE        -> note
  PASS                -> not reported (a clean review is a quiet review)
"""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List, Optional, Sequence

from ..graph.obligations import MissingObligation
from ..judgment.certificate import Certificate
from ..lattice import VerdictKind

SARIF_VERSION = "2.1.0"
SCHEMA = "https://raw.githubusercontent.com/oasis-tcs/sarif-spec/master/Schemata/sarif-schema-2.1.0.json"

_LEVEL = {
    VerdictKind.FAIL: "error",
    VerdictKind.AMBIGUOUS: "warning",
    VerdictKind.UNVERIFIABLE: "warning",
    VerdictKind.INCONCLUSIVE: "note",
}

RULES = [
    {
        "id": "VERITAS.FAIL",
        "name": "QuantitativeDefect",
        "shortDescription": {"text": "A checkable quantitative assertion is violated."},
        "fullDescription": {
            "text": (
                "A sound checker established a counterexample or an unsat core. The "
                "witness is attached and independently checkable."
            )
        },
        "defaultConfiguration": {"level": "error"},
        "help": {"text": "See the certificate's witness. The verdict is reproducible from the replay bundle."},
    },
    {
        "id": "VERITAS.AMBIGUOUS",
        "name": "AmbiguousSourceText",
        "shortDescription": {"text": "Independent formalisers disagree on what this sentence asserts."},
        "fullDescription": {
            "text": (
                "No semantic majority among N independent formalisations. This is a property "
                "of the source text, not of the checker. Rewriting the sentence resolves it."
            )
        },
        "defaultConfiguration": {"level": "warning"},
        "help": {"text": "Every candidate reading is listed. Pick one and say it in the document."},
    },
    {
        "id": "VERITAS.UNVERIFIABLE",
        "name": "MissingInput",
        "shortDescription": {"text": "The assertion cannot be evaluated; inputs are missing."},
        "fullDescription": {
            "text": "The missing set is enumerated. This is the list humans never compile."
        },
        "defaultConfiguration": {"level": "warning"},
        "help": {"text": "Supply a source for each listed symbol, or mark it MISSING explicitly."},
    },
    {
        "id": "VERITAS.MISSING_OBLIGATION",
        "name": "MissingRequiredAnalysis",
        "shortDescription": {"text": "A declared obligation schema requires an analysis that is absent."},
        "fullDescription": {
            "text": (
                "Relative to the declared schema, nothing required is absent. Reasoning "
                "outside every declared schema is undetectable in principle."
            )
        },
        "defaultConfiguration": {"level": "warning"},
        "help": {"text": "Add the required judgment, or amend the profile's schema with a rationale."},
    },
    {
        "id": "VERITAS.INCONCLUSIVE",
        "name": "Inconclusive",
        "shortDescription": {"text": "Sound machinery could not separate the cases."},
        "fullDescription": {
            "text": "Interval overlap, CI straddle, or resource exhaustion. The question is well-posed."
        },
        "defaultConfiguration": {"level": "note"},
        "help": {"text": "Tighten a bound, declare a distribution, or raise the budget."},
    },
]


def _location(cert: Certificate, default_file: str) -> Dict[str, Any]:
    prov = cert.judgment.statement_provenance
    uri, line = default_file, 1
    if prov is not None and "#" in prov.locator:
        _, _, span = prov.locator.partition("#")
        if span.startswith("L"):
            head = span[1:].split(":")[0]
            if head.isdigit():
                line = int(head)
        if prov.citation:
            uri = prov.citation
    return {
        "physicalLocation": {
            "artifactLocation": {"uri": uri},
            "region": {"startLine": max(1, line)},
        }
    }


def certificate_to_result(cert: Certificate, default_file: str) -> Optional[Dict[str, Any]]:
    v = cert.verdict.kind
    if v is VerdictKind.PASS:
        return None
    rule = f"VERITAS.{v.value}"
    msg = _message(cert)
    return {
        "ruleId": rule,
        "level": _LEVEL[v],
        "message": {"text": msg},
        "locations": [_location(cert, default_file)],
        "partialFingerprints": {"veritasJudgmentId": cert.judgment.id},
        "properties": {
            "assurance": cert.assurance.value,
            "kind": cert.judgment.kind.value,
            "certificateId": cert.id,
            "replayBundle": cert.replay.hash,
            "reading": cert.reading(),
        },
    }


def _message(cert: Certificate) -> str:
    j, v = cert.judgment, cert.verdict
    head = f"{j.rendered()}"
    if v.kind is VerdictKind.FAIL:
        w = v.witness or {}
        if w.get("type") == "unsat_core":
            return f"{w.get('explanation', head)}"
        if w.get("type") == "dimension_mismatch":
            return f"Unit soundness: {w.get('explanation')}"
        if w.get("type") == "certified_data_mismatch":
            fs = w.get("findings", [])
            bits = "; ".join(
                f"{f['symbol']} stated {f['stated']}, certified span {f['certified_span']}" for f in fs
            )
            return f"Stated value disagrees with cited certified data: {bits}"
        if w.get("type") == "artifact_disagreement":
            fs = w.get("findings", [])
            bits = "; ".join(
                f"{f['symbol']}: report says {f['stated_si']}, artifact says {f['artifact_si']}" for f in fs
            )
            return f"The report contradicts the submitted solver artifact: {bits}"
        if w.get("type") == "counterexample":
            models = w.get("models", [])
            ce = models[0] if models else {}
            return f"{head} does not hold. Counterexample: {ce}"
        return f"{head} does not hold."
    if v.kind is VerdictKind.UNVERIFIABLE:
        return f"{head} cannot be evaluated. Missing: {', '.join(v.missing) or v.reason}"
    if v.kind is VerdictKind.INCONCLUSIVE:
        return f"{head}: inconclusive ({v.reason}). Sound machinery could not separate the cases."
    return head


def obligation_to_result(o: MissingObligation, default_file: str) -> Dict[str, Any]:
    return {
        "ruleId": "VERITAS.MISSING_OBLIGATION",
        "level": "warning",
        "message": {"text": o.explanation},
        "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": default_file}, "region": {"startLine": 1}}}
        ],
        "partialFingerprints": {"veritasObligation": f"{o.schema_id}:{o.entity}"},
        "properties": {"schemaId": o.schema_id, "entity": o.entity},
    }


def ambiguity_to_result(statement: str, candidates: Sequence[str], default_file: str, line: int = 1) -> Dict[str, Any]:
    listing = "\n".join(f"  ({i + 1}) {c}" for i, c in enumerate(candidates))
    return {
        "ruleId": "VERITAS.AMBIGUOUS",
        "level": "warning",
        "message": {
            "text": (
                f"Independent formalisers read this sentence differently:\n{listing}\n"
                f"Source: {statement!r}. This is a property of the text; rewriting it resolves the finding."
            )
        },
        "locations": [
            {"physicalLocation": {"artifactLocation": {"uri": default_file}, "region": {"startLine": max(1, line)}}}
        ],
        "partialFingerprints": {"veritasAmbiguity": statement[:120]},
    }


def build_sarif(
    certificates: Iterable[Certificate],
    obligations: Iterable[MissingObligation] = (),
    ambiguities: Iterable[Dict[str, Any]] = (),
    default_file: str = "requirements.md",
    tool_version: str = "1.0.0",
) -> Dict[str, Any]:
    results: List[Dict[str, Any]] = []
    for c in certificates:
        r = certificate_to_result(c, default_file)
        if r:
            results.append(r)
    for o in obligations:
        results.append(obligation_to_result(o, default_file))
    for a in ambiguities:
        results.append(
            ambiguity_to_result(a["statement"], a["candidates"], default_file, a.get("line", 1))
        )
    return {
        "$schema": SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "VERITAS",
                        "version": tool_version,
                        "informationUri": "https://claimir.org",
                        "rules": RULES,
                    }
                },
                "results": results,
            }
        ],
    }


def dumps(sarif: Dict[str, Any]) -> str:
    return json.dumps(sarif, indent=2)
