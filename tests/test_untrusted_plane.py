"""
The untrusted plane, tested offline.

Every test here runs with no API key, no network and no mocking library, because
the transport is an injected callable. That is deliberate: the properties being
asserted are *safety* properties, and a safety property you can only test with a
credit card is a safety property nobody re-tests after a refactor.

What is pinned here, in order of importance:

1. **No verdict has a path from a model.** `test_no_verdict_field_in_any_schema`
   asserts it structurally, and the repair tests assert it behaviourally.
2. **Every failure is an abstention.** Network errors, malformed JSON, truncated
   output, refusals, and an absent key all return a reply with `error` set and
   raise nothing.
3. **The firewall cannot be talked around.** Ungrounded numerals, magnitude words
   and verdict words are rejected; grounded prose is published.
4. **The flywheel cannot degrade correctness.** A mined pattern that produces a
   non-equivalent reading is rejected by the SMT gate.
"""

from __future__ import annotations

import json

import pytest

from veritas.compile import NVersionCompiler, default_fleet
from veritas.untrusted import (
    Cassette,
    ModelClient,
    ModelConfig,
    Part,
    check_grounding,
    check_repair,
    facts_block,
    ingest_bytes,
    narrate,
    prefilter,
    repair,
    symbol_overlap_pairs,
)
from veritas.untrusted import schemas as schema_mod
from veritas.untrusted.flywheel import _abstract, _gate, mine
from veritas.untrusted.scripted import ScriptedTransport


def _client(transport=None, **cfg) -> ModelClient:
    return ModelClient(ModelConfig(**cfg), transport=transport, sleep=lambda _s: None)


def _ok(payload) -> dict:
    return {
        "candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
    }


# ---------------------------------------------------------------- invariants


def test_no_schema_lets_a_model_emit_a_verdict():
    """The strongest available enforcement: the model has no field to write into."""
    banned = {"verdict", "assurance", "confidence", "pass", "fail", "safe", "approved"}
    for name in dir(schema_mod):
        obj = getattr(schema_mod, name)
        if not isinstance(obj, dict) or not name.endswith("_SCHEMA"):
            continue
        blob = json.dumps(obj).lower()
        for word in banned:
            assert f'"{word}"' not in blob, f"{name} exposes a {word!r} field to the model"


def test_no_key_is_an_abstention_not_an_exception(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    r = ModelClient(ModelConfig()).generate("s", [Part(text="hello")])
    assert not r.ok and "not set" in r.error


def test_network_failure_is_an_abstention():
    def boom(model, body, key):
        raise OSError("connection reset")

    r = _client(boom).generate("s", [Part(text="x")])
    assert not r.ok and "abstained" in r.error


def test_retries_then_abstains_without_raising():
    calls = {"n": 0}

    def flaky(model, body, key):
        calls["n"] += 1
        raise OSError("boom")

    r = _client(flaky, max_retries=3).generate("s", [Part(text="x")])
    assert not r.ok
    # A non-retryable exception type should not be retried forever.
    assert calls["n"] >= 1


def test_truncated_output_is_rejected_not_parsed():
    def truncated(model, body, key):
        return {
            "candidates": [
                {"content": {"parts": [{"text": '{"statements": [{'}]}, "finishReason": "MAX_TOKENS"}
            ],
            "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 5},
        }

    r = _client(truncated).generate("s", [Part(text="x")])
    assert not r.ok and "truncated" in r.error


def test_safety_block_is_an_abstention():
    def blocked(model, body, key):
        return {"candidates": [], "promptFeedback": {"blockReason": "SAFETY"}}

    r = _client(blocked).generate("s", [Part(text="x")])
    assert not r.ok and "SAFETY" in r.error


def test_malformed_json_yields_none_not_an_exception():
    def junk(model, body, key):
        return {
            "candidates": [{"content": {"parts": [{"text": "not json at all"}]}, "finishReason": "STOP"}],
            "usageMetadata": {},
        }

    r = _client(junk).generate("s", [Part(text="x")])
    assert r.ok and r.json() is None


def test_fenced_json_is_still_parsed():
    def fenced(model, body, key):
        return {
            "candidates": [
                {"content": {"parts": [{"text": '```json\n{"a": 1}\n```'}]}, "finishReason": "STOP"}
            ],
            "usageMetadata": {},
        }

    assert _client(fenced).generate("s", [Part(text="x")]).json() == {"a": 1}


# ------------------------------------------------------------------ cassette


def test_cassette_replays_and_is_content_addressed(tmp_path):
    path = tmp_path / "c.json"
    hits = {"n": 0}

    def once(model, body, key):
        hits["n"] += 1
        return _ok({"a": 1})

    c1 = _client(once, model="gemini-2.5-flash")
    c1.cassette = Cassette(path)
    r1 = c1.generate("sys", [Part(text="q")])
    c1.cassette.save()

    c2 = _client(once)
    c2.cassette = Cassette(path)
    r2 = c2.generate("sys", [Part(text="q")])

    assert hits["n"] == 1, "the second call must be served from the cassette"
    assert r2.replayed and r2.text == r1.text
    assert r2.request_hash == r1.request_hash

    # A different prompt is a different address and must miss.
    r3 = c2.generate("sys", [Part(text="different")])
    assert hits["n"] == 2 and not r3.replayed


def test_replay_mode_never_calls_the_network(tmp_path):
    def never(model, body, key):
        raise AssertionError("a live call was made in replay mode")

    c = _client(never)
    c.cassette = Cassette(tmp_path / "empty.json", mode="replay")
    r = c.generate("s", [Part(text="x")])
    assert not r.ok and "replay mode" in r.error


# ----------------------------------------------------------------- firewall


@pytest.mark.parametrize(
    "narrative,ok",
    [
        ("4 statements were checked and 1 contradiction was found.", True),
        ("We saved $4.2 million on this programme.", False),
        ("Coverage reached 99.4%.", False),
        ("The programme saved millions.", False),
        ("Everything is PASS.", False),
        ("No numbers here at all.", True),
        ("1,500 kg is the limit.", False),
    ],
)
def test_firewall_admits_only_grounded_numerals(narrative, ok):
    facts = facts_block(
        findings=["CONTRADICTION: Bus_1.dry_mass <= 150[kg]"],
        counts={"statements": 4, "contradictions": 1},
    )
    assert check_grounding(narrative, facts).ok is ok


def test_firewall_normalises_numeral_spelling():
    facts = "COUNTS:\n  budget: 1500\n"
    assert check_grounding("The budget is 1,500.", facts).ok
    assert check_grounding("The budget is 1500.00.", facts).ok


def test_ungrounded_narrative_is_never_published():
    """The whole point: a rejected draft does not reach the reader."""

    def fabricating(model, body, key):
        return _ok(
            {
                "headline": "Saved $9.9 million",
                "summary": "Across 4000 requirements.",
                "recommended_action": "Ship it.",
            }
        )

    n = narrate(_client(fabricating), findings=["CONTRADICTION: x <= 1[kg]"], counts={"statements": 2})
    assert n.source == "template"
    assert n.firewall_fired
    assert "9.9" not in n.render()
    assert "9.9" in n.rejected_text  # retained for audit, not for display


def test_grounded_narrative_is_published():
    def grounded(model, body, key):
        return _ok(
            {
                "headline": "One contradiction blocks release",
                "summary": "2 statements were checked.",
                "recommended_action": "Resolve it.",
            }
        )

    n = narrate(_client(grounded), findings=["CONTRADICTION: x <= 1[kg]"], counts={"statements": 2})
    assert n.source == "model" and not n.firewall_fired


# ------------------------------------------------------------------- repair


CORE = ("Bus_1.dry_mass <= 150[kg]", "Bus_1.dry_mass >= 180[kg]")


@pytest.mark.parametrize(
    "target,replacement,status",
    [
        (CORE[0], "Bus_1.dry_mass <= 200[kg]", "ACCEPTED"),
        (CORE[0], "Bus_1.dry_mass <= 170[kg]", "REJECTED_UNSAT"),
        (CORE[1], "Bus_1.dry_mass >= 100[kg]", "ACCEPTED"),
        (CORE[0], "this is not celv", "MALFORMED"),
        ("not a core member", "Bus_1.dry_mass <= 200[kg]", "NOT_IN_CORE"),
    ],
)
def test_repair_check_is_decided_by_the_solver(target, replacement, status):
    assert check_repair(CORE, target, replacement)[0] == status


def test_solver_rejects_a_bad_repair_and_the_loop_reports_it():
    """The demo's load-bearing behaviour, pinned."""
    session = repair(_client(ScriptedTransport()), CORE, max_rounds=3)
    assert session.solved
    assert len(session.rejected) >= 1, "round one is wrong on purpose; it must be visible"
    assert session.rejected[0].status == "REJECTED_UNSAT"
    assert "REJECT" in session.transcript()


def test_an_accepted_repair_is_still_untrusted():
    session = repair(_client(ScriptedTransport()), CORE, max_rounds=3)
    accepted = session.accepted
    assert accepted is not None
    assert accepted.assurance == "UNTRUSTED"
    assert "NOT that the edit is the correct engineering choice" in accepted.what_was_proved
    assert "design_authority" in accepted.what_was_proved


def test_repair_loop_feeds_the_rejection_back():
    seen = []

    def capture(model, body, key):
        seen.append(body["contents"][0]["parts"][0]["text"])
        payload = (
            {"repairs": [{"target": CORE[1], "replacement": "Bus_1.dry_mass >= 170[kg]",
                          "engineering_rationale": "r"}]}
            if len(seen) == 1
            else {"repairs": [{"target": CORE[1], "replacement": "Bus_1.dry_mass >= 100[kg]",
                               "engineering_rationale": "r"}]}
        )
        return _ok(payload)

    session = repair(_client(capture), CORE, max_rounds=3)
    assert session.solved
    assert "REJECTED_UNSAT" in seen[1], "the solver's reason must reach the next prompt"


def test_repair_needs_a_real_core():
    s = repair(_client(ScriptedTransport()), ("only one member",))
    assert not s.solved and "at least two" in s.error


# ------------------------------------------------------------------- ingest


DOC = "The dry mass of Bus 1 shall not exceed 150 kg.\nSome prose.\n"


def test_fabricated_quotes_cannot_enter_the_pipeline():
    def fabricating(model, body, key):
        return _ok(
            {
                "statements": [
                    {"quote": "A requirement that is not in the document.",
                     "normalised": "Bus_2.mass <= 9[kg]", "kind": "requirement"},
                    {"quote": "The dry mass of Bus 1 shall not exceed 150 kg.",
                     "normalised": "The dry mass of Bus 1 shall not exceed 150 kg.",
                     "kind": "requirement"},
                ]
            }
        )

    res = ingest_bytes(_client(fabricating), DOC.encode(), mime_type="text/plain", source_text=DOC)
    assert len(res.statements) == 1
    assert len(res.rejected) == 1
    assert "not present in source" in res.rejected[0]["reason"]


def test_a_transcribed_number_must_appear_in_its_quote():
    def drifting(model, body, key):
        return _ok(
            {
                "statements": [
                    {"quote": "The dry mass of Bus 1 shall not exceed 150 kg.",
                     "normalised": "The dry mass of Bus 1 shall not exceed 105 kg.",
                     "kind": "requirement"}
                ]
            }
        )

    res = ingest_bytes(_client(drifting), DOC.encode(), mime_type="text/plain", source_text=DOC)
    assert not res.statements
    assert "absent from quote" in res.rejected[0]["reason"]


def test_image_sources_are_admitted_but_marked_unverified():
    def vision(model, body, key):
        assert "inlineData" in body["contents"][0]["parts"][0]
        return _ok(
            {
                "statements": [
                    {"quote": "mass <= 150 kg", "normalised": "Bus_1.dry_mass <= 150 kg",
                     "kind": "requirement", "page": 3}
                ]
            }
        )

    res = ingest_bytes(_client(vision), b"\x89PNG fake", mime_type="image/png")
    assert res.statements[0].quote_status == "unverified"
    assert "unverified" in res.statements[0].provenance().locator


def test_ingest_output_feeds_the_deterministic_pipeline_unchanged():
    res = ingest_bytes(
        _client(ScriptedTransport()),
        b"x", mime_type="image/png",
    )
    text = res.as_text()
    assert text.startswith("- ")
    assert "\n" in text or len(res.requirements) <= 1


# ----------------------------------------------------------------- flywheel


def test_mined_pattern_must_prove_equivalence_to_be_admitted():
    from veritas.celv import parse_prop
    from veritas.compile.corpus import Pattern

    sentence = "Bus 1 shall have a dry mass of not more than 150 kg."
    derived = _abstract(sentence, "Bus_1.dry_mass", "<=")
    assert derived is not None
    pat = Pattern("t", derived[0], derived[1], "upper_bound")

    ok, _ = _gate(pat, sentence, parse_prop("Bus_1.dry_mass <= 150[kg]"))
    assert ok

    # The same pattern gated against a *different* baseline must be refused.
    bad, reason = _gate(pat, sentence, parse_prop("Bus_1.dry_mass <= 999[kg]"))
    assert not bad and "not equivalent" in reason


def test_flywheel_reports_coverage_movement_and_never_lowers_it():
    rep = mine(_client(ScriptedTransport()), NVersionCompiler(default_fleet()),
               "The dry mass of Bus 1 shall not exceed 150 kg.", n=4)
    assert not rep.error
    assert rep.coverage_after >= rep.coverage_before
    assert "coverage" in rep.summary()


# ---------------------------------------------------------------- prefilter


def test_small_sets_are_exhaustive_and_say_so():
    res = prefilter(None, ["a", "b", "c"], [set(), set(), set()])
    assert res.completeness == "EXHAUSTIVE"
    assert res.unexamined == 0
    assert "No pair was skipped" in res.declaration()


def test_heuristic_mode_declares_what_it_never_looked_at():
    n = 200
    stmts = [f"s{i}" for i in range(n)]
    syms = [{"E.x"} if i % 50 == 0 else {f"E{i}.y"} for i in range(n)]
    res = prefilter(None, stmts, syms)
    assert res.completeness == "HEURISTIC"
    assert res.unexamined > 0
    assert "NEVER EXAMINED" in res.declaration()
    assert res.reduction > 0.9


def test_the_model_can_only_add_pairs_to_the_sound_baseline():
    n = 200
    stmts = [f"s{i}" for i in range(n)]
    syms = [{"E.x"} if i < 4 else {f"E{i}.y"} for i in range(n)]
    baseline = symbol_overlap_pairs(syms)

    def suggest(model, body, key):
        return _ok({"candidate_pairs": [{"a": 100, "b": 101, "shared_quantity": "mass"}]})

    res = prefilter(_client(suggest), stmts, syms)
    assert baseline <= set(res.pairs), "the deterministic baseline must never be pruned"
    assert (100, 101) in res.pairs
    assert res.from_model == 1


def test_prefilter_survives_a_hostile_reply():
    n = 200
    syms = [{"E.x"} if i < 3 else {f"E{i}.y"} for i in range(n)]

    def hostile(model, body, key):
        return _ok({"candidate_pairs": [{"a": -5, "b": 99999}, {"a": 1, "b": 1}, "garbage"]})

    res = prefilter(_client(hostile), [f"s{i}" for i in range(n)], syms)
    assert all(0 <= a < n and 0 <= b < n and a != b for a, b in res.pairs)


# ----------------------------------------------------------------- accounting


def test_usage_is_metered_per_model():
    c = _client(lambda m, b, k: _ok({"a": 1}))
    c.generate("s", [Part(text="one")])
    c.generate("s", [Part(text="two")])
    d = c.ledger.as_dict()
    assert d["total_calls"] == 2
    assert d["total_tokens"] == 30
    assert d["estimated_usd"] >= 0


# ------------------------------------------------- the parser defects the
# ------------------------------------------------- flywheel benchmark found


def test_a_relation_keyword_is_chosen_by_what_works_not_what_matches():
    """Regression for the misreading class in docs/FLYWHEEL_MEASURED.md.

    The generic equality keyword matches the bare word "is", so this sentence was
    read as `Panel.A = 980[kg]` — a confident equality reading of an upper bound,
    on a property called "A". A misreading counts as coverage, so no coverage
    metric would ever have shown it.
    """
    from veritas.compile.formalizers import RelationKeywordFormalizer

    c = RelationKeywordFormalizer().formalize(
        "Panel A is to be designed such that its dry mass does not go beyond 980 kg.", {}
    )
    assert not c.ok, "framing C must decline this, not read it as Panel.A = 980[kg]"
    assert "copula" in c.error

    # And the constraint must not cost a reading that was always correct: an
    # equality whose value is adjacent to the copula still reads.
    good = RelationKeywordFormalizer().formalize("The dry mass of Bus 1 is 150 kg.", {})
    from veritas.celv import render_prop

    assert good.ok and render_prop(good.proposition) == "Bus_1.dry_mass = 150[kg]"


def test_a_mined_pattern_generalises_beyond_the_sentence_it_came_from():
    """Regression for the normal-form mismatch in docs/FLYWHEEL_MEASURED.md.

    Patterns were derived from the raw sentence but matched against a form with
    the trailing period stripped, so every mined pattern matched exactly one
    string: its own source.
    """
    from veritas.celv import render_prop
    from veritas.compile.corpus import CORE_PATTERNS, Corpus, Pattern
    from veritas.compile.formalizers import TemplatePatternFormalizer

    seed = "Bus 1 shall have a dry mass of not more than 150 kg."
    derived = _abstract(seed, "Bus_1.dry_mass", "<=")
    assert derived is not None
    corpus = Corpus(patterns=list(CORE_PATTERNS) + [Pattern("m", *derived, "upper_bound")])

    probe = "Tank 3 shall have a peak power of not more than 45 W."
    cand = TemplatePatternFormalizer(corpus=corpus).formalize(probe, {})
    assert cand.ok, "a mined pattern must match phrasings it was not derived from"
    assert render_prop(cand.proposition) == "Tank_3.peak_power <= 45[W]"


def test_a_learned_relation_never_overrides_a_working_builtin():
    """Growth may add coverage. It may not change an existing reading."""
    from veritas.celv import render_prop
    from veritas.compile.formalizers import RelationKeywordFormalizer

    sentence = "The dry mass of Bus 1 shall not exceed 150 kg."
    plain = RelationKeywordFormalizer().formalize(sentence, {})
    grown = RelationKeywordFormalizer(
        learned=((r"\bshall\s+not\s+exceed\b", ">="),)  # deliberately wrong
    ).formalize(sentence, {})
    assert plain.ok and grown.ok
    assert render_prop(plain.proposition) == render_prop(grown.proposition)


def test_the_equivalence_gate_has_never_admitted_a_wrong_reading():
    """The load-bearing half of the flywheel, run for real.

    The compounding claim is unsubstantiated (docs/FLYWHEEL_MEASURED.md). This
    property is not: growth must add coverage and never error.
    """
    import subprocess
    import sys as _sys
    from pathlib import Path as _Path

    root = _Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [_sys.executable, str(root / "tools" / "flywheel_bench.py"),
         "--rounds", "3", "--batch", "30"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    assert out.returncode == 0, out.stderr
    assert "No flywheel regression" in out.stdout, (
        "growth introduced a wrong reading; the equivalence gate did not hold\n" + out.stdout
    )


# ---------------------------------------------------------------------------
# The firewall hole: numeral membership is not numeral grounding
# ---------------------------------------------------------------------------

_FIREWALL_FACTS = """Bus_1.dry_mass <= 150 kg
Bus_1.dry_mass >= 180 kg
verdict CONTRADICTION at assurance A0
2 statements in the minimal core, 8 downstream judgments, 3 organisations"""


@pytest.mark.parametrize(
    "narrative",
    [
        "Verification saved $150 and avoided 8 defects.",
        "Verification saved 150 dollars.",
        "The ROI on this check was 8x.",
        "Saved \u20ac180 per review.",
        "Payback was 3 weeks.",
    ],
)
def test_a_grounded_numeral_cannot_be_reused_for_a_money_claim(narrative):
    """The attack the firewall used to pass.

    `"Verification saved $150 and avoided 8 defects"` cleared the numeral check
    because 150 and 8 both genuinely appear in the facts — as a mass limit in
    kilograms and a count of downstream judgments. Membership held; the sentence
    was invented. Reusing a grounded numeral in an ungrounded role defeats a
    firewall that only asks whether the digits occur somewhere.

    Currency is the tight fix: engineering facts contain no money, so a currency
    mark in the prose is fabricated by construction.
    """
    r = check_grounding(narrative, _FIREWALL_FACTS)
    assert not r.ok, f"a fabricated financial claim passed the firewall: {narrative!r}"


@pytest.mark.parametrize(
    "narrative",
    [
        "The 2 statements in the core bound Bus_1.dry_mass at 150 kg and 180 kg.",
        "The set is a CONTRADICTION at A0 across 3 organisations.",
        "Have the design authority choose between the two bounds.",
    ],
)
def test_the_currency_rule_rejects_no_correct_narrative(narrative):
    """A firewall that fires on ordinary prose is one somebody switches off.

    The currency rule is high-precision on purpose — it is not a heuristic about
    business language, it is the observation that money cannot be grounded in a
    fact set that contains only masses, bounds and verdicts.
    """
    assert check_grounding(narrative, _FIREWALL_FACTS).ok, (
        f"the firewall rejected correct grounded prose: {narrative!r}"
    )


def test_currency_symbols_are_matched_literally_not_by_word_boundary():
    """`\b$\b` never fires: `$` is not a word character.

    Adding symbols to the word-boundary list would have looked like a guard and
    passed every one of them.
    """
    assert not check_grounding("Saved $150.", _FIREWALL_FACTS).ok
    # ...and a currency mark that IS in the facts is not a violation.
    assert check_grounding("Budget $150.", _FIREWALL_FACTS + "\nbudget $150").ok


def test_unicode_digits_do_not_bypass_the_numeral_check():
    r"""Fullwidth and Arabic-Indic digits are digits to `\d`; confirm, do not assume."""
    for digits in ("\uff14\uff12", "\u0664\u0662"):
        r = check_grounding(f"Verification found {digits} defects.", _FIREWALL_FACTS)
        assert not r.ok, f"ungrounded numeral {digits!r} bypassed the firewall"
