"""Tender and RFP compliance. ARCHITECTURE §9, §16.1.

The same question as the space profile, asked of a different document. A spacecraft
requirement says *the dry mass shall not exceed 150 kg*; a tender clause says *the
bidder shall have an average annual turnover of not less than ₹50,00,000*. Both are
quantitative obligations on a named entity, both are discharged or they are not,
and in both cases the expensive failure is identical: **nobody noticed the clause
was never answered.**

Bids are not usually lost on price. They are lost on a missing EMD receipt, a
turnover certificate covering two years where the clause said three, or an
experience certificate for work that does not match the stated definition of
"similar". A human reviewer under deadline reads for *presence* — the annexure is
attached, so the box is ticked — and `MISSING_OBLIGATION` is precisely the finding
that survives that reading, because it is generated from the clause rather than
recognised in the response.

Why this profile is honest about its limits
-------------------------------------------
These schemas encode **eligibility arithmetic**, not judgement. Whether a bidder's
past work is genuinely "similar in nature and magnitude" is a decision belonging to
the evaluation committee, and this profile does not pretend to make it: it fires an
obligation demanding the claim be stated and checked, and stops there. That is the
whole discipline — the system asks the question a competent reviewer would have
asked, and refuses to answer it on their behalf.

A caution that belongs in the code rather than the sales deck: **a clean compliance
matrix is not a won bid, and it is not legal advice.** It is the statement that the
obligations this profile knows how to generate were discharged. Clauses it cannot
read are reported as unread rather than passed (§8.1), which is why coverage is
printed next to every result.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Dict, Optional, Tuple

from ..graph.obligations import ObligationSchema
from ..judgment.model import Kind


def _present(*names: str):
    """Trigger when every named property is present on the entity."""

    def trigger(_entity: str, props: Dict[str, Optional[Fraction]]) -> bool:
        return all(n in props for n in names)

    return trigger


FINANCIAL_TURNOVER = ObligationSchema(
    schema_id="tender.eligibility.turnover",
    description=(
        "A bid stating a required minimum turnover must carry a discharged claim "
        "that the bidder's audited turnover meets it, over the period the clause names."
    ),
    requires_properties=("required_turnover", "bidder_turnover"),
    required_kind=Kind.SATISFACTION,
    required_about="turnover_meets_threshold",
    trigger=_present("required_turnover", "bidder_turnover"),
    rationale=(
        "The commonest disqualification in public procurement, and the most avoidable. "
        "Turnover clauses are period-qualified — 'average annual turnover of the last "
        "three financial years' — and a bidder who meets the number in aggregate but "
        "not in the stated period is technically non-responsive. The number is checked "
        "here; the period is a separate obligation, because they fail separately."
    ),
)

TURNOVER_PERIOD = ObligationSchema(
    schema_id="tender.eligibility.turnover_period",
    description=(
        "A turnover claim must carry a discharged claim about the number of financial "
        "years of evidence supplied against the number the clause demands."
    ),
    requires_properties=("required_turnover_years", "years_of_accounts_supplied"),
    required_kind=Kind.SATISFACTION,
    required_about="turnover_period_covered",
    trigger=_present("required_turnover_years", "years_of_accounts_supplied"),
    rationale=(
        "Two audited years attached where the clause said three is a rejection that "
        "reads, to the bidder, like a formality — and to the committee, like a rule. "
        "The arithmetic is trivial and nobody does it under deadline."
    ),
)

EMD_SUBMITTED = ObligationSchema(
    schema_id="tender.eligibility.emd",
    description=(
        "A tender demanding earnest money must carry a discharged claim that the "
        "amount submitted equals or exceeds the amount demanded."
    ),
    requires_properties=("required_emd", "submitted_emd"),
    required_kind=Kind.SATISFACTION,
    required_about="emd_amount_sufficient",
    trigger=_present("required_emd", "submitted_emd"),
    rationale=(
        "EMD shortfalls are rejected at the envelope stage, before any technical "
        "evaluation happens — the strongest bid in the room is never read. An "
        "exemption (MSME, startup registration) is itself a claim and must be stated "
        "as one, not assumed."
    ),
)

EXPERIENCE_VALUE = ObligationSchema(
    schema_id="tender.eligibility.experience_value",
    description=(
        "A clause requiring similar work of a stated value must carry a discharged "
        "claim that the cited past work meets that value."
    ),
    requires_properties=("required_similar_work_value", "cited_work_value"),
    required_kind=Kind.SATISFACTION,
    required_about="similar_work_value_met",
    trigger=_present("required_similar_work_value", "cited_work_value"),
    rationale=(
        "Whether past work is 'similar in nature' is the committee's judgement and "
        "this profile does not usurp it. Whether the cited work clears the stated "
        "rupee threshold is arithmetic, and arithmetic is checkable. The obligation "
        "fires so the question is asked on the record."
    ),
)

EXPERIENCE_COUNT = ObligationSchema(
    schema_id="tender.eligibility.experience_count",
    description=(
        "A clause requiring a number of completed similar works must carry a "
        "discharged claim that at least that many are evidenced."
    ),
    requires_properties=("required_work_count", "cited_work_count"),
    required_kind=Kind.SATISFACTION,
    required_about="similar_work_count_met",
    trigger=_present("required_work_count", "cited_work_count"),
    rationale=(
        "'Three completed works of similar nature' where two certificates are "
        "attached. Counting is not hard; noticing that counting was required, in "
        "clause 4.3.2 of a 180-page document, at 11pm, is."
    ),
)

VALIDITY_PERIOD = ObligationSchema(
    schema_id="tender.compliance.bid_validity",
    description=(
        "A tender stating a required bid validity period must carry a discharged "
        "claim that the bid's stated validity meets or exceeds it."
    ),
    requires_properties=("required_validity_days", "offered_validity_days"),
    required_kind=Kind.SATISFACTION,
    required_about="bid_validity_sufficient",
    trigger=_present("required_validity_days", "offered_validity_days"),
    rationale=(
        "A bid valid for 90 days against a clause demanding 120 is non-responsive on "
        "its face, and the defect is invisible because both numbers are correct in "
        "isolation. This is the same defect class as a unit mismatch in a spacecraft "
        "interface: two locally-true numbers that were never compared."
    ),
)

DOCUMENT_COMPLETENESS = ObligationSchema(
    schema_id="tender.compliance.annexure_count",
    description=(
        "A tender enumerating mandatory annexures must carry a discharged claim that "
        "the count submitted matches the count demanded."
    ),
    requires_properties=("required_annexures", "submitted_annexures"),
    required_kind=Kind.SATISFACTION,
    required_about="annexures_complete",
    trigger=_present("required_annexures", "submitted_annexures"),
    rationale=(
        "Counting annexures is the cheapest check in procurement and the one most "
        "often skipped, because the bidder who assembled the file is the same person "
        "verifying it — and they are checking their memory of the list, not the list."
    ),
)


TENDER_SCHEMAS: Tuple[ObligationSchema, ...] = (
    FINANCIAL_TURNOVER,
    TURNOVER_PERIOD,
    EMD_SUBMITTED,
    EXPERIENCE_VALUE,
    EXPERIENCE_COUNT,
    VALIDITY_PERIOD,
    DOCUMENT_COMPLETENESS,
)


PROFILE_HONESTY = """\
This profile contains 7 obligation schemas covering eligibility arithmetic: turnover
and its period, EMD, experience by value and by count, bid validity, and annexure
completeness. That is the checkable subset of a tender, and it is deliberately the
boring subset.

What it does NOT do, and will not be made to do without a change of design:

  1. It does not decide whether past work is "similar in nature and magnitude".
     That is the evaluation committee's judgement. The schema fires an obligation
     demanding the claim be stated; it does not adjudicate it.

  2. It does not read clauses it cannot formalise. Those are reported as UNREAD
     with a coverage figure printed beside every result (§8.1). A compliance matrix
     at 60% coverage means 40% of that document was not checked by anything, and
     saying so is the product.

  3. It is not legal advice and a clean matrix is not a won bid. It is the narrower
     statement that the obligations this profile knows how to generate were
     discharged.

  4. It does not read the tender for you. A language model extracts candidate
     clauses (UNTRUSTED, §1.1), and the arithmetic is checked deterministically.
     If the model misreads a clause, the check is performed against a clause that
     was not in the document — which is why extracted clauses are shown next to
     their source span, for a human to confirm, before any matrix is emitted.

The honest measure of this profile is not how many clauses it passes. It is how
many bids it stops from going out with a hole in them.
"""
