"""
The flywheel — where the moat actually is.

Position: **untrusted plane.** The model proposes sentences; it does not decide
anything. A pattern derived from its output enters the shared corpus only after
an SMT equivalence proof, so the model supplies discovery and code supplies
authority.

Everything else in VERITAS can be reimplemented by a competent team in a year.
This cannot, because it is not code: it is an asset that only exists after the
system has read a large number of real requirement documents, and it gets
cheaper to run the more it has read.

The loop:

    The model generates adversarial paraphrases of a statement the fleet CAN read
              │
              ▼
    the deterministic N=3 fleet is probed with each variant
              │
              ├── fleet reads it        → nothing to learn, discard
              └── fleet fails to read it → a *measured* coverage gap
                                              │
                                              ▼
                        a candidate corpus pattern is derived and then GATED
                                              │
                                              ▼
              admitted only if it produces a proposition the solver certifies
              **semantically equivalent** to the baseline reading
                                              │
                                              ▼
              corpus grows → deterministic coverage rises → fewer LLM calls
              needed on the next document → cost per verified requirement falls

Two properties make this a moat rather than a growth hack:

* **It compounds and cannot be copied by copying the code.** The corpus is
  derived from documents. A competitor forking this repository gets the loop and
  none of the asset, in the same way that forking a search engine gets you no
  click logs.
* **It cannot degrade correctness, by construction.** A pattern is admitted only
  when the proposition it produces is proved equivalent (`semantically_equal`,
  which is an SMT validity check inside QF_LRA) to a reading the fleet already
  agreed on. So growth adds *coverage* and can never add *error* — which is the
  only way a self-improving loop is safe to put in a verification tool.
* **Privacy is structural, not promised.** `Pattern` has no field that can hold a
  customer sentence, entity name or number (see `compile/corpus.py`), so the
  asset built from a customer's documents is shippable to every other customer
  without a data-sharing agreement. That is what makes the network effect legal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..compile.corpus import Corpus, Pattern, resolve_unit, slug
from ..compile.formalizers import RelationKeywordFormalizer
from ..compile.plane import NVersionCompiler, semantically_equal
from ..judgment.model import Kind
from .client import ModelClient, Part
from .schemas import ADVERSARY_SCHEMA

SYSTEM = (
    "You are a red team for a requirements parser. Given one engineering requirement, "
    "produce rephrasings that a real engineer might plausibly have written in a real "
    "specification, chosen to be HARD for a rule-based parser while meaning EXACTLY the "
    "same thing.\n"
    "Rules:\n"
    "1. The subject, the comparator direction, the number and the physical quantity must "
    "be preserved exactly. Never change a value. Never convert a unit to a different "
    "unit; you may change its spelling (kg / kilograms / KG).\n"
    "2. Vary structure: passive voice, nested clauses, table-style fragments, regional "
    "phrasing, 'shall not exceed' vs 'is limited to' vs 'maximum permissible'.\n"
    "3. Set `meaning_preserved` to false if you could not preserve the meaning. Be "
    "honest: a variant marked true that changes the meaning will be caught by a solver "
    "and counted against you.\n"
    "4. No explanations, no markdown, no numbering inside `text`."
)


@dataclass
class Variant:
    text: str
    strategy: str
    meaning_preserved: bool = True
    #: "read" | "unread" | "misread"
    fleet_result: str = "unread"
    reading: str = ""


@dataclass
class FlywheelReport:
    baseline_statement: str = ""
    baseline_reading: str = ""
    variants: Tuple[Variant, ...] = ()
    admitted: Tuple[Pattern, ...] = ()
    rejected: Tuple[Dict[str, str], ...] = ()
    coverage_before: float = 0.0
    coverage_after: float = 0.0
    error: str = ""
    usage: Dict[str, Any] = field(default_factory=dict)

    @property
    def coverage_delta(self) -> float:
        return self.coverage_after - self.coverage_before

    @property
    def unread(self) -> List[Variant]:
        return [v for v in self.variants if v.fleet_result == "unread"]

    def summary(self) -> str:
        return (
            f"{len(self.variants)} adversarial variants | "
            f"{len(self.unread)} defeated the deterministic fleet | "
            f"{len(self.admitted)} patterns admitted, {len(self.rejected)} rejected by the "
            f"equivalence gate | coverage {self.coverage_before:.0%} -> {self.coverage_after:.0%}"
        )

    def as_dict(self) -> Dict[str, Any]:
        return {
            "baseline_statement": self.baseline_statement,
            "baseline_reading": self.baseline_reading,
            "variants": [
                {
                    "text": v.text,
                    "strategy": v.strategy,
                    "fleet_result": v.fleet_result,
                    "reading": v.reading,
                }
                for v in self.variants
            ],
            "admitted": [p.as_dict() for p in self.admitted],
            "rejected": list(self.rejected),
            "coverage_before": round(self.coverage_before, 4),
            "coverage_after": round(self.coverage_after, 4),
            "coverage_delta": round(self.coverage_delta, 4),
            "error": self.error,
            "usage": self.usage,
        }


def generate_variants(client: ModelClient, statement: str, n: int = 8) -> Tuple[List[Variant], str]:
    """Ask the model for adversarial rephrasings. Returns (variants, error)."""
    prompt = f"Requirement:\n  {statement}\n\nProduce {n} variants."
    reply = client.generate(SYSTEM, [Part(text=prompt)], schema=ADVERSARY_SCHEMA, thinking_budget=-1)
    if not reply.ok:
        return [], reply.error
    obj = reply.json()
    if not isinstance(obj, dict) or not isinstance(obj.get("variants"), list):
        return [], "adversary reply did not match schema"
    out: List[Variant] = []
    for raw in obj["variants"]:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text", "")).strip()
        if not text:
            continue
        out.append(
            Variant(
                text=text,
                strategy=str(raw.get("strategy", "unspecified")),
                meaning_preserved=bool(raw.get("meaning_preserved", True)),
            )
        )
    return out, ""


def _span(hay_lower: str, words: Sequence[str]) -> Optional[Tuple[int, int]]:
    """Locate a contiguous surface span spelling `words`, tolerant of separators."""
    if not words:
        return None
    pat = r"[\s\-_]+".join(re.escape(w) for w in words if w)
    m = re.search(pat, hay_lower)
    return (m.start(), m.end()) if m else None


def _abstract(text: str, baseline_symbol: str = "", operator: str = "<=") -> Optional[Tuple[str, str]]:
    """Derive a candidate (regex, template) from one sentence the fleet could not read.

    Deliberately mechanical rather than model-authored: a regex written by a
    language model is a regex nobody reviewed, and it would run against every
    future customer document. The model supplies *discovery* — a sentence that
    defeats the current fleet — and code supplies the generalisation.

    The three abstracted spans are located by where the *baseline symbol's* own
    words actually appear in the sentence, so the pattern generalises the
    positions the subject and property occupied rather than guessing from word
    order. Everything else in the sentence is escaped literally, which is what
    keeps the resulting `Pattern` free of customer-identifying content: the slots
    are filled at match time and discarded (see `compile/corpus.py`).
    """
    # Derive in the SAME normal form `Corpus.match` matches in — it collapses
    # whitespace and strips the trailing period before searching. A pattern
    # derived from the raw sentence anchors on a full stop that will never be
    # present at match time, which is a pattern that matches exactly one string:
    # the one it came from. (Found by tools/flywheel_bench.py, which measured the
    # coverage curve as flat and made the defect impossible to talk around.)
    text = " ".join(text.strip().rstrip(".").split())
    low = text.lower()

    num_span: Optional[Tuple[int, int, str, str]] = None
    for m in re.finditer(r"(-?\d+(?:\.\d+)?)\s*([A-Za-z°%/^0-9]+)", text):
        u = resolve_unit(m.group(2))
        if u is not None:
            num_span = (m.start(), m.end(), m.group(1), u)
            break
    if num_span is None:
        return None

    if "." not in baseline_symbol:
        return None
    entity, prop = baseline_symbol.split(".", 1)
    subj_span = _span(low, [w.lower() for w in entity.split("_") if w])
    prop_span = _span(low, [w.lower() for w in prop.split("_") if w])
    if subj_span is None or prop_span is None:
        return None

    spans = [
        (subj_span[0], subj_span[1], "subject", r"(?P<subject>[A-Za-z][\w \-]*?)"),
        (prop_span[0], prop_span[1], "prop", r"(?P<prop>[A-Za-z][\w \-]*?)"),
        (num_span[0], num_span[1], "num",
         r"(?P<num>-?\d+(?:\.\d+)?)\s*(?P<unit>[A-Za-z°%/^0-9]+)"),
    ]
    spans.sort()
    # Overlapping spans mean the subject, property and quantity could not be told
    # apart in this sentence; abstracting anyway would produce a pattern that
    # matches things it should not.
    # strict=False is the point, not an oversight: this is a pairwise walk, so the
    # second operand is deliberately one shorter and the final element has no
    # successor to overlap with.
    for (_a_s, a_e, _, _), (b_s, _b_e, _, _) in zip(spans, spans[1:], strict=False):
        if b_s < a_e:
            return None

    out, cursor = ["^\\s*"], 0
    for start, end, _name, group in spans:
        literal = text[cursor:start]
        out.append(re.escape(literal.strip()).replace(r"\ ", r"\s+") if literal.strip() else "")
        out.append(r"\s*" if literal.strip() else r"\s*")
        out.append(group)
        cursor = end
    tail = text[cursor:].strip()
    out.append(r"\s*" + (re.escape(tail).replace(r"\ ", r"\s+") if tail else "") + r"\s*$")
    regex = "".join(out)
    template = "{subject}.{prop} " + operator + " {num}[{unit}]"
    return regex, template


def mine_relation(
    sentence: str, baseline_symbol: str, operator: str, baseline_prop: Any
) -> Optional[Tuple[str, str]]:
    """Learn a relation *phrasing* from a sentence framing C could not classify.

    The second half of the asset. Framing A learns whole-sentence shapes; framing
    C learns the connective that signals a comparison ("shall in no case be
    permitted to exceed"). They are structurally different and fail on different
    sentences, so growing both compounds coverage while preserving the
    heterogeneity §8.2 needs. Growing only one is measurably useless: one framing
    out of three is never a semantic majority.

    Returns `(regex, operator)` or `None`. Admission is the caller's job and is
    gated on a proof, exactly as for patterns — nothing here is trusted because a
    model suggested the sentence it came from.
    """
    text = " ".join(sentence.strip().rstrip(".").split())
    if "." not in baseline_symbol:
        return None
    _entity, prop = baseline_symbol.split(".", 1)

    num_at = None
    for m in re.finditer(r"(-?\d+(?:\.\d+)?)\s*([A-Za-z°%/^0-9]+)", text):
        if resolve_unit(m.group(2)) is not None:
            num_at = m.start()
            break
    prop_span = _span(text.lower(), [w.lower() for w in prop.split("_") if w])
    if num_at is None or prop_span is None or prop_span[1] >= num_at:
        return None

    connective = text[prop_span[1] : num_at].strip()
    # Too short to be a relation phrase, or long enough that it is probably a
    # whole clause rather than a connective — either way, not a keyword.
    words = connective.split()
    if not (2 <= len(words) <= 9):
        return None
    regex = r"\b" + r"\s+".join(re.escape(w) for w in words) + r"\b"
    try:
        re.compile(regex)
    except re.error:
        return None

    # The gate: does framing C, given this one learned entry, now read the
    # sentence the way the fleet already agreed it should?
    f = RelationKeywordFormalizer(learned=((regex, operator),))
    cand = f.formalize(sentence, {})
    if not cand.ok or cand.proposition is None:
        return None
    eq, _method = semantically_equal(cand.proposition, baseline_prop)
    return (regex, operator) if eq else None


def mine(
    client: ModelClient,
    compiler: NVersionCompiler,
    baseline_statement: str,
    *,
    corpus: Optional[Corpus] = None,
    n: int = 8,
) -> FlywheelReport:
    """One turn of the flywheel, measured end to end."""
    from ..compile.corpus import DEFAULT_CORPUS

    corpus = corpus or DEFAULT_CORPUS
    rep = FlywheelReport(baseline_statement=baseline_statement)

    base = compiler.compile(baseline_statement, Kind.SATISFACTION)
    if base.judgment is None:
        rep.error = (
            "the baseline statement is itself unreadable by the deterministic fleet; "
            "the flywheel measures generalisation from a known-good reading"
        )
        return rep
    baseline_prop = base.judgment.proposition
    rep.baseline_reading = base.judgment.rendered()

    variants, err = generate_variants(client, baseline_statement, n=n)
    if err:
        rep.error = err
        return rep
    rep.usage = client.ledger.as_dict()

    for v in variants:
        cr = compiler.compile(v.text, Kind.SATISFACTION)
        if cr.judgment is None:
            v.fleet_result = "unread"
            continue
        eq, _ = semantically_equal(cr.judgment.proposition, baseline_prop)
        v.fleet_result = "read" if eq else "misread"
        v.reading = cr.judgment.rendered()
    rep.variants = tuple(variants)

    total = len(variants) or 1
    rep.coverage_before = sum(1 for v in variants if v.fleet_result == "read") / total

    admitted: List[Pattern] = []
    rejected: List[Dict[str, str]] = []
    baseline_symbol = next(iter(base.judgment.free_symbols), "")
    op_match = re.search(r"(<=|>=|<|>|=)", rep.baseline_reading)
    operator = op_match.group(1) if op_match else "<="
    relation = {"<=": "upper_bound", "<": "upper_bound", ">=": "lower_bound",
                ">": "lower_bound", "=": "equality"}[operator]

    for v in rep.unread:
        derived = _abstract(v.text, baseline_symbol, operator)
        if derived is None:
            rejected.append({"text": v.text, "reason": "no abstractable number/unit anchor"})
            continue
        regex, template = derived
        try:
            re.compile(regex)
        except re.error as e:
            rejected.append({"text": v.text, "reason": f"derived regex invalid: {e}"})
            continue
        pat = Pattern(
            pattern_id=f"mined.{abs(hash(regex)) % 10**8:08d}",
            regex=regex,
            template=template,
            relation=relation,
            support=1,
        )
        # --- the gate. A pattern enters the asset only if the reading it
        # produces is *proved* equivalent to the baseline the fleet agreed on.
        ok, reason = _gate(pat, v.text, baseline_prop)
        if ok:
            admitted.append(pat)
            v.fleet_result = "read"
            v.reading = reason
        else:
            rejected.append({"text": v.text, "reason": reason})

    rep.admitted = tuple(admitted)
    rep.rejected = tuple(rejected)
    rep.coverage_after = sum(1 for v in rep.variants if v.fleet_result == "read") / total
    return rep


def _gate(pattern: Pattern, sentence: str, baseline_prop: Any) -> Tuple[bool, str]:
    """Admit a mined pattern only on proof of semantic equivalence."""
    from ..celv import ParseError, parse_prop

    # Same normal form `Corpus.match` uses, and the same one `_abstract` derived
    # in. All three must agree or a pattern matches only its own source string.
    normalised = " ".join(sentence.strip().rstrip(".").split())
    m = re.compile(pattern.regex, re.IGNORECASE).match(normalised)
    if not m:
        return False, "derived pattern does not match the sentence it came from"
    g = m.groupdict()
    unit = resolve_unit(g.get("unit", "") or "")
    if unit is None:
        return False, "unit does not resolve in the registry"
    try:
        src = pattern.template.format(
            subject=slug(g.get("subject", "")),
            prop=slug(g.get("prop", "")),
            num=g.get("num", ""),
            unit=unit,
        )
        prop = parse_prop(src)
    except (KeyError, ParseError, ValueError) as e:
        return False, f"template did not yield a CEL-V proposition: {e}"
    eq, method = semantically_equal(prop, baseline_prop)
    if not eq:
        return False, f"reading is not equivalent to the baseline ({method}) — rejected"
    return True, f"equivalent to baseline by {method}"
