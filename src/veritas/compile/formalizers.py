"""
Formalisers (ARCHITECTURE §8.2, §8.4).

Three *structurally different* deterministic formalisers ship in-tree:

  * `TemplatePatternFormalizer` — regex/template matching over the corpus;
  * `UnitAnchoredFormalizer`    — finds the unit token first, then works outward
                                  to the number and the subject;
  * `RelationKeywordFormalizer` — classifies the relation from modal/comparator
                                  keywords, then extracts operands positionally.

They are heterogeneous in the sense §8.2 demands: they fail on *different*
sentences, so their disagreement carries information. They also make the offline
and air-gapped paths real — an air-gapped deployment can run at full N with no
model at all, at a measured assurance delta (§8.4).

`AnthropicFormalizer` is the LLM member. Note where it sits: it is one candidate
among N, it is classified UNTRUSTED like every other candidate, and its output is
accepted only through semantic agreement. **Models translate; procedures judge.**
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..celv import ParseError, parse_prop
from ..judgment.model import Binding, Provenance
from .corpus import Corpus, DEFAULT_CORPUS, resolve_unit, slug
from .plane import Candidate

_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")
_UNIT_RE = re.compile(r"(?<=[\d\s])([A-Za-z°%][A-Za-z°%/^0-9]*)")


def _mk_bindings(symbol: str, unit: str, doc_hash: str, span: str) -> Tuple[Binding, ...]:
    """The subject symbol is MISSING until a value binds it. There is no third
    state: a symbol with no source is MISSING, not absent (§1.1 principle 3)."""
    return (
        Binding(
            symbol=symbol,
            unit=unit,
            provenance=Provenance.missing("no value bound for the subject of this requirement"),
        ),
    )


def _try_parse(src: str) -> Tuple[object, str]:
    try:
        return parse_prop(src), ""
    except ParseError as e:
        return None, f"parse error: {e}"


#: Qualifiers that change what a bound *means*, and that the CEL-V fragment
#: cannot express. Each is matched with word boundaries against the source
#: sentence, before any pattern is tried.
#:
#: Why this exists. Probing the fleet with qualified sentences found four that
#: compiled at **unanimous 3/3 agreement** to readings with the qualifier
#: silently deleted:
#:
#:   "shall not exceed 150 kg per module"        -> Bus_1.dry_mass <= 150[kg]
#:   "shall be under 150 kg, excluding propellant" -> Bus_1.mass < 150[kg]
#:   "shall not exceed 150 kg unless waived by the CCB" -> Bus_1.dry_mass <= 150[kg]
#:   "shall not exceed 3 deg per axis"           -> ADCS_1.pointing_error <= 3[deg]
#:
#: The second is the dry-mass/wet-mass confusion that actually loses vehicles,
#: reported with full agreement. Unanimity was worthless here for a structural
#: reason: the three deterministic members are template and regex readers over
#: one grammar, so they share a blind spot by construction. §8.2 says agreement
#: is evidence *in proportion to how uncorrelated the members are*; three
#: correlated readers ignoring the same four words agree loudly and prove
#: nothing.
#:
#: The fix is abstention, not a better pattern. A sentence whose meaning depends
#: on a qualifier the fragment cannot represent is a sentence this fleet cannot
#: read, and `veritas ci` already has a truthful place to put that: the unread
#: list. Coverage falls, and the coverage that was lost was never real — it was
#: produced by deleting words from the requirement.
_UNEXPRESSIBLE_QUALIFIERS: Tuple[str, ...] = (
    r"per\s+\w+",                 # "per module", "per axis" - a scope, not a total
    r"excluding",                 # changes the referent (dry vs wet mass)
    r"including",
    r"unless",                    # a condition on the obligation
    r"except\b",
    r"when\s+\w+",                # conditional applicability
    r"unless\s+waived",
    r"not\s+to\s+be\s+exceeded\s+by",
    r"on\s+average",              # a statistic, not a bound
    r"typically",
    r"nominally",
    r"up\s+to\s+\d",              # a range, not a bound
    r"between\s+\d",
)

_QUALIFIER_RE = re.compile("|".join(_UNEXPRESSIBLE_QUALIFIERS), re.I)


def unexpressible_qualifier(statement: str) -> str:
    """The qualifier that makes this sentence unreadable, or "" if there is none.

    Deliberately conservative about *scope*: `per` only counts when followed by a
    word, so "150 kg" is untouched while "150 kg per module" is caught.
    """
    m = _QUALIFIER_RE.search(statement)
    return m.group(0).strip() if m else ""


def _qualifier_abstention(formalizer_id: str, vendor: str, statement: str) -> Optional[Candidate]:
    """A named abstention when the sentence carries a qualifier we cannot express."""
    q = unexpressible_qualifier(statement)
    if not q:
        return None
    return Candidate(
        formalizer_id,
        vendor,
        None,
        error=(
            f"sentence carries the qualifier {q!r}, which changes what the bound "
            f"means and is not expressible in this fragment; refusing to read it as "
            f"an unqualified bound"
        ),
    )


# --------------------------------------------------------------------------


@dataclass
class TemplatePatternFormalizer:
    """Framing A: match an abstracted sentence pattern; fill the template."""

    id: str = "F.template"
    vendor: str = "veritas.deterministic.template"
    corpus: Corpus = field(default_factory=lambda: DEFAULT_CORPUS)

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate:
        abstain = _qualifier_abstention(self.id, self.vendor, statement)
        if abstain is not None:
            return abstain
        hit = self.corpus.match(statement)
        if not hit:
            return Candidate(self.id, self.vendor, None, error="no pattern matched")
        pat, groups = hit
        subj = slug(groups.get("subject", ""))
        prop = slug(groups.get("prop", ""))
        if not subj or not prop:
            return Candidate(self.id, self.vendor, None, error="subject/property not isolated")
        unit = resolve_unit(groups.get("unit", ""))
        if unit is None:
            return Candidate(
                self.id, self.vendor, None, error=f"unknown unit {groups.get('unit')!r}"
            )
        subs = {"subject": subj, "prop": prop, "num": groups.get("num", ""), "unit": unit}
        if "num2" in groups:
            u2 = resolve_unit(groups.get("unit2", ""))
            if u2 is None:
                return Candidate(self.id, self.vendor, None, error="unknown second unit")
            subs.update({"num2": groups["num2"], "unit2": u2})
        try:
            src = pat.template.format(**subs)
        except KeyError as e:
            return Candidate(self.id, self.vendor, None, error=f"template slot {e} unfilled")
        p, err = _try_parse(src)
        if p is None:
            return Candidate(self.id, self.vendor, None, error=err)
        sym = f"{subj}.{prop}"
        return Candidate(
            self.id,
            self.vendor,
            p,  # type: ignore[arg-type]
            _mk_bindings(sym, unit, hints.get("doc_hash", ""), hints.get("span", "")),
        )


@dataclass
class UnitAnchoredFormalizer:
    """Framing B: anchor on the unit token, expand outward.

    Structurally different from framing A: it never consults the pattern corpus,
    so a corpus gap and a parsing gap are independent failure modes.
    """

    id: str = "F.unit_anchored"
    vendor: str = "veritas.deterministic.unit"

    UPPER = ("not exceed", "less than", "below", "under", "at most", "maximum", "max", "limited to", "capped")
    LOWER = ("at least", "no less than", "greater than", "exceed", "minimum", "min", "above", "over")
    EQ = ("is", "equals", "measured at", "measured as", "=")

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate:
        abstain = _qualifier_abstention(self.id, self.vendor, statement)
        if abstain is not None:
            return abstain
        s = " ".join(statement.strip().rstrip(".").split())
        low = s.lower()
        nums = list(_NUM_RE.finditer(s))
        if not nums:
            return Candidate(self.id, self.vendor, None, error="no numeric literal")
        num_m = nums[-1]
        tail = s[num_m.end() :].strip()
        um = re.match(r"([A-Za-z°%][A-Za-z°%/^0-9]*)", tail)
        if not um:
            return Candidate(self.id, self.vendor, None, error="no unit adjacent to the literal")
        unit = resolve_unit(um.group(1))
        if unit is None:
            return Candidate(self.id, self.vendor, None, error=f"unknown unit {um.group(1)!r}")

        op = None
        for kw in self.UPPER:
            if kw in low[: num_m.start()]:
                op = "<=" if kw not in ("less than", "below", "under") else "<"
                break
        if op is None:
            for kw in self.LOWER:
                if kw in low[: num_m.start()]:
                    op = ">" if kw == "exceed" else ">="
                    break
        if op is None:
            op = "="

        head = s[: num_m.start()]
        m = re.search(r"\bthe\s+([\w \-]+?)\s+of\s+([\w \-]+?)\s+(?:shall|must|will|is|was|equals)\b", head, re.I)
        if m:
            prop, subj = slug(m.group(1)), slug(m.group(2))
        else:
            m2 = re.search(r"\b([A-Z][\w\-]*)\s+([\w \-]+?)\s+(?:shall|must|will|is|was|equals|measured)\b", head)
            if not m2:
                return Candidate(self.id, self.vendor, None, error="subject/property not isolated")
            subj, prop = slug(m2.group(1)), slug(m2.group(2))
        for filler in ("is_", "was_", "the_"):
            if prop.startswith(filler):
                prop = prop[len(filler) :]
        if not subj or not prop:
            return Candidate(self.id, self.vendor, None, error="subject/property not isolated")
        src = f"{subj}.{prop} {op} {num_m.group(0)}[{unit}]"
        p, err = _try_parse(src)
        if p is None:
            return Candidate(self.id, self.vendor, None, error=err)
        return Candidate(
            self.id,
            self.vendor,
            p,  # type: ignore[arg-type]
            _mk_bindings(f"{subj}.{prop}", unit, hints.get("doc_hash", ""), hints.get("span", "")),
        )


@dataclass
class RelationKeywordFormalizer:
    """Framing C: classify the relation first, then extract operands."""

    id: str = "F.relation"
    vendor: str = "veritas.deterministic.relation"

    RELATIONS: Tuple[Tuple[str, str], ...] = (
        (r"\bshall\s+not\s+exceed\b", "<="),
        (r"\bmust\s+not\s+exceed\b", "<="),
        (r"\bshall\s+be\s+(?:less\s+than|below|under)\b", "<"),
        (r"\bmust\s+be\s+(?:less\s+than|below|under)\b", "<"),
        (r"\b(?:maximum|max|at\s+most|limited\s+to|capped\s+at)\b", "<="),
        (r"\bshall\s+be\s+at\s+least\b", ">="),
        (r"\bmust\s+be\s+at\s+least\b", ">="),
        (r"\bshall\s+exceed\b", ">"),
        (r"\b(?:minimum|min|no\s+less\s+than)\b", ">="),
        (r"\b(?:is|equals|measured\s+(?:at|as))\b", "="),
    )

    #: Relation phrasings *learned* from documents this fleet could not read, each
    #: admitted only after the reading it produces was proved semantically equal to
    #: a reading the fleet already agreed on (see `untrusted/flywheel.py`).
    #:
    #: This field is why the corpus is an asset rather than a file. Framing A
    #: (whole-sentence patterns) and framing C (relation keywords) are
    #: structurally different — they fail on different sentences, which is what
    #: makes their agreement evidence (§8.2) — so growing *both* lets coverage
    #: compound without collapsing the heterogeneity the architecture depends on.
    #: Growing only one cannot lift coverage at all, because one framing out of
    #: three is never a semantic majority; that was measured, not assumed, by
    #: `tools/flywheel_bench.py`.
    #:
    #: Searched strictly after the built-ins, so a learned entry can add coverage
    #: and can never change how an already-readable sentence is read.
    learned: Tuple[Tuple[str, str], ...] = ()

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate:
        """Try each relation in order and return the first that *works*.

        Previously this returned the first relation that *matched*, which is a
        different and worse rule: the generic equality keyword matches the bare
        word "is", so a sentence like "Panel A is to be designed such that its
        dry mass does not go beyond 980 kg" was classified as an equality on a
        property named "A" and read as `Panel.A = 980[kg]` — a confident, wrong
        reading rather than an honest abstention.

        Trying alternatives when the selected relation yields no candidate is
        strictly additive: a sentence that already produced a reading produces
        the same reading, because the first relation tried is unchanged and it
        still wins when it succeeds. Only failures get a second look.

        (Found by `tools/flywheel_bench.py`, which measured the fleet reading
        adversarial phrasings *incorrectly* rather than failing to read them —
        a defect no coverage metric would have shown, because a misreading counts
        as coverage.)
        """
        abstain = _qualifier_abstention(self.id, self.vendor, statement)
        if abstain is not None:
            return abstain
        s = " ".join(statement.strip().rstrip(".").split())
        last_error = "no relation keyword"
        for rx, op in tuple(self.RELATIONS) + tuple(self.learned):
            m = re.search(rx, s, re.I)
            if not m:
                continue
            cand = self._attempt(s, op, m.start(), hints)
            if cand.ok:
                return cand
            last_error = cand.error
        return Candidate(self.id, self.vendor, None, error=last_error)

    #: How far a value may sit from a bare copula and still be read as an equality.
    #: "The dry mass of Bus 1 is 150 kg" has it adjacent. "Panel A is to be designed
    #: such that its dry mass does not go beyond 980 kg" has eleven tokens in
    #: between, and reading that as an equality produced `Panel.A = 980[kg]` — a
    #: confident wrong answer rather than an abstention, and one that counted as
    #: coverage. (docs/FLYWHEEL_MEASURED.md, defect 2.)
    EQ_VALUE_WINDOW: int = 3

    def _attempt(self, s: str, op: str, pos: int, hints: Dict[str, str]) -> Candidate:
        head, tail = s[:pos], s[pos:]
        nm = _NUM_RE.search(tail)
        if not nm:
            return Candidate(self.id, self.vendor, None, error="no literal after the relation")
        if op == "=":
            between = tail[: nm.start()].split()
            # The keyword itself is the first token of `tail`.
            if len(between) - 1 > self.EQ_VALUE_WINDOW:
                return Candidate(
                    self.id,
                    self.vendor,
                    None,
                    error=(
                        "an equality keyword this far from its value is a copula in a "
                        "longer clause, not a measurement; declining rather than guessing"
                    ),
                )
        after = tail[nm.end() :].strip()
        um = re.match(r"([A-Za-z°%][A-Za-z°%/^0-9]*)", after)
        if not um:
            return Candidate(self.id, self.vendor, None, error="no unit after the literal")
        unit = resolve_unit(um.group(1))
        if unit is None:
            return Candidate(self.id, self.vendor, None, error=f"unknown unit {um.group(1)!r}")
        hm = re.search(r"\bthe\s+([\w \-]+?)\s+of\s+([\w \-]+?)\s*$", head.strip(), re.I)
        if hm:
            prop, subj = slug(hm.group(1)), slug(hm.group(2))
        else:
            toks = [t for t in re.split(r"\s+", head.strip()) if t]
            if len(toks) < 2:
                return Candidate(self.id, self.vendor, None, error="head too short to split")
            subj, prop = slug(toks[0]), slug(" ".join(toks[1:]))
        if not subj or not prop:
            return Candidate(self.id, self.vendor, None, error="subject/property not isolated")
        src = f"{subj}.{prop} {op} {nm.group(0)}[{unit}]"
        p, err = _try_parse(src)
        if p is None:
            return Candidate(self.id, self.vendor, None, error=err)
        return Candidate(
            self.id,
            self.vendor,
            p,  # type: ignore[arg-type]
            _mk_bindings(f"{subj}.{prop}", unit, hints.get("doc_hash", ""), hints.get("span", "")),
        )


# --------------------------------------------------------------------------


@dataclass
class AnthropicFormalizer:
    """An LLM member of the N-version fleet.

    It occupies exactly one position in the architecture: *candidate
    formalisation*, classified UNTRUSTED (§1.1 principle 1). It is a peer of the
    deterministic formalisers, not a supervisor of them. Its output reaches a
    verdict only by agreeing semantically with independent candidates.
    """

    id: str = "F.anthropic"
    vendor: str = "anthropic"
    model: str = "claude-sonnet-4-6"
    api_key_env: str = "ANTHROPIC_API_KEY"

    SYSTEM = (
        "You translate engineering sentences into CEL-V propositions. "
        "Reply with ONLY a JSON object: {\"proposition\": str, \"symbol\": str, \"unit\": str}. "
        "Grammar: <symbol> <op> <number>[<unit>], op in {=,<=,<,>=,>}; symbols are "
        "Entity.property with underscores; units must be SI registry symbols. "
        "If the sentence contains no checkable quantitative assertion, reply "
        "{\"proposition\": null}. Never invent a number that is not in the sentence."
    )

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate:
        key = os.environ.get(self.api_key_env)
        if not key:
            return Candidate(
                self.id, self.vendor, None, error=f"{self.api_key_env} not set; formaliser abstains"
            )
        try:
            import urllib.request

            body = json.dumps(
                {
                    "model": self.model,
                    "max_tokens": 400,
                    "temperature": 0,
                    "system": self.SYSTEM,
                    "messages": [{"role": "user", "content": statement}],
                }
            ).encode()
            req = urllib.request.Request(
                "https://api.anthropic.com/v1/messages",
                data=body,
                headers={
                    "content-type": "application/json",
                    "x-api-key": key,
                    "anthropic-version": "2023-06-01",
                },
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                data = json.loads(r.read().decode())
            text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
            obj = json.loads(text.strip().strip("`").removeprefix("json").strip())
        except Exception as e:  # network, auth, malformed output — all abstentions
            return Candidate(self.id, self.vendor, None, error=f"formaliser abstained: {e}")
        return _candidate_from_llm_json(self.id, self.vendor, obj, hints)


def _candidate_from_llm_json(
    fid: str, vendor: str, obj: Dict[str, object], hints: Dict[str, str]
) -> Candidate:
    """Turn a formaliser's JSON reply into a Candidate, or an abstention.

    This is the *only* path an LLM's output takes into the system, and it is
    identical for every model vendor: parse the proposition through the same
    grammar every other candidate uses, and refuse anything whose symbol or unit
    does not resolve. There is deliberately no code path by which an LLM reply
    becomes a verdict — it becomes a Candidate, UNTRUSTED like every other, and
    reaches standing only through §8.2 semantic agreement. Models translate;
    procedures judge.
    """
    src = obj.get("proposition")
    if not src:
        return Candidate(fid, vendor, None, error="no checkable assertion")
    p, err = _try_parse(str(src))
    if p is None:
        return Candidate(fid, vendor, None, error=err)
    sym, unit = str(obj.get("symbol", "")), str(obj.get("unit", ""))
    if not sym or resolve_unit(unit) is None:
        return Candidate(fid, vendor, None, error="symbol/unit not resolvable")
    return Candidate(
        fid,
        vendor,
        p,  # type: ignore[arg-type]
        _mk_bindings(sym, resolve_unit(unit) or unit, hints.get("doc_hash", ""), hints.get("span", "")),
    )


# The shared instruction every LLM member receives. Kept identical across vendors
# so heterogeneity comes from the *models*, not from prompt drift.
_LLM_SYSTEM = (
    "You translate engineering sentences into CEL-V propositions. "
    'Reply with ONLY a JSON object: {"proposition": str, "symbol": str, "unit": str}. '
    "Grammar: <symbol> <op> <number>[<unit>], op in {=,<=,<,>=,>}; symbols are "
    "Entity.property with underscores; units must be SI registry symbols. "
    'If the sentence contains no checkable quantitative assertion, reply '
    '{"proposition": null}. Never invent a number that is not in the sentence.'
)


@dataclass
class OpenAIFormalizer:
    """An OpenAI member of the N-version fleet.

    Sits in exactly one place: *candidate formalisation*, classified UNTRUSTED
    (§1.1 principle 1). It is a peer of the deterministic formalisers and of the
    Anthropic member, never a supervisor. Its output reaches a verdict only by
    agreeing semantically with independent candidates from a different vendor —
    which is why the fleet enforces heterogeneity: correlated models make
    correlated errors, and agreement between two OpenAI calls is not evidence.

    The transport is injectable (`post`) so the member is testable — and every
    seam that can fail (no key, network, malformed JSON) is an abstention, never
    an exception that reaches the caller.
    """

    id: str = "F.openai"
    vendor: str = "openai"
    model: str = "gpt-4o-mini"
    api_key_env: str = "OPENAI_API_KEY"
    base_url: str = "https://api.openai.com/v1/chat/completions"
    #: (system, user, model, api_key) -> assistant text. Injected in tests.
    post: Optional[object] = None

    def _default_post(self, system: str, user: str, model: str, api_key: str) -> str:
        import urllib.request

        body = json.dumps(
            {
                "model": model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode()
        req = urllib.request.Request(
            self.base_url,
            data=body,
            headers={
                "content-type": "application/json",
                "authorization": f"Bearer {api_key}",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        return data["choices"][0]["message"]["content"]

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate:
        key = os.environ.get(self.api_key_env)
        transport = self.post or self._default_post
        if self.post is None and not key:
            return Candidate(
                self.id, self.vendor, None, error=f"{self.api_key_env} not set; formaliser abstains"
            )
        try:
            text = transport(_LLM_SYSTEM, statement, self.model, key or "")  # type: ignore[operator]
            obj = json.loads(str(text).strip().strip("`").removeprefix("json").strip())
        except Exception as e:  # network, auth, malformed output — all abstentions
            return Candidate(self.id, self.vendor, None, error=f"formaliser abstained: {e}")
        return _candidate_from_llm_json(self.id, self.vendor, obj, hints)


@dataclass
class GeminiFormalizer:
    """A Google Gemini member of the N-version fleet.

    A third *independent vendor*, which is the only property that matters here:
    §8.2 agreement is evidence in proportion to how uncorrelated the members are,
    so a third lab's model buys more than a third prompt against the same one.
    Like every other member it is UNTRUSTED (§1.1 principle 1) — it proposes a
    reading, it does not decide, and nothing it emits can raise an assurance
    class.

    Transport is injectable (`post`) so the member is testable offline, and every
    failure seam — absent key, network, malformed or hallucinated JSON — is an
    abstention rather than an exception.
    """

    id: str = "F.gemini"
    vendor: str = "google"
    model: str = "gemini-2.0-flash"
    api_key_env: str = "GEMINI_API_KEY"
    base_url: str = "https://generativelanguage.googleapis.com/v1beta/models"
    #: (system, user, model, api_key) -> assistant text. Injected in tests.
    post: Optional[object] = None

    def _default_post(self, system: str, user: str, model: str, api_key: str) -> str:
        import urllib.request

        body = json.dumps(
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {
                    "temperature": 0,
                    "responseMimeType": "application/json",
                },
            }
        ).encode()
        req = urllib.request.Request(
            f"{self.base_url}/{model}:generateContent",
            data=body,
            headers={"content-type": "application/json", "x-goog-api-key": api_key},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode())
        return data["candidates"][0]["content"]["parts"][0]["text"]

    def formalize(self, statement: str, hints: Dict[str, str]) -> Candidate:
        key = os.environ.get(self.api_key_env)
        transport = self.post or self._default_post
        if self.post is None and not key:
            return Candidate(
                self.id, self.vendor, None, error=f"{self.api_key_env} not set; formaliser abstains"
            )
        try:
            text = transport(_LLM_SYSTEM, statement, self.model, key or "")  # type: ignore[operator]
            obj = json.loads(str(text).strip().strip("`").removeprefix("json").strip())
        except Exception as e:  # network, auth, malformed output — all abstentions
            return Candidate(self.id, self.vendor, None, error=f"formaliser abstained: {e}")
        return _candidate_from_llm_json(self.id, self.vendor, obj, hints)


def default_fleet() -> List[object]:
    """The offline-capable N=3 heterogeneous fleet. No network, no model, no key."""
    return [TemplatePatternFormalizer(), UnitAnchoredFormalizer(), RelationKeywordFormalizer()]


def available_llm_formalizers() -> List[object]:
    """LLM members whose API key is present in the environment.

    Returns only vendors that can actually answer, so composing a fleet never
    silently degrades to a single vendor's opinion. Empty in an air-gapped or
    unconfigured deployment — which is the point: the deterministic trio still
    runs at full N.
    """
    members: List[object] = []
    if os.environ.get("GEMINI_API_KEY"):
        members.append(GeminiFormalizer())
    if os.environ.get("OPENAI_API_KEY"):
        members.append(OpenAIFormalizer())
    if os.environ.get("ANTHROPIC_API_KEY"):
        members.append(AnthropicFormalizer())
    return members


def fleet_with_llms() -> List[object]:
    """The deterministic trio plus every LLM member with credentials present.

    This is the online fleet: maximally heterogeneous (rule-based framings +
    independent model vendors), so §8.2 agreement carries the most information.
    It degrades to `default_fleet()` with no keys — identical behaviour, offline.
    """
    return default_fleet() + available_llm_formalizers()
