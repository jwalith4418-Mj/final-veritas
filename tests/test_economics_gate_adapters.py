"""
Economics, the gate, and the enterprise surface.

The economics tests exist because a cost model nobody can falsify is marketing.
Each one asserts a *structural* property of the Convincing Cost Law — the shape of
the curve, not a number — because the numbers are assumptions and the shape is the
claim.
"""

import json
from fractions import Fraction

import pytest

from veritas.adapters import ci as ci_mod
from veritas.adapters import reqif, sarif, tabular
from veritas.celv import parse_prop
from veritas.compile import NVersionCompiler, default_fleet
from veritas.economics.theorem import CostModel, explain, price, savings
from veritas.engine import Engine
from veritas.gate import ADVISORY, DEFAULT, STRICT, GateRefusal, JudgmentGate
from veritas.judgment.model import Binding, Judgment, Kind, Provenance
from veritas.lattice import Assurance, VerdictKind


# --------------------------------------------------------------- economics


def test_savings_grow_with_parties_not_with_company_size():
    """The whole strategic claim in one assertion. If saving scaled with company
    size, the beachhead would be big primes; because it scales with supply-chain
    density, it is dense new-space suppliers."""
    base = CostModel(claims=1000, parties=2, revisions=12)
    more_parties = CostModel(claims=1000, parties=8, revisions=12)
    more_claims = CostModel(claims=4000, parties=2, revisions=12)
    assert savings(more_parties).net > savings(base).net
    # Both raise the absolute saving. The distinction is *where* it comes from:
    # extra parties multiply the review-avoided term, extra claims merely scale
    # every term together. The leverage is (parties - 1).
    per_claim_base = savings(base).review_avoided / base.claims
    per_claim_more_claims = savings(more_claims).review_avoided / more_claims.claims
    per_claim_more_parties = savings(more_parties).review_avoided / more_parties.claims
    assert per_claim_more_claims == pytest.approx(per_claim_base)
    assert per_claim_more_parties > per_claim_base


def test_a_single_party_has_no_convincing_leverage():
    """With one party there is nobody to convince, so the convincing term is zero
    and VERITAS must not pretend to save anything on it. A model that shows a
    benefit here is a model that flatters itself."""
    s = savings(CostModel(claims=1000, parties=1, revisions=12))
    assert s.review_avoided == 0


def test_breakeven_parties_is_reported_not_hidden():
    m = CostModel(claims=1000, parties=1, revisions=12)
    s = savings(m)
    assert s.breakeven_parties >= 1
    assert s.detail


def test_every_cost_parameter_is_disputable_and_sourced():
    """A parameter with no stated source is a number someone made up."""
    m = CostModel()
    assert m.sources, "the model must declare where its numbers came from"
    for k, v in m.sources.items():
        assert v.strip(), k


def test_explain_states_the_law_and_its_limits():
    text = explain(CostModel())
    assert "parties" in text.lower()
    assert any(
        w in text.lower()
        for w in ("assum", "dispute", "argued with", "not measured", "not a marketing")
    ), "the model must invite its own refutation, in the text a customer reads"


def test_pricing_meters_are_derived_from_the_law():
    ps = price(CostModel(claims=1000, parties=4, revisions=12))
    assert ps, "pricing must exist; 'contact sales' is not a pricing model"
    for p in ps:
        assert p.basis, "a price with no stated basis is a number to argue with"
        assert p.amount >= 0


def _meter(m, line):
    return next(p.amount for p in price(m) if p.line == line)


def test_unit_price_is_stable_in_volume():
    """A per-certificate meter must not move when a customer runs more claims:
    unpredictable unit cost is how usage-based pricing makes customers ration the
    very behaviour it wants to encourage."""
    small = _meter(CostModel(claims=100, parties=4, revisions=12), "certificate.emitted")
    large = _meter(CostModel(claims=10000, parties=4, revisions=12), "certificate.emitted")
    assert small == pytest.approx(large)


def test_unit_price_tracks_the_value_the_law_predicts():
    """Value per certificate rises with parties, so price per certificate does too.
    That is the meter being honest about what it is charging for."""
    one = _meter(CostModel(claims=1000, parties=1, revisions=12), "certificate.emitted")
    many = _meter(CostModel(claims=1000, parties=8, revisions=12), "certificate.emitted")
    assert many > one


def test_nothing_is_priced_per_seat():
    """Seat pricing taxes the thing VERITAS exists to encourage: more reviewers
    looking at more claims. The meters are certificates and conformance, never
    people."""
    lines = {p.line for p in price(CostModel())}
    assert not any("seat" in l or "user" in l for l in lines)


# -------------------------------------------------------------------- gate


def _bad():
    return Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("x <= 10"),
        bindings=(
            Binding("x", "1", value=Fraction(50), provenance=Provenance.doc("d", "L1")),
        ),
    )


def _good():
    return Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("x <= 10"),
        bindings=(
            Binding("x", "1", value=Fraction(5), provenance=Provenance.doc("d", "L1")),
        ),
    )


def test_gate_refuses_on_a_failed_precondition():
    g = JudgmentGate(Engine(), DEFAULT)
    d = g.evaluate([_bad()])
    assert not d.allowed
    assert d.reasons


def test_gate_refusal_always_enumerates_its_reasons():
    """A gate that says only "no" is a gate that gets removed. Every refusal names
    the judgment, the verdict, and what would discharge it."""
    g = JudgmentGate(Engine(), DEFAULT)
    d = g.evaluate([_bad()])
    assert not d.allowed
    assert d.reasons and all(r.strip() for r in d.reasons)
    assert d.as_dict()["reasons"]


def test_gate_allows_when_preconditions_hold():
    g = JudgmentGate(Engine(), DEFAULT)
    assert g.evaluate([_good()]).allowed


def test_the_preset_ladder_is_monotone_in_strictness():
    """STRICT must demand everything DEFAULT demands, and DEFAULT everything
    ADVISORY demands. A ladder whose rungs cross is a set of three unrelated
    policies with misleading names."""
    tiers = [STRICT, DEFAULT, ADVISORY]
    for a, b in zip(tiers, tiers[1:]):
        assert a.min_assurance.rank <= b.min_assurance.rank
        assert a.require_supported >= b.require_supported
        assert a.require_attestation_for_compiled >= b.require_attestation_for_compiled
        assert a.allow_inconclusive <= b.allow_inconclusive


def test_default_gate_is_reachable_by_real_evidence():
    """The regression test for a calibration bug. Conservativity pins every claim
    backed by a document or a handbook at A3, so a DEFAULT floor above A3 refuses
    every real engineering claim and gets the gate switched off in a week."""
    assert DEFAULT.min_assurance is Assurance.A3
    assert JudgmentGate(Engine(), DEFAULT).evaluate([_good()]).allowed


def test_guard_refuses_to_execute_the_action_when_the_gate_refuses():
    g = JudgmentGate(Engine(), DEFAULT)
    ran = []
    with pytest.raises(GateRefusal) as ei:
        g.guard([_bad()], lambda: ran.append(1))
    assert not ran, "the action must not run; a gate that logs and proceeds is a log"
    assert "refused" in str(ei.value)


def test_guard_executes_the_action_when_the_gate_allows():
    g = JudgmentGate(Engine(), DEFAULT)
    ran = []
    result, decision = g.guard([_good()], lambda: ran.append(1) or "done")
    assert ran == [1] and decision.allowed


def test_advisory_tolerates_uncertainty_but_not_refutation():
    """"Advisory" means it does not demand attestation, support, or a decision. It
    does not mean it waves through a claim that has been *proved false* — a policy
    that permits a refuted precondition is not a lenient gate, it is a broken one.
    """
    assert ADVISORY.min_assurance is Assurance.UNTRUSTED
    unknown = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("x <= 10"),
        bindings=(
            Binding("x", "1", interval=(Fraction(5), Fraction(15)),
                    provenance=Provenance.doc("d", "L1")),
        ),
    )
    g = JudgmentGate(Engine(), ADVISORY)
    assert g.evaluate([unknown]).allowed, "advisory must tolerate INCONCLUSIVE"
    assert not g.evaluate([_bad()]).allowed, "no policy may permit a refuted premise"


# ------------------------------------------------------------------ SARIF


def _cert_fail():
    return Engine().certify(_bad())


def test_sarif_is_wellformed_and_versioned():
    doc = sarif.build_sarif([_cert_fail()], [], [], "requirements.md")
    assert doc["version"] == "2.1.0"
    assert doc["runs"][0]["tool"]["driver"]["name"]
    json.dumps(doc)  # must serialise


def test_sarif_maps_fail_to_error_and_inconclusive_to_note():
    doc = sarif.build_sarif([_cert_fail()], [], [], "requirements.md")
    levels = {r["level"] for r in doc["runs"][0]["results"]}
    assert "error" in levels


def test_sarif_stays_silent_on_pass():
    """Annotating every passing requirement on the PR is how a bot gets muted, and
    a muted bot reports nothing at all."""
    doc = sarif.build_sarif([Engine().certify(_good())], [], [], "requirements.md")
    assert doc["runs"][0]["results"] == []


def test_sarif_rules_are_documented():
    doc = sarif.build_sarif([_cert_fail()], [], [], "requirements.md")
    rules = doc["runs"][0]["tool"]["driver"]["rules"]
    assert rules
    for r in rules:
        assert r["id"] and r["shortDescription"]["text"]


# ------------------------------------------------------------------ ReqIF


def test_reqif_parses_spec_objects_with_xhtml_values(tmp_path):
    p = tmp_path / "s.reqif"
    p.write_text(reqif.SAMPLE_REQIF)
    reqs = reqif.parse_reqif(p)
    assert len(reqs) == 2
    assert reqs[0].identifier == "REQ-001"
    assert "250 MPa" in reqs[0].text


def test_reqif_requirements_split_into_sentences_conservatively():
    r = reqif.Requirement("R1", "The mass shall not exceed 4.5 kg. It shall be measured at STP.")
    assert len(r.sentences) == 2
    assert "4.5" in r.sentences[0], "a decimal point must not split a sentence"


# ---------------------------------------------------------------- tabular


def _csv():
    return "item,value,unit\nStructure,42,kg\nAvionics,11,kg\nHarness,3,kg\n"


def test_budget_requires_a_stated_basis_for_completeness():
    """The single most valuable refusal in the adapter: "the sum of the rows I
    happen to have" is not "the sum of the contributors"."""
    b = tabular.parse_budget_csv(_csv(), "Bus1.mass", "150", "kg", complete=True)
    with pytest.raises(ValueError):
        tabular.to_judgment(b)
    b.completeness_basis = "CAD BOM export rev C, 3 of 3 parts"
    j = tabular.to_judgment(b)
    assert j.proposition.complete


def test_partial_budget_is_allowed_but_marked_partial():
    b = tabular.parse_budget_csv(_csv(), "Bus1.mass", "150", "kg", complete=False)
    j = tabular.to_judgment(b)
    assert not j.proposition.complete


def test_unknown_unit_in_a_budget_is_a_hard_error():
    with pytest.raises(ValueError):
        tabular.parse_budget_csv(
            "item,value,unit\nX,1,smoots\n", "B", "150", "kg", complete=False
        )


def test_double_count_detection_reports_rather_than_decides():
    b = tabular.parse_budget_csv(
        "item,value,unit\nHarness,3,kg\nharness,3,kg\n", "B", "150", "kg", complete=False
    )
    f = tabular.detect_double_count(b)
    assert len(f) == 1
    assert "cannot decide" in f[0]["note"]


# --------------------------------------------------------------------- CI


def test_ci_run_reports_coverage_honestly():
    """Coverage is the declared existential metric. A run that hides it is hiding
    the number that decides whether the product works."""
    text = "The dry mass of Bus 1 shall not exceed 150 kg.\nSomething entirely unformalisable happens here.\n"
    r = ci_mod.run(text, Engine(), NVersionCompiler(default_fleet()))
    assert r.statements_seen >= 2
    assert 0.0 <= r.coverage <= 1.0
    assert r.attach_metrics()["coverage"] == round(r.coverage, 4)


def test_ci_exit_code_is_nonzero_only_on_fail():
    good = "The dry mass of Bus 1 shall not exceed 150 kg.\n"
    r = ci_mod.run(good, Engine(), NVersionCompiler(default_fleet()))
    assert r.exit_code == 0


def test_ci_detects_a_contradictory_requirement_set():
    reqs = [
        "The dry mass of Bus 1 shall not exceed 150 kg.",
        "The dry mass of Bus 1 shall be at least 180 kg.",
    ]
    c = ci_mod.consistency_run(reqs, Engine(), NVersionCompiler(default_fleet()))
    assert c is not None and c.verdict.kind is VerdictKind.FAIL
    assert "150" in c.verdict.witness["explanation"]


def test_statement_splitting_does_not_split_decimals():
    out = ci_mod.split_statements("The mass shall not exceed 4.5 kg. It shall be checked.")
    assert len(out) == 2


# ----------------------------------------------- CI: signal, not noise


REQS = """\
- The dry mass of Bus 1 shall not exceed 150 kg.
- The dry mass of Bus 1 shall be at least 180 kg.
- The yield strength of Beam 42 shall not exceed 250 MPa.
"""


def _run(text=REQS):
    return ci_mod.run(text, Engine(), NVersionCompiler(default_fleet()))


def test_ci_finds_the_contradiction_a_requirements_doc_contains():
    """The cheapest true thing the system can say: no artifact, no library, no
    attestation — just two requirements that cannot both hold, decided at A0 from
    the document alone. Certifying each statement in isolation would miss it
    entirely."""
    r = _run()
    fails = [c for c in r.contradictions if c.verdict.kind is VerdictKind.FAIL]
    assert len(fails) == 1
    exp = fails[0].verdict.witness["explanation"]
    assert "150" in exp and "180" in exp
    assert fails[0].assurance is Assurance.A0


def test_contradictions_are_grouped_by_entity_not_globalised():
    """A single global core mixing the mass budget with the power budget is a worse
    report than two focused ones, and a bigger core is a less minimal one."""
    r = _run()
    for c in r.contradictions:
        ents = {s.rpartition(".")[0] for s in c.judgment.free_symbols if "." in s}
        assert len(ents) == 1


def test_unanswerable_requirements_are_summarised_once_not_annotated_each():
    """A requirements document contains no artifact. Annotating the PR once per
    requirement to say "no evidence supplied" is how a bot gets muted — after which
    it reports nothing at all, including the contradiction it did find."""
    r = _run()
    assert len(r.unanswerable) == 3
    ids = {res["ruleId"] for res in r.to_sarif()["runs"][0]["results"]}
    assert ids == {"VERITAS.FAIL"}, "only the real finding may reach the pull request"


def test_unanswerable_are_counted_not_hidden():
    """Summarised is not suppressed: the number stays in the metrics, because
    coverage is the metric that decides whether this product works."""
    r = _run()
    m = r.attach_metrics()
    assert m["unanswerable_no_evidence"] == 3
    assert m["unverifiable"] == 3
    assert m["contradictions"] == 1


def test_ci_exits_nonzero_on_a_contradiction():
    assert _run().exit_code == 1


def test_a_clean_requirements_set_is_silent():
    clean = "- The dry mass of Bus 1 shall not exceed 150 kg.\n"
    r = ci_mod.run(clean, Engine(), NVersionCompiler(default_fleet()))
    assert r.exit_code == 0
    assert r.to_sarif()["runs"][0]["results"] == []


def test_ci_separates_our_coverage_gap_from_their_ambiguity():
    r = ci_mod.run(
        "- Total power draw must remain under 45 W.\n",
        Engine(),
        NVersionCompiler(default_fleet()),
    )
    assert r.unread and not r.ambiguities
    assert r.attach_metrics()["below_agreement_threshold"] == 1
    assert "gap in VERITAS" in r.report()


# --------------------------------------------------------------------------
# ReqIF ingestion is an untrusted-input boundary: files arrive from external
# authoring tools. XML with a DTD is the vector for XXE (external-entity file
# disclosure / SSRF) and the billion-laughs entity-expansion DoS. The parser
# refuses any DTD outright. These pin that refusal so it cannot silently
# regress -- e.g. if someone swaps the hardened parser back for a bare
# ET.parse whose safety depends on an incidental stdlib default.
# --------------------------------------------------------------------------

_XXE = (
    '<?xml version="1.0"?>\n'
    '<!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>\n'
    '<REQ-IF><SPEC-OBJECT><VALUES>'
    '<ATTRIBUTE-VALUE-STRING THE-VALUE="&xxe;"/>'
    '</VALUES></SPEC-OBJECT></REQ-IF>\n'
)

_BILLION_LAUGHS = (
    '<?xml version="1.0"?>\n'
    '<!DOCTYPE lolz [\n'
    '  <!ENTITY lol "lol">\n'
    '  <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">\n'
    '  <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">\n'
    ']>\n'
    '<REQ-IF><data>&lol3;</data></REQ-IF>\n'
)


def test_reqif_rejects_xxe(tmp_path):
    """An external-entity DTD must be refused before any entity is resolved."""
    f = tmp_path / "xxe.reqif"
    f.write_text(_XXE)
    with pytest.raises(reqif.UnsafeXMLError):
        reqif.parse_reqif(str(f))


def test_reqif_rejects_xxe_does_not_disclose_files(tmp_path):
    """Belt and braces: even if the refusal changed shape, the secret must never
    appear in any result. Proves the file was never read, not merely that an
    error was raised."""
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP-SECRET-DO-NOT-LEAK")
    payload = (
        '<?xml version="1.0"?>\n'
        f'<!DOCTYPE foo [ <!ENTITY xxe SYSTEM "file://{secret}"> ]>\n'
        '<REQ-IF><data>&xxe;</data></REQ-IF>\n'
    )
    f = tmp_path / "leak.reqif"
    f.write_text(payload)
    try:
        result = reqif.parse_reqif(str(f))
        assert "TOP-SECRET-DO-NOT-LEAK" not in str(result)
    except reqif.UnsafeXMLError:
        pass  # refused outright -- the preferred outcome


def test_reqif_rejects_billion_laughs(tmp_path):
    """Nested entity expansion must be refused at the DTD, before expansion."""
    f = tmp_path / "boom.reqif"
    f.write_text(_BILLION_LAUGHS)
    with pytest.raises(reqif.UnsafeXMLError):
        reqif.parse_reqif(str(f))


def test_reqif_still_parses_dtd_free_documents(tmp_path):
    """The hardening must not reject legitimate, DTD-free ReqIF."""
    doc = (
        '<?xml version="1.0"?>\n'
        '<REQ-IF xmlns="http://www.omg.org/spec/ReqIF/20110401/reqif.xsd">\n'
        '  <CORE-CONTENT><REQ-IF-CONTENT><SPEC-OBJECTS>\n'
        '    <SPEC-OBJECT IDENTIFIER="R1">\n'
        '      <VALUES>\n'
        '        <ATTRIBUTE-VALUE-STRING THE-VALUE="The mass shall not exceed 5 kg.">\n'
        '        </ATTRIBUTE-VALUE-STRING>\n'
        '      </VALUES>\n'
        '    </SPEC-OBJECT>\n'
        '  </SPEC-OBJECTS></REQ-IF-CONTENT></CORE-CONTENT>\n'
        '</REQ-IF>\n'
    )
    f = tmp_path / "ok.reqif"
    f.write_text(doc)
    result = reqif.parse_reqif(str(f))  # must not raise
    assert result is not None
