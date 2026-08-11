"""
CI mode (ARCHITECTURE §11.2, §21.1).

"Continuous (CI-mode) verification is this same machinery run on every revision."

This module is the *whole* product surface for the first six months: a command
that runs in a pull request, prints findings, writes SARIF, and exits non-zero on
error-level findings. Everything else — the graph, the ledger, the certificates —
is underneath it and invisible until someone asks.

`attach rate` (the fraction of a customer's revisions that run this) is a declared
kill-signal (§16.5): below 30% after year 1, the event-product framing was wrong.
`Run.attach_metrics` emits the number so the kill-signal is measurable from day
one rather than argued about at the end of the year.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..compile.plane import NVersionCompiler
from ..engine import Engine
from ..graph.obligations import MissingObligation, ObligationSchema, obligations
from ..graph.vkg import VKG
from ..judgment.certificate import Certificate
from ..judgment.model import Judgment, Kind, Provenance
from ..lattice import VerdictKind
from . import sarif as sarif_mod


@dataclass
class Finding:
    level: str
    text: str
    file: str
    line: int


@dataclass
class Run:
    certificates: List[Certificate] = field(default_factory=list)
    #: Set-level contradictions: the highest-value finding this tool produces.
    contradictions: List[Certificate] = field(default_factory=list)
    ambiguities: List[Dict[str, Any]] = field(default_factory=list)
    #: Sentences one formalizer could read and the fleet could not agree on. A
    #: coverage gap in VERITAS, reported as such rather than billed to the engineer
    #: as an ambiguity in their writing.
    unread: List[Dict[str, Any]] = field(default_factory=list)
    #: Sentences no member of the fleet could read at all — prose, headings,
    #: unsupported phrasings. Counted, summarised once, never annotated per line:
    #: a requirements document is mostly prose, and a tool that annotates prose
    #: is a tool that gets muted before its one true finding is seen.
    unformalisable: List[Dict[str, Any]] = field(default_factory=list)
    missing_obligations: List[MissingObligation] = field(default_factory=list)
    statements_seen: int = 0
    statements_formalised: int = 0
    graph: VKG = field(default_factory=VKG)

    @property
    def coverage(self) -> float:
        """Fraction of assertions formalisable — the declared existential metric
        (§15.1, §22.1). If this does not rise with corpus growth, the product is
        an ambiguity detector, not a verifier."""
        return self.statements_formalised / self.statements_seen if self.statements_seen else 0.0

    @property
    def unanswerable(self) -> List[Certificate]:
        """Judgments for which no evidence was supplied at all.

        A requirements document has no artifact in it. Asking "does the artifact
        satisfy this?" of a file that contains only requirements is asking a
        question the file was never going to answer, and annotating the pull
        request once per requirement to say so is how a bot gets muted — after
        which it reports nothing at all, including the contradiction it did find.

        So these are counted, summarised once, and not annotated individually.
        They are not suppressed: the count is in the metrics, and the summary line
        names exactly what evidence would answer them.
        """
        return [
            c
            for c in self.certificates
            if c.verdict.kind is VerdictKind.UNVERIFIABLE
            and set(c.verdict.missing) == set(c.judgment.free_symbols)
        ]

    @property
    def answerable(self) -> List[Certificate]:
        unanswerable = {c.id for c in self.unanswerable}
        return [c for c in self.certificates if c.id not in unanswerable]

    @property
    def errors(self) -> List[Certificate]:
        return [
            c for c in self.certificates + self.contradictions
            if c.verdict.kind is VerdictKind.FAIL
        ]

    @property
    def exit_code(self) -> int:
        return 1 if self.errors else 0

    def attach_metrics(self) -> Dict[str, Any]:
        return {
            "statements_seen": self.statements_seen,
            "statements_formalised": self.statements_formalised,
            "coverage": round(self.coverage, 4),
            "certificates": len(self.certificates),
            "fail": len(self.errors),
            "unverifiable": sum(
                1 for c in self.certificates if c.verdict.kind is VerdictKind.UNVERIFIABLE
            ),
            "unanswerable_no_evidence": len(self.unanswerable),
            "inconclusive": sum(
                1 for c in self.certificates if c.verdict.kind is VerdictKind.INCONCLUSIVE
            ),
            "ambiguous": len(self.ambiguities),
            "below_agreement_threshold": len(self.unread),
            "unformalisable": len(self.unformalisable),
            "missing_obligations": len(self.missing_obligations),
            "contradictions": len(
                [c for c in self.contradictions if c.verdict.kind is VerdictKind.FAIL]
            ),
            # ---- distillation feedstock (`veritas distill`) -----------------
            # Statements the fleet could not read, and the rendered UNSAT cores.
            # These stay in the customer's metrics file; `distill` reduces them
            # to anonymised *shapes* (numbers, names and values abstracted away)
            # before anything is shared. The flywheel is: every run teaches the
            # corpus what it cannot yet read — without the reading leaving site.
            "unformalisable_statements": [u["statement"] for u in self.unformalisable],
            "unread_statements": [u["statement"] for u in self.unread],
            "contradiction_cores": [
                (c.verdict.witness or {}).get("explanation", "").splitlines()
                for c in self.contradictions
                if c.verdict.kind is VerdictKind.FAIL
            ],
        }

    def to_sarif(self, default_file: str = "requirements.md") -> Dict[str, Any]:
        return sarif_mod.build_sarif(
            self.contradictions + self.answerable,
            self.missing_obligations,
            self.ambiguities,
            default_file,
        )

    def report(self) -> str:
        lines: List[str] = []
        m = self.attach_metrics()
        for c in self.contradictions:
            if c.verdict.kind is not VerdictKind.FAIL:
                continue
            lines.append("[CONTRADICTION] this requirement set cannot all be satisfied:")
            for l in (c.verdict.witness or {}).get("explanation", "").splitlines():
                lines.append(f"    {l}")
        for c in self.answerable:
            if c.verdict.kind is VerdictKind.PASS:
                continue
            lines.append(f"[{c.verdict.kind.value}/{c.assurance.value}] {c.judgment.rendered()}")
            msg = sarif_mod._message(c)
            for l in msg.splitlines():
                lines.append(f"    {l}")
        for a in self.ambiguities:
            lines.append(f"[AMBIGUOUS] {a['statement']!r}")
            for i, cand in enumerate(a["candidates"], 1):
                lines.append(f"    ({i}) {cand}")
        for u in self.unread:
            lines.append(
                f"[NOT READ] {u['statement']!r}"
            )
            lines.append(
                f"    Only {u['agreement']} of {u['n_versions']} formalizers could read this. "
                f"That is a gap in VERITAS, not a defect in your requirement."
            )
            if u["reading"]:
                lines.append(f"    The one reading proposed, for your judgement: {u['reading']}")
        for o in self.missing_obligations:
            lines.append(f"[MISSING_OBLIGATION] {o.explanation}")
        if self.unformalisable:
            lines.append("")
            lines.append(
                f"{len(self.unformalisable)} statement(s) contained no quantitative "
                f"assertion this fleet can read (prose, headings, or unsupported "
                f"phrasing). They count against VERITAS coverage, not against your "
                f"document, and they feed `veritas distill`."
            )
        if self.unanswerable:
            syms = sorted({s for c in self.unanswerable for s in c.verdict.missing})
            lines.append("")
            lines.append(
                f"{len(self.unanswerable)} requirement(s) state a bound but supply no "
                f"value to check it against. That is normal for a requirements "
                f"document — it is not a defect, and it is reported here once rather "
                f"than annotated {len(self.unanswerable)} times."
            )
            lines.append(
                "  To decide them, bind: " + ", ".join(syms[:8])
                + (f", and {len(syms) - 8} more" if len(syms) > 8 else "")
            )
        lines.append("")
        lines.append(
            f"{m['certificates']} certificates | {m['contradictions']} CONTRADICTION | "
            f"{m['fail']} FAIL | {m['unverifiable']} UNVERIFIABLE | "
            f"{m['ambiguous']} AMBIGUOUS | {m['missing_obligations']} MISSING_OBLIGATION | "
            f"coverage {m['coverage']:.0%}"
        )
        return "\n".join(lines)


_SENT_RE = re.compile(r"(?<=[.;])\s+(?=[A-Z(])")


def split_statements(text: str) -> List[Tuple[int, str]]:
    """(line_number, sentence). Line numbers are 1-based and point at the line the
    sentence *starts* on, which is what a PR annotation needs."""
    out: List[Tuple[int, str]] = []
    for i, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith(("#", "//", "<!--", "|")):
            continue
        line = re.sub(r"^[-*+]\s+", "", line)
        line = re.sub(r"^\d+[.)]\s+", "", line)
        for piece in _SENT_RE.split(line):
            sent = piece.strip()
            if len(sent) > 8:
                out.append((i, sent))
    return out


def run(
    text: str,
    engine: Engine,
    compiler: NVersionCompiler,
    kind: Kind = Kind.SATISFACTION,
    schemas: Sequence[ObligationSchema] = (),
    doc_hash: str = "",
    file: str = "requirements.md",
) -> Run:
    """Compile, certify, close over obligations. Deterministic end to end."""
    r = Run()
    for line, sentence in split_statements(text):
        r.statements_seen += 1
        cr = compiler.compile(
            sentence,
            kind,
            hints={"doc_hash": doc_hash, "span": f"L{line}"},
            statement_provenance=Provenance.doc(doc_hash or "inline", f"L{line}"),
            label=f"{file}:L{line}",
        )
        if cr.judgment is None:
            if cr.ambiguous:
                # A real ambiguity: two or more distinct readings. A finding about
                # the requirement.
                r.ambiguities.append(
                    {"statement": sentence, "candidates": list(cr.display), "line": line}
                )
            elif cr.method == "all_failed":
                # No member produced a reading. Out of scope for the fleet as it
                # stands — a VERITAS coverage fact, recorded for the coverage
                # metric and the distillation loop (`veritas distill`), not a
                # finding against the document.
                r.unformalisable.append(
                    {"statement": sentence, "line": line,
                     "errors": list(cr.display)}
                )
            elif cr.method == "insufficient_agreement":
                # One reading, too few readers. Our gap, not theirs.
                r.unread.append(
                    {"statement": sentence, "reading": cr.display[0] if cr.display else "",
                     "agreement": cr.faithfulness.agreement,
                     "n_versions": cr.faithfulness.n_versions, "line": line}
                )
            continue
        r.statements_formalised += 1
        r.graph.add(cr.judgment)
    for jid in r.graph.topo_order():
        c = engine.certify(r.graph.judgments[jid])
        r.graph.record(jid, c.verdict)
        r.certificates.append(c)
    if schemas:
        r.missing_obligations = obligations(r.graph, schemas)

    # The set-level question, which is the whole reason to look at a requirements
    # *document* rather than a claim.
    #
    # Certifying each statement alone answers "does the artifact satisfy this?" and
    # against a requirements doc with no artifact data the honest answer is
    # UNVERIFIABLE every time — three requirements, three shrugs, and the tool has
    # said nothing. Meanwhile the actual defect sits between two of them: 150 kg
    # and 180 kg cannot both hold, and that is decidable at A0 from the document
    # alone, with no artifact, no library and no attestation. It is the cheapest
    # true thing this system can say, so it must not be the thing it forgets to ask.
    r.contradictions = _contradictions(r.graph, engine)
    return r


def _contradictions(graph: VKG, engine: Engine) -> List[Certificate]:
    """Consistency per entity: are the requirements about each thing satisfiable?

    Grouped by entity rather than run over the whole document because a single
    global UNSAT core mixing the power budget with the mass budget is a worse
    report than two focused ones — and because the core stays minimal and legible.
    """
    from ..celv.ast import And

    by_entity: Dict[str, List[Judgment]] = {}
    for j in graph.judgments.values():
        ents = {s.rpartition(".")[0] for s in j.free_symbols if "." in s}
        for e in sorted(ents):
            by_entity.setdefault(e, []).append(j)

    out: List[Certificate] = []
    for entity in sorted(by_entity):
        js = sorted(by_entity[entity], key=lambda j: j.id)
        if len(js) < 2:
            continue
        props = [j.proposition for j in js]
        seen: Dict[str, Any] = {}
        for j in js:
            for b in j.bindings:
                if not b.is_missing:
                    seen.setdefault(b.symbol, b)
        c = engine.certify(
            Judgment(
                kind=Kind.CONSISTENCY,
                proposition=And(tuple(props)),
                bindings=tuple(seen.values()),
                statement=f"the {len(js)} stated requirements about {entity}",
                label=f"consistency:{entity}",
            ),
            record=False,
        )
        out.append(c)
    return out


def consistency_run(
    statements: Sequence[str], engine: Engine, compiler: NVersionCompiler
) -> Optional[Certificate]:
    """The requirement-set CONSISTENCY product (§16.2): are these mutually
    satisfiable? UNSAT cores come back as plain-English contradiction reports —
    the cheapest, highest-leverage entry point in the whole system."""
    from ..celv.ast import And

    props = []
    binds: List[Any] = []
    for s in statements:
        cr = compiler.compile(s, Kind.CONSISTENCY)
        if cr.judgment is None:
            continue
        props.append(cr.judgment.proposition)
        binds.extend(cr.judgment.bindings)
    if not props:
        return None
    seen: dict = {}
    for b in binds:
        seen.setdefault(b.symbol, b)
    j = Judgment(
        kind=Kind.CONSISTENCY,
        proposition=props[0] if len(props) == 1 else And(tuple(props)),
        bindings=tuple(seen.values()),
        label="requirement-set consistency",
    )
    return engine.certify(j)
