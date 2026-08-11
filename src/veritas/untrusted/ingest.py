"""
Multimodal ingestion — the front door nobody else has (§8, extended).

The bottleneck in requirements verification has never been the solver. It is that
the requirements are in a 300-page supplier PDF, a scanned interface control
document, a photograph of a whiteboard, or a table whose column headers are three
merged cells. Every formal-methods tool in existence starts *after* someone has
retyped that into a structured format, and that retyping is the cost.

A frontier model's native document and image understanding removes that step, and
it is the single capability in this system with no offline substitute. It is *not*
a single-vendor dependency: `providers.py` declares which surfaces accept a raw
PDF and which take images only, and a vendor that cannot honour a part abstains
with a named reason rather than mangling the request. The capability is required;
the vendor supplying it is not.

**What it is not allowed to do.** Extraction is segmentation and transcription,
not judgment. Three enforcement mechanisms, in order of strength:

1. **Quote grounding.** Every extracted statement must carry a verbatim `quote`.
   For text sources the quote is checked against the source and a statement whose
   quote is not present is *discarded* — a hallucinated requirement cannot enter
   the pipeline, because entry requires a substring that exists. For image and
   PDF sources the quote cannot be checked mechanically, so the statement is
   admitted at a *lower* provenance class and the certificate says so.
2. **No formalisation.** Extraction emits English. The CEL-V still comes from the
   N-version fleet, and the verdict still comes from a decision procedure.
3. **No numbers of its own.** The system instruction forbids introducing a
   quantity absent from the source, and `IngestedStatement.numbers_grounded()`
   re-checks it against the quote for text sources.
"""

from __future__ import annotations

import base64
import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..judgment.model import Provenance
from .client import ModelClient, ModelReply, Part
from .schemas import EXTRACTION_SCHEMA

SYSTEM = (
    "You are a requirements *transcriber* for a formal verification system. You do not "
    "judge, evaluate, approve or reject anything.\n"
    "Task: find every sentence, table row or annotation in the supplied material that "
    "asserts a checkable quantitative fact about an engineering item, and emit it as an "
    "atomic statement.\n"
    "Rules, all mandatory:\n"
    "1. `quote` MUST be a verbatim span copied character-for-character from the source. "
    "If you cannot copy it exactly, omit the statement entirely.\n"
    "2. `normalised` MUST contain exactly one subject, one comparator and one quantity. "
    "Split compound requirements ('mass under 5 kg and power under 2 W') into separate "
    "statements.\n"
    "3. Every number and unit in `normalised` MUST also appear in `quote`. Never convert "
    "units, never round, never infer a value, never complete a partial specification.\n"
    "4. Table rows: reconstruct the implied sentence from the row and its headers, and "
    "quote the row.\n"
    "5. Headings, rationale, background and narrative prose are `kind: prose`. Do not "
    "invent requirements to fill them.\n"
    "6. If the material contains no checkable assertion, return an empty list. An empty "
    "list is a correct answer."
)

#: A *quantity* numeral: one not glued to an identifier. `Bus_1` and `A320` carry
#: digits that are part of a name, not a measurement, and checking them against the
#: quote rejects correct transcriptions for no safety benefit.
_NUM = re.compile(r"(?<![A-Za-z_0-9])-?\d[\d,]*(?:\.\d+)?")

#: Suffixes a model may read natively as documents/images (subject to the
#: active provider's declared capabilities). Anything else is
#: treated as text and read as UTF-8.
BINARY_MIME = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".heic": "image/heic",
    ".gif": "image/gif",
}


@dataclass(frozen=True)
class IngestedStatement:
    quote: str
    normalised: str
    kind: str
    page: int = 0
    section: str = ""
    subject: str = ""
    prop_name: str = ""
    #: "verbatim" when the quote was found in the source text; "unverified" when
    #: the source was an image or PDF and no mechanical check was possible.
    quote_status: str = "unverified"
    source_hash: str = ""
    source_ref: str = ""

    @property
    def is_requirement(self) -> bool:
        return self.kind in ("requirement", "measurement")

    def numbers_grounded(self) -> bool:
        """Every number in the normalised form must appear in the quote.

        Cheap, deterministic, and it catches the specific failure that matters:
        a model that transcribes '150 kg' as '105 kg', or that helpfully converts
        pounds to kilograms and thereby manufactures a number no human wrote.
        """
        q = _NUM.findall(self.quote.replace(",", ""))
        n = _NUM.findall(self.normalised.replace(",", ""))
        qs = {x.rstrip("0").rstrip(".") if "." in x else x for x in q}
        return all((x.rstrip("0").rstrip(".") if "." in x else x) in qs for x in n)

    def provenance(self) -> Provenance:
        """Provenance that tells the truth about how the span was obtained.

        A verbatim-checked quote from a text document is a `DOC` span. An
        unchecked quote lifted from a scanned image by a language model is
        *also* only a DOC span — VERITAS has no mechanism that would let it be
        more — but the citation records that no mechanical check was possible, so
        a reviewer reading the certificate can see exactly which of the two they
        are looking at.
        """
        loc = f"p{self.page}" if self.page else (self.section or "span")
        return Provenance.doc(self.source_hash, f"{loc}:{self.quote_status}:{self.quote[:80]}")

    def as_dict(self) -> Dict[str, Any]:
        return {
            "quote": self.quote,
            "normalised": self.normalised,
            "kind": self.kind,
            "page": self.page,
            "section": self.section,
            "quote_status": self.quote_status,
            "numbers_grounded": self.numbers_grounded(),
            "source_ref": self.source_ref,
        }


@dataclass
class IngestResult:
    statements: Tuple[IngestedStatement, ...] = ()
    #: Statements the model produced that failed a grounding check and were
    #: dropped. Reported, never silently discarded: the count is the honest
    #: measure of how much the extractor is confabulating.
    rejected: Tuple[Dict[str, str], ...] = ()
    error: str = ""
    source_ref: str = ""
    source_hash: str = ""
    modality: str = "text"
    request_hash: str = ""
    replayed: bool = False
    usage: Dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.error

    @property
    def requirements(self) -> List[IngestedStatement]:
        return [s for s in self.statements if s.is_requirement]

    @property
    def rejection_rate(self) -> float:
        total = len(self.statements) + len(self.rejected)
        return len(self.rejected) / total if total else 0.0

    def as_text(self) -> str:
        """The extracted statements as a Markdown document `veritas ci` can read.

        This is the join between the untrusted plane and the deterministic plane,
        and it is deliberately a *file of English sentences* rather than a
        structure: the untrusted plane hands over prose and nothing else, so the
        existing compile → certify path is unchanged and stays the single place
        verdicts are produced.
        """
        return "\n".join(f"- {s.normalised}" for s in self.requirements)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_ref": self.source_ref,
            "source_hash": self.source_hash,
            "modality": self.modality,
            "statements": [s.as_dict() for s in self.statements],
            "rejected": list(self.rejected),
            "rejection_rate": round(self.rejection_rate, 3),
            "error": self.error,
            "request_hash": self.request_hash,
            "replayed": self.replayed,
            "usage": self.usage,
        }


def _hash_bytes(b: bytes) -> str:
    return "b3:" + hashlib.sha256(b).hexdigest()[:32]


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def ingest_bytes(
    client: ModelClient,
    data: bytes,
    *,
    mime_type: str,
    source_ref: str = "",
    source_text: Optional[str] = None,
) -> IngestResult:
    """Extract candidate statements from an arbitrary document or image."""
    src_hash = _hash_bytes(data)
    modality = "text" if mime_type.startswith("text/") else mime_type

    if mime_type.startswith("text/"):
        parts: Sequence[Part] = [Part(text=data.decode("utf-8", errors="replace"))]
        source_text = source_text if source_text is not None else data.decode("utf-8", "replace")
    else:
        parts = [
            Part(mime_type=mime_type, data_b64=base64.b64encode(data).decode()),
            Part(text="Transcribe every checkable quantitative assertion in this document."),
        ]

    reply: ModelReply = client.generate(SYSTEM, parts, schema=EXTRACTION_SCHEMA, thinking_budget=0)
    base = IngestResult(
        source_ref=source_ref,
        source_hash=src_hash,
        modality=modality,
        request_hash=reply.request_hash,
        replayed=reply.replayed,
        usage=reply.usage.as_dict(client.config.model),
    )
    if not reply.ok:
        base.error = reply.error or "empty reply"
        return base
    obj = reply.json()
    if not isinstance(obj, dict) or not isinstance(obj.get("statements"), list):
        base.error = "extraction reply did not match schema"
        return base

    haystack = _norm(source_text) if source_text is not None else None
    kept: List[IngestedStatement] = []
    dropped: List[Dict[str, str]] = []
    for raw in obj["statements"]:
        if not isinstance(raw, dict):
            continue
        quote = str(raw.get("quote", "")).strip()
        normalised = str(raw.get("normalised", "")).strip()
        kind = str(raw.get("kind", "prose")).strip() or "prose"
        if not quote or not normalised:
            dropped.append({"reason": "missing quote or normalised form", "text": normalised or quote})
            continue

        status = "unverified"
        if haystack is not None:
            if _norm(quote) in haystack:
                status = "verbatim"
            else:
                dropped.append({"reason": "quote not present in source", "text": quote})
                continue

        st = IngestedStatement(
            quote=quote,
            normalised=normalised,
            kind=kind,
            page=int(raw.get("page") or 0),
            section=str(raw.get("section", "")),
            subject=str(raw.get("subject", "")),
            prop_name=str(raw.get("property", "")),
            quote_status=status,
            source_hash=src_hash,
            source_ref=source_ref,
        )
        if st.is_requirement and not st.numbers_grounded():
            dropped.append({"reason": "number in statement absent from quote", "text": normalised})
            continue
        kept.append(st)

    base.statements = tuple(kept)
    base.rejected = tuple(dropped)
    return base


def ingest_path(client: ModelClient, path: str | Path) -> IngestResult:
    """Ingest a file, choosing the modality from its suffix."""
    p = Path(path)
    if not p.exists():
        return IngestResult(error=f"no such file: {p}", source_ref=str(p))
    suffix = p.suffix.lower()
    mime = BINARY_MIME.get(suffix)
    data = p.read_bytes()
    if mime is None:
        return ingest_bytes(
            client,
            data,
            mime_type="text/plain",
            source_ref=str(p),
            source_text=data.decode("utf-8", "replace"),
        )
    return ingest_bytes(client, data, mime_type=mime, source_ref=str(p))
