"""
A recorded model transcript, for demos and tests — replayable in any vendor's shape.

Why this exists, stated plainly because it is the kind of thing a reviewer is
right to be suspicious of:

**The model's words are recorded. Every verdict about them is computed live.**

`veritas showtime` has to run in a conference hall on hotel wifi with no API key,
and it has to produce the same output every time so it can be rehearsed. A demo
that fabricated the *verdicts* would be a lie; a demo that replays the *model
outputs* and then runs the real parser, the real LRA solver and the real
certificate machinery over them is exactly as sound as the live path, because in
this architecture the model output was never trusted in the first place. That is
the point of the architecture, and the demo is the strongest available
demonstration of it.

With `GEMINI_API_KEY` set, `showtime` uses the live API and the same code runs
unchanged. The banner says which one you are looking at, every time.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .providers import Provider, resolve_provider


def _reply(text: str, prompt_tokens: int = 900, out_tokens: int = 220) -> Dict[str, Any]:
    return {
        "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
        "usageMetadata": {
            "promptTokenCount": prompt_tokens,
            "candidatesTokenCount": out_tokens,
        },
    }


EXTRACTION = {
    "statements": [
        {
            "quote": "The dry mass of Bus 1 shall not exceed 150 kg.",
            "normalised": "The dry mass of Bus 1 shall not exceed 150 kg.",
            "kind": "requirement", "page": 4, "section": "3.2.1",
            "subject": "Bus 1", "property": "dry mass",
        },
        {
            "quote": "Bus 1 dry mass shall be at least 180 kg after the rev-C harness change.",
            "normalised": "The dry mass of Bus 1 shall be at least 180 kg.",
            "kind": "requirement", "page": 11, "section": "7.4.3",
            "subject": "Bus 1", "property": "dry mass",
        },
        {
            "quote": "Bracket yield strength shall be at least 250 MPa.",
            "normalised": "The yield strength of the bracket shall be at least 250 MPa.",
            "kind": "requirement", "page": 6, "section": "4.1",
            "subject": "bracket", "property": "yield strength",
        },
        {
            "quote": "Peak actuator draw shall not exceed 45 W.",
            "normalised": "The peak power of the actuator shall not exceed 45 W.",
            "kind": "requirement", "page": 8, "section": "5.2",
            "subject": "actuator", "property": "peak power",
        },
        {
            "quote": "Rationale: the harness change was accepted at PDR.",
            "normalised": "Rationale: the harness change was accepted at PDR.",
            "kind": "prose", "page": 11, "section": "7.4.3",
        },
    ]
}

#: Round one is *wrong*, on purpose, and the solver rejects it. This is the
#: recorded shape of a real failure mode: a plausible-looking relaxation that
#: does not actually resolve the contradiction.
REPAIR_ROUND_1 = {
    "repairs": [
        {
            "target": "Bus_1.dry_mass >= 180[kg]",
            "replacement": "Bus_1.dry_mass >= 160[kg]",
            "engineering_rationale": (
                "Relax the rev-C floor toward the original allocation; 160 kg keeps the "
                "harness change while reducing the overrun."
            ),
            "cost_driver": "mass",
        }
    ]
}

REPAIR_ROUND_2 = {
    "repairs": [
        {
            "target": "Bus_1.dry_mass >= 180[kg]",
            "replacement": "Bus_1.dry_mass >= 145[kg]",
            "engineering_rationale": (
                "The 180 kg floor is a derived rev-C allocation, not a physical limit. "
                "Setting it below the 150 kg ceiling restores satisfiability and preserves "
                "the launch-mass constraint, which is the one backed by a range-safety case."
            ),
            "cost_driver": "requalification",
        },
        {
            "target": "Bus_1.dry_mass <= 150[kg]",
            "replacement": "Bus_1.dry_mass <= 185[kg]",
            "engineering_rationale": (
                "Alternative: raise the ceiling instead. Cheaper on paper, but the ceiling "
                "traces to the launch allocation and would require re-running the range-safety "
                "case, so it is offered second."
            ),
            "cost_driver": "requalification",
        },
    ]
}

NARRATION = {
    "headline": "Two requirements for the same mass cannot both hold; release is blocked",
    "summary": (
        "The specification states both an upper and a lower bound on the dry mass of Bus 1, "
        "and no value can satisfy both. The conflict was decided by a solver, not estimated, "
        "and the two statements responsible are named. The remaining requirements are stated "
        "as bounds with no measurement supplied, so they remain open rather than passing "
        "silently."
    ),
    "business_impact": (
        "The contradiction sits in the certification basis: any evidence package assembled "
        "from this specification would have been assembled against requirements that cannot "
        "all be met, and the defect would have surfaced at the authority review rather than "
        "at the desk."
    ),
    "recommended_action": (
        "Have the design authority choose between the two bounds and attest the change; the "
        "repair loop has already shown which edits restore satisfiability."
    ),
}

#: A draft that invents figures. Used by `--prove-firewall` to show the check
#: firing on demand rather than asking the audience to take it on faith.
TAMPERED_NARRATION = {
    "headline": "Verification saved an estimated $4.2 million and 11 weeks of schedule",
    "summary": (
        "Across 312 requirements the system achieved 99.4% coverage and prevented 3 "
        "production incidents, with an average margin of 18% on all mass allocations."
    ),
    "business_impact": "Certification cost falls by 61% on this programme.",
    "recommended_action": "Proceed to release.",
}

PREFILTER = {
    "candidate_pairs": [
        {"a": 0, "b": 1, "shared_quantity": "Bus 1 dry mass",
         "why": "same subject and property under different phrasings"},
    ]
}

ADVERSARY = {
    "variants": [
        {"text": "Bus 1 shall have a dry mass of not more than 150 kg.",
         "strategy": "passive_voice", "meaning_preserved": True},
        {"text": "The dry mass of Bus 1 is limited to 150 kilograms.",
         "strategy": "unit_alias", "meaning_preserved": True},
        {"text": "Maximum permissible dry mass, Bus 1: 150 kg.",
         "strategy": "table_style", "meaning_preserved": True},
        {"text": "Bus 1 dry mass shall in no case be permitted to exceed 150 kg.",
         "strategy": "regional_phrasing", "meaning_preserved": True},
    ]
}


class ScriptedTransport:
    """A model transport that replays a fixed transcript, in any vendor's shape.

    Routing is by requested-schema shape and call ordinal, which keeps the
    transcript readable and means the client, retry logic, token accounting,
    JSON handling and every downstream check run exactly as they do live.

    The transcript is vendor-neutral because it records *what the model said*,
    not how a particular API framed it: the envelope is built by the active
    provider on the way out and decoded by the same parser that handles live
    traffic. So `veritas showtime` produces identical verdicts whichever vendor
    is configured — which is the swappability claim, executed rather than
    asserted.
    """

    def __init__(self, provider: Optional[Provider] = None) -> None:
        self.calls: List[str] = []
        self._repair_round = 0
        self.tamper_narration = False
        self.provider: Provider = provider or resolve_provider()

    def _reply(self, text: str, prompt_tokens: int = 900, out_tokens: int = 220) -> Dict[str, Any]:
        return self.provider.demo_envelope(text, prompt_tokens, out_tokens)

    def __call__(self, model: str, body: Dict[str, Any], api_key: str) -> Dict[str, Any]:
        props = self.provider.schema_props(body)
        if "statements" in props:
            self.calls.append("extract")
            return self._reply(json.dumps(EXTRACTION), 3400, 380)
        if "repairs" in props:
            self._repair_round += 1
            self.calls.append(f"repair:{self._repair_round}")
            payload = REPAIR_ROUND_1 if self._repair_round == 1 else REPAIR_ROUND_2
            return self._reply(json.dumps(payload), 700, 190)
        if "headline" in props:
            self.calls.append("narrate")
            payload = TAMPERED_NARRATION if self.tamper_narration else NARRATION
            return self._reply(json.dumps(payload), 620, 210)
        if "candidate_pairs" in props:
            self.calls.append("prefilter")
            return self._reply(json.dumps(PREFILTER), 1100, 90)
        if "variants" in props:
            self.calls.append("adversary")
            return self._reply(json.dumps(ADVERSARY), 400, 160)
        self.calls.append("unknown")
        return self._reply("{}", 10, 5)
