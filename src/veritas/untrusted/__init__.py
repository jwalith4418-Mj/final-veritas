"""
The untrusted plane — five capabilities, one invariant, three interchangeable vendors.

Everything in this package sits **below the assurance lattice** (ARCHITECTURE
§1.1 principle 1). The model reads, proposes, rephrases and shortlists. It never
decides. The five capabilities, and why each is here rather than in a prompt:

| module      | what the model does                     | what stops it lying                    |
|-------------|-----------------------------------------|----------------------------------------|
| `ingest`    | reads PDFs, scans, photos, tables       | quotes are checked against the source  |
| `repair`    | proposes edits to an unsat core         | an LRA solver accepts or rejects each  |
| `narrate`   | writes the executive summary            | numeral firewall; unpublishable if not |
| `flywheel`  | generates adversarial paraphrases       | mined patterns pass an SMT equivalence |
| `prefilter` | shortlists pairs worth deciding         | sound symbol baseline; skips declared  |

`client` is the single network seam: injectable transport, retries, token
accounting, and content-addressed record/replay so an evidence pack can carry the
model calls that produced it.
"""

from .client import (
    BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_PRO_MODEL,
    Cassette,
    ModelClient,
    ModelConfig,
    ModelReply,
    Part,
    Usage,
    UsageLedger,
)
from .flywheel import FlywheelReport, Variant, generate_variants, mine
from .ingest import IngestedStatement, IngestResult, ingest_bytes, ingest_path
from .narrate import (
    GroundingReport,
    Narrative,
    check_grounding,
    facts_block,
    narrate,
    numerals,
    template_narrative,
)
from .prefilter import PrefilterResult, prefilter, symbol_overlap_pairs
from .repair import RepairProposal, RepairSession, check_repair, core_from_certificate, repair

__all__ = [
    "BASE_URL",
    "DEFAULT_MODEL",
    "DEFAULT_PRO_MODEL",
    "Cassette",
    "FlywheelReport",
    "ModelClient",
    "ModelConfig",
    "ModelReply",
    "GroundingReport",
    "IngestResult",
    "IngestedStatement",
    "Narrative",
    "Part",
    "PrefilterResult",
    "RepairProposal",
    "RepairSession",
    "Usage",
    "UsageLedger",
    "Variant",
    "check_grounding",
    "check_repair",
    "core_from_certificate",
    "facts_block",
    "generate_variants",
    "ingest_bytes",
    "ingest_path",
    "mine",
    "narrate",
    "numerals",
    "prefilter",
    "repair",
    "symbol_overlap_pairs",
    "template_narrative",
]
