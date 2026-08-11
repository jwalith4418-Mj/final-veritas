"""
Grounded narration — and the firewall that makes it safe to publish.

Position: **untrusted plane.** The model writes prose here and the prose is never
trusted; it is checked mechanically and destroyed if it fails. Every failure of
the model — no key, bad JSON, a fabricated figure — is an abstention that falls
back to a deterministic template.

An executive does not read certificates. Somebody has to turn "3 certificates | 1
CONTRADICTION | coverage 100%" into a paragraph, and today that somebody is a
systems engineer spending an afternoon, or a language model spending a second and
inventing a number.

VERITAS lets the model write the paragraph and then **refuses to publish it if it
contains a numeral it was not given.**

The mechanism is deliberately unclever, because clever mechanisms fail quietly:

    ground set := every numeral appearing in the FACTS block handed to the model
    check      := every numeral appearing in the model's prose ∈ ground set

That is it. No embeddings, no entailment model, no second LLM grading the first —
those are all the same trust failure one layer up. A grader that can be wrong is
not a firewall. This check cannot be wrong: it is string containment over a
finite set, it runs in microseconds, and its failure mode (rejecting a correct
narrative that restated a number in an unusual form) is the safe one.

Consequences worth stating plainly:

* The model is told, and structurally forced, not to *compute*. "A 13% margin"
  is rejected unless 13 was in the facts, even if 13 is arithmetically correct —
  because the system cannot distinguish that from a plausible invention, and
  arithmetic belongs to the solver.
* A rejected narrative is not shown, not shown-with-a-warning, and not shown
  behind a flag. `narrate()` returns the deterministic template summary instead,
  and records the violation. The failure is visible; the fabrication is not.
* Every violation is retained in `GroundingReport.violations`, which makes the
  firewall demonstrable in one command — see `veritas narrate --prove-firewall`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .client import ModelClient, Part
from .schemas import NARRATION_SCHEMA

SYSTEM = (
    "You write two-paragraph executive summaries of engineering verification runs.\n"
    "ABSOLUTE CONSTRAINT: you may only use numerals that appear verbatim in the FACTS "
    "block you are given. You may not compute, convert, round, average, total, "
    "percentage-ise, or estimate anything. If a number you want does not appear in "
    "FACTS, write the sentence without a number.\n"
    "An automated check will reject your entire answer if it contains any numeral not "
    "present in FACTS, and the deterministic template will be published instead of your "
    "text. Writing fewer numbers is always the winning move.\n"
    "You also may not state a verdict of your own. The verdicts are given to you; report "
    "them, do not derive them, do not soften them, do not add caveats that change them.\n"
    "Audience: a programme director who has ninety seconds and controls the budget. "
    "Lead with what it costs or saves, then what must happen next, then why."
)

#: Numerals, with thousands separators and decimals. Deliberately greedy: a token
#: we fail to recognise as a number is a token we fail to check.
_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")

#: Words the model must not introduce, because they are verdicts.
_VERDICT_WORDS = ("PASS", "FAIL", "INCONCLUSIVE", "UNVERIFIABLE", "AMBIGUOUS", "CONTRADICTION")

#: Magnitude words carry business claims without using a numeral ("saved millions",
#: "a thousand requirements"), so they are checked too.
#:
#: DECLARED RESIDUAL: small spelled-out numbers ("two statements", "three weeks")
#: are NOT checked. Blocking them would reject correct prose — "one of the two
#: bounds" is ordinary English, not a quantity claim — and a firewall that fires
#: on discourse gets switched off, after which it protects nothing. The mitigation
#: is instruction (the system prompt requires numerals) plus the fact that every
#: claim worth fabricating is either large, precise, or monetary, and all three
#: reach for a numeral or a magnitude word. This limitation is stated here, in
#: docs/GEMINI.md, and in the failure matrix, rather than discovered later.
_MAGNITUDE_WORDS = ("MILLION", "MILLIONS", "BILLION", "BILLIONS", "THOUSAND", "THOUSANDS",
                    "HUNDRED", "HUNDREDS", "PERCENT")

#: Currency, checked separately from numerals because numeral membership is not
#: numeral *grounding*.
#:
#: The hole this closes, found by attacking the firewall rather than by reading
#: it: "Verification saved $150 and avoided 8 defects" **passed**. Both numerals
#: were genuinely in the facts — 150 was a mass limit in kilograms, 8 was a count
#: of downstream judgments — so membership held while the sentence was invented.
#: A firewall that only asks *does this numeral appear* can be defeated by
#: reusing a grounded numeral in an ungrounded role.
#:
#: Currency is the tightest available fix, and it is high-precision rather than
#: heuristic: a set of engineering facts about masses, bounds and verdicts
#: contains no money, so a currency mark in the prose is fabricated by
#: construction. There is no correct narrative this rejects.
#:
#: DECLARED RESIDUAL — and this one is not closable by a longer word list.
#: Currency catches the *monetary* reuse. It does not catch a grounded numeral
#: reused in some other ungrounded role: "the review saved 150 engineer-days"
#: passes, because 150 is in the facts and no currency appears. Deciding that
#: 150 was grounded as *kilograms of dry mass* and is therefore not available as
#: *engineer-days* requires checking the numeral's unit and referent against the
#: fact that grounded it — a semantic property, not a membership one.
#:
#: That is a real limitation and it is stated rather than engineered around,
#: because the honest fix is to carry each numeral's provenance into the
#: grounding check, which is a change to what the narrator is handed rather than
#: a longer blocklist here. What the firewall guarantees today is precise: no
#: numeral absent from the facts, no magnitude word, no verdict word, and no
#: money. What it does not guarantee is that a present numeral is used for the
#: thing it was present for.
_CURRENCY_MARKS = ("$", "€", "£", "¥", "₹", "₩")
_CURRENCY_WORDS = ("USD", "EUR", "GBP", "DOLLAR", "DOLLARS", "EURO", "EUROS",
                   "ROI", "PAYBACK")


def _canon(tok: str) -> str:
    """Canonical numeral form, so 1,500 / 1500 / 1500.00 compare equal."""
    t = tok.replace(",", "")
    if "." in t:
        t = t.rstrip("0").rstrip(".")
    return t or "0"


def numerals(text: str) -> List[str]:
    return [_canon(m) for m in _NUM_RE.findall(text)]


@dataclass
class GroundingReport:
    ok: bool
    violations: Tuple[str, ...] = ()
    checked: int = 0
    ground_set_size: int = 0
    #: Verdict words the model used that do not appear in the facts.
    verdict_violations: Tuple[str, ...] = ()

    @property
    def reason(self) -> str:
        if self.ok:
            return "every numeral in the narrative appears in the facts it was given"
        bits = []
        if self.violations:
            bits.append("ungrounded numerals: " + ", ".join(sorted(set(self.violations))))
        if self.verdict_violations:
            bits.append("verdict or magnitude words not present in the facts: " + ", ".join(self.verdict_violations))
        return "; ".join(bits)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "violations": list(self.violations),
            "verdict_violations": list(self.verdict_violations),
            "numerals_checked": self.checked,
            "ground_set_size": self.ground_set_size,
            "reason": self.reason,
        }


def check_grounding(narrative: str, facts: str) -> GroundingReport:
    """The firewall. Pure, deterministic, ~20 lines, no model involved."""
    ground: Set[str] = set(numerals(facts))
    found = numerals(narrative)
    bad = tuple(n for n in found if n not in ground)
    upper_facts, upper_narr = facts.upper(), narrative.upper()

    def _present(word: str, hay: str) -> bool:
        # Word-boundary, because "passing silently" is not a PASS verdict and a
        # firewall that fires on substrings fires on prose.
        return re.search(rf"\b{word}\b", hay) is not None

    verdict_bad = tuple(
        w
        for w in _VERDICT_WORDS + _MAGNITUDE_WORDS + _CURRENCY_WORDS
        if _present(w, upper_narr) and not _present(w, upper_facts)
    )
    # Symbols are matched literally: `\b$\b` never fires, because `$` is not a
    # word character. A word-boundary check here would have silently passed
    # every currency symbol while looking like it was guarding them.
    verdict_bad += tuple(
        m for m in _CURRENCY_MARKS if m in narrative and m not in facts
    )
    return GroundingReport(
        ok=not bad and not verdict_bad,
        violations=bad,
        checked=len(found),
        ground_set_size=len(ground),
        verdict_violations=verdict_bad,
    )


@dataclass
class Narrative:
    headline: str = ""
    summary: str = ""
    business_impact: str = ""
    recommended_action: str = ""
    #: "model" when the model's text passed the firewall; "template" when it did
    #: not, or when no model was available. Always displayed with the text.
    source: str = "template"
    grounding: Optional[GroundingReport] = None
    rejected_text: str = ""
    error: str = ""
    request_hash: str = ""
    usage: Dict[str, Any] = field(default_factory=dict)

    @property
    def firewall_fired(self) -> bool:
        return bool(self.rejected_text)

    def render(self) -> str:
        lines = [self.headline, "", self.summary]
        if self.business_impact:
            lines += ["", self.business_impact]
        if self.recommended_action:
            lines += ["", f"Recommended action: {self.recommended_action}"]
        tag = (
            "written by the model, every numeral checked against the certificate set"
            if self.source == "model"
            else "deterministic template (no model text was published)"
        )
        lines += ["", f"[{tag}]"]
        if self.firewall_fired:
            g = self.grounding
            # Deliberately reports the *shape* of the violation, not the tokens.
            # Reprinting "9.9 million" inside the rejection notice would put the
            # fabricated figure in front of the reader anyway, which is most of
            # the harm the firewall exists to prevent. The tokens are retained in
            # `grounding.violations` and `rejected_text` for audit.
            n = len(set(g.violations)) if g else 0
            v = len(g.verdict_violations) if g else 0
            lines += [
                "",
                "GROUNDING FIREWALL FIRED — the model's draft was discarded, not shown to you.",
                f"  {n} ungrounded numeral(s) and {v} unsupported verdict/magnitude word(s).",
                "  The draft is retained for audit and is not reproduced here, because "
                "reprinting",
                "  a fabricated figure inside its own rejection notice publishes it anyway.",
            ]
        return "\n".join(lines)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "headline": self.headline,
            "summary": self.summary,
            "business_impact": self.business_impact,
            "recommended_action": self.recommended_action,
            "source": self.source,
            "firewall_fired": self.firewall_fired,
            "grounding": self.grounding.as_dict() if self.grounding else None,
            "error": self.error,
            "request_hash": self.request_hash,
            "usage": self.usage,
        }


def facts_block(
    *,
    findings: Sequence[str],
    counts: Dict[str, int],
    quantities: Sequence[str] = (),
    context: str = "",
) -> str:
    """Assemble the FACTS block. This *is* the ground set — nothing else is.

    Every numeral the narrative is permitted to contain must be visible here, so
    this function is the security boundary as much as `check_grounding` is: add a
    number here and you have widened what the model may say.
    """
    out = ["FACTS — the only numerals you may use are the ones below.", ""]
    if counts:
        out.append("COUNTS:")
        out += [f"  {k}: {v}" for k, v in counts.items()]
        out.append("")
    if findings:
        out.append("FINDINGS (verdicts are already decided; report them, do not derive them):")
        out += [f"  - {f}" for f in findings]
        out.append("")
    if quantities:
        out.append("QUANTITIES:")
        out += [f"  - {q}" for q in quantities]
        out.append("")
    if context:
        out += ["CONTEXT (no numerals may be taken from here unless repeated above):", context]
    return "\n".join(out)


def template_narrative(findings: Sequence[str], counts: Dict[str, int]) -> Narrative:
    """The fallback. Always available, never wrong, never memorable — which is
    exactly the right trade when the alternative is a fabricated number."""
    errs = counts.get("contradictions", 0) + counts.get("failures", 0)
    head = (
        f"{errs} blocking finding(s) across {counts.get('statements', 0)} statements"
        if errs
        else f"No blocking findings across {counts.get('statements', 0)} statements"
    )
    body = "\n".join(f"  - {f}" for f in findings[:8]) or "  (no findings)"
    return Narrative(
        headline=head,
        summary="Findings:\n" + body,
        recommended_action=(
            "Resolve the blocking findings before release." if errs else "No action required."
        ),
        source="template",
    )


def narrate(
    client: ModelClient,
    *,
    findings: Sequence[str],
    counts: Dict[str, int],
    quantities: Sequence[str] = (),
    context: str = "",
) -> Narrative:
    """Ask the model for the paragraph; publish it only if the firewall passes."""
    facts = facts_block(findings=findings, counts=counts, quantities=quantities, context=context)
    fallback = template_narrative(findings, counts)

    reply = client.generate(SYSTEM, [Part(text=facts)], schema=NARRATION_SCHEMA, thinking_budget=0)
    fallback.request_hash = reply.request_hash
    fallback.usage = reply.usage.as_dict(client.config.model)
    if not reply.ok:
        fallback.error = reply.error
        return fallback
    obj = reply.json()
    if not isinstance(obj, dict):
        fallback.error = "narration reply did not match schema"
        return fallback

    text = " ".join(
        str(obj.get(k, "")) for k in ("headline", "summary", "business_impact", "recommended_action")
    )
    report = check_grounding(text, facts)
    if not report.ok:
        fallback.grounding = report
        fallback.rejected_text = text
        return fallback

    return Narrative(
        headline=str(obj.get("headline", "")),
        summary=str(obj.get("summary", "")),
        business_impact=str(obj.get("business_impact", "")),
        recommended_action=str(obj.get("recommended_action", "")),
        source="model",
        grounding=report,
        request_hash=reply.request_hash,
        usage=reply.usage.as_dict(client.config.model),
    )
