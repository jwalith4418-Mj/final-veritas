"""
Structured-output payloads for every model task in VERITAS.

Kept in one file for one reason: a schema is an *interface between an untrusted
component and a trusted one*, and interfaces that live next to their callers
drift. Every schema here is deliberately narrow — the model is given the smallest
vocabulary that can express what we need, because every field it is allowed to
invent is a field we have to validate.

Note what is absent from all of them: there is no `verdict` field, no
`assurance` field, no `confidence` field the system reads. A model cannot report
a verdict it has no slot to write into, which is a cheaper enforcement mechanism
than a code review.
"""

from __future__ import annotations

from typing import Any, Dict

#: Extraction: prose/PDF/image -> atomic candidate requirement statements.
#: `quote` is mandatory and is checked against the source; a statement whose
#: quote does not appear in the source document is discarded before it reaches
#: the compiler, which makes fabricated requirements structurally unable to
#: enter the pipeline.
EXTRACTION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "quote": {"type": "string", "description": "verbatim span from the source"},
                    "normalised": {
                        "type": "string",
                        "description": "one atomic assertion, one subject, one comparator, one quantity",
                    },
                    "subject": {"type": "string"},
                    "property": {"type": "string"},
                    "page": {"type": "integer"},
                    "section": {"type": "string"},
                    "kind": {
                        "type": "string",
                        "enum": ["requirement", "measurement", "assumption", "prose"],
                    },
                },
                "required": ["quote", "normalised", "kind"],
            },
        }
    },
    "required": ["statements"],
}

#: Repair: given an unsatisfiable core, propose *edits*, never verdicts.
REPAIR_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "repairs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "which core member to change"},
                    "replacement": {
                        "type": "string",
                        "description": "a CEL-V proposition replacing it",
                    },
                    "engineering_rationale": {"type": "string"},
                    "cost_driver": {
                        "type": "string",
                        "enum": ["mass", "power", "schedule", "material", "requalification", "none"],
                    },
                },
                "required": ["target", "replacement", "engineering_rationale"],
            },
        }
    },
    "required": ["repairs"],
}

#: Narration: prose only. Numbers are supplied to the model and the output is
#: checked token-by-token against the certificate set before anyone sees it.
NARRATION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "business_impact": {"type": "string"},
        "recommended_action": {"type": "string"},
    },
    "required": ["headline", "summary", "recommended_action"],
}

#: Adversarial paraphrase: the flywheel input.
ADVERSARY_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "variants": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "strategy": {
                        "type": "string",
                        "enum": [
                            "passive_voice",
                            "unit_alias",
                            "nested_clause",
                            "table_style",
                            "regional_phrasing",
                            "negation",
                            "compound",
                        ],
                    },
                    "meaning_preserved": {"type": "boolean"},
                },
                "required": ["text", "strategy", "meaning_preserved"],
            },
        }
    },
    "required": ["variants"],
}

#: Conflict pre-filter: a *search heuristic* over a large requirement set.
#: Returns candidate pairs only. Every pair it names is then decided by the
#: solver; every pair it omits is declared as unexamined.
PREFILTER_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "candidate_pairs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "a": {"type": "integer"},
                    "b": {"type": "integer"},
                    "shared_quantity": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["a", "b", "shared_quantity"],
            },
        }
    },
    "required": ["candidate_pairs"],
}
