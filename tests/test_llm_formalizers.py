"""The LLM members of the N-version fleet are UNTRUSTED peers, forever.

These tests pin the invariant that matters for the OpenAI/AI-native surface:
a language model translates; it never judges. Concretely:

  * with no key and no injected transport, the member *abstains* — it never
    raises and never fabricates a candidate;
  * a valid model reply becomes a `Candidate` classified UNTRUSTED, whose
    proposition passes the same grammar every other candidate uses;
  * a candidate reaches a verdict only through §8.2 semantic agreement with an
    *independent vendor* — two members from the same vendor are not evidence;
  * malformed / hallucinated replies are contained as abstentions.

No test here touches the network. The transport is injected.
"""

from __future__ import annotations

import json

import pytest

from veritas.compile import (
    NVersionCompiler,
    OpenAIFormalizer,
    UnitAnchoredFormalizer,
    available_llm_formalizers,
    default_fleet,
    fleet_with_llms,
)
from veritas.compile.plane import Candidate
from veritas.judgment.model import Kind
from veritas.lattice import Assurance


def _stub_post(reply: dict):
    """A transport that returns a fixed JSON string, ignoring the request."""

    def post(system, user, model, api_key):  # noqa: ANN001
        return json.dumps(reply)

    return post


def test_openai_member_abstains_without_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    f = OpenAIFormalizer()  # no injected transport, no key
    c = f.formalize("The dry mass shall not exceed 150 kg.", {})
    assert isinstance(c, Candidate)
    assert not c.ok  # abstained
    assert c.proposition is None
    assert "OPENAI_API_KEY" in c.error


def test_openai_member_never_raises_on_broken_transport():
    def boom(*_a, **_k):
        raise RuntimeError("network down")

    f = OpenAIFormalizer(post=boom)
    c = f.formalize("The dry mass shall not exceed 150 kg.", {})
    assert not c.ok
    assert "abstained" in c.error  # contained, not propagated


def test_openai_member_contains_hallucinated_json():
    # Model returns a number that parses but a unit that does not resolve.
    f = OpenAIFormalizer(post=_stub_post({"proposition": "Bus.mass <= 150[flurbles]", "symbol": "Bus.mass", "unit": "flurbles"}))
    c = f.formalize("The dry mass shall not exceed 150 kg.", {})
    assert not c.ok
    # An invented unit is not merely rejected — it is unrepresentable in the
    # grammar, so containment happens at parse time. Either way: abstention.
    assert "flurbles" in c.error


def test_openai_candidate_is_untrusted_and_reaches_verdict_only_by_agreement():
    stmt = "The dry mass shall not exceed 150 kg."
    reply = {"proposition": "Bus.dry_mass <= 150[kg]", "symbol": "Bus.dry_mass", "unit": "kg"}

    # The model agrees with an *independent vendor* (deterministic unit-anchored).
    fleet = [OpenAIFormalizer(post=_stub_post(reply)), UnitAnchoredFormalizer(), OpenAIFormalizer(post=_stub_post(reply), id="F.openai.2")]
    # Heterogeneity holds: vendors {openai, veritas.deterministic.unit}.
    comp = NVersionCompiler(fleet)
    res = comp.compile(stmt, Kind.SATISFACTION)

    # A reading was produced — but it is UNTRUSTED by construction, capped there.
    assert res.judgment is not None
    assert res.assurance_ceiling is Assurance.UNTRUSTED
    # The proposition that survived is the one two independent members agreed on.
    assert "dry_mass" in str(res.judgment.proposition)


def test_two_same_vendor_members_do_not_satisfy_heterogeneity():
    reply = {"proposition": "Bus.dry_mass <= 150[kg]", "symbol": "Bus.dry_mass", "unit": "kg"}
    with pytest.raises(ValueError, match="heterogeneity"):
        NVersionCompiler([OpenAIFormalizer(post=_stub_post(reply)), OpenAIFormalizer(post=_stub_post(reply), id="F.openai.2"), OpenAIFormalizer(post=_stub_post(reply), id="F.openai.3")])


def test_available_llm_formalizers_reflects_environment(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert available_llm_formalizers() == []

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    vendors = {f.vendor for f in available_llm_formalizers()}
    assert vendors == {"openai"}


def test_fleet_with_llms_degrades_to_default_offline(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    offline = fleet_with_llms()
    assert [type(f) for f in offline] == [type(f) for f in default_fleet()]
    # And it still compiles a clean sentence to a real reading, offline.
    comp = NVersionCompiler(offline)
    res = comp.compile("The dry mass shall not exceed 150 kg.", Kind.SATISFACTION)
    assert res.judgment is not None
    assert res.assurance_ceiling is Assurance.UNTRUSTED


def test_fleet_with_llms_adds_openai_when_keyed(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    fleet = fleet_with_llms()
    vendors = {f.vendor for f in fleet}
    assert "openai" in vendors
    assert "veritas.deterministic.template" in vendors  # still heterogeneous
