"""The swappability claim, executed rather than asserted.

The pitch used to be "why this needs Gemini specifically", which made a
single-vendor dependency the headline and invited the obvious question about
what happens when one vendor changes its terms. The real claim is stronger:

    *the untrusted plane is interchangeable; the gate is the product.*

That is a testable statement, and this file is where it is tested. The load
bearing one is `test_every_vendor_produces_the_same_verdicts`: the same recorded
model words, routed through three different wire formats, must yield the same
unsat core and the same repair decisions — because the verdicts were never
computed from the vendor's response, only from its text.

Everything here runs offline with no key and no mocking library, for the reason
given in `test_untrusted_plane.py`: a safety property that needs a credit card to
re-test is a safety property nobody re-tests.
"""

from __future__ import annotations

import json

import pytest

from veritas.untrusted.client import ModelClient, ModelConfig, Part
from veritas.untrusted.providers import (
    PROVIDERS,
    capability_matrix,
    get_provider,
    resolve_provider,
)
from veritas.untrusted.scripted import ScriptedTransport
from veritas.showtime import run_showtime

VENDORS = sorted(PROVIDERS)

SCHEMA = {
    "type": "object",
    "properties": {"statements": {"type": "array", "items": {"type": "string"}}},
}


def _client(vendor: str, transport=None) -> ModelClient:
    return ModelClient(
        ModelConfig(provider=vendor), transport=transport, sleep=lambda _s: None
    )


# --------------------------------------------------------------- round trip


@pytest.mark.parametrize("vendor", VENDORS)
def test_every_vendor_round_trips_text_and_usage(vendor):
    """Encode a request, answer it in that vendor's shape, decode it back."""
    provider = get_provider(vendor)
    captured = {}

    def transport(model, body, key):
        captured["body"] = body
        return provider.demo_envelope(json.dumps({"statements": ["a"]}), 11, 7)

    c = _client(vendor, transport)
    reply = c.generate("system text", [Part(text="user text")], schema=SCHEMA)

    assert reply.ok, reply.error
    assert reply.json() == {"statements": ["a"]}
    # Usage is normalised into one vocabulary regardless of what the vendor calls it.
    assert reply.usage.prompt_tokens == 11
    assert reply.usage.candidate_tokens == 7
    assert c.ledger.total.calls == 1
    # The prompt actually reached the body somewhere.
    assert "user text" in json.dumps(captured["body"])
    assert "system text" in json.dumps(captured["body"])


@pytest.mark.parametrize("vendor", VENDORS)
def test_requested_schema_is_recoverable_from_the_encoded_body(vendor):
    """`schema_props` must agree with `encode` — the demo routes on it."""
    provider = get_provider(vendor)
    body = provider.encode("sys", [Part(text="u")], SCHEMA, 0.0, 128, None, provider.default_model)
    assert provider.schema_props(body) == {"statements"}


@pytest.mark.parametrize("vendor", VENDORS)
def test_truncation_is_an_error_not_a_short_answer(vendor):
    """A truncated JSON document is a broken one, on every vendor."""
    truncated = {
        "google": {
            "candidates": [{"content": {"parts": [{"text": "{"}]}, "finishReason": "MAX_TOKENS"}],
            "usageMetadata": {},
        },
        "openai": {
            "choices": [{"message": {"content": "{"}, "finish_reason": "length"}],
            "usage": {},
        },
        "anthropic": {
            "content": [{"type": "text", "text": "{"}],
            "stop_reason": "max_tokens",
            "usage": {},
        },
    }[vendor]
    c = _client(vendor, lambda m, b, k: truncated)
    reply = c.generate("s", [Part(text="u")])
    assert not reply.ok
    assert "truncat" in reply.error.lower()


@pytest.mark.parametrize("vendor", VENDORS)
def test_an_empty_response_is_an_abstention_not_a_crash(vendor):
    c = _client(vendor, lambda m, b, k: {})
    reply = c.generate("s", [Part(text="u")])
    assert not reply.ok and reply.error


# ------------------------------------------------------------ interchange


#: The only two fields entitled to differ between vendors, and why.
#:  * `evidence_pack_digest` covers the cassette, whose keys carry the vendor by
#:    design, so a bundle cannot misattribute which model produced its inputs.
#:  * `usage.estimated_usd` is a price, and vendors charge differently for the
#:    identical number of tokens.
_VENDOR_DEPENDENT = {"evidence_pack_digest"}


def _run_as(vendor: str) -> dict:
    import veritas.showtime as st

    original = st._client
    st._client = lambda: (_scripted_client(vendor), False)
    try:
        return run_showtime().normalised()
    finally:
        st._client = original


def test_every_vendor_produces_the_same_verdicts():
    """The whole argument, in one assertion.

    Same recorded model words, three wire formats, identical verdicts — because
    the verdict was computed by the deterministic plane from the text, and the
    vendor only chose how that text was framed on the wire.

    The comparison is over the *whole* normalised artefact minus an explicit
    allowlist, so a newly vendor-dependent field fails this test instead of
    quietly joining the exceptions.
    """
    normalised = {v: _run_as(v) for v in VENDORS}
    baseline = normalised[VENDORS[0]]

    for vendor in VENDORS[1:]:
        other = normalised[vendor]
        assert set(baseline) == set(other)
        differing = {
            k for k in baseline
            if json.dumps(baseline[k], sort_keys=True) != json.dumps(other[k], sort_keys=True)
        }
        # `usage` differs only in price; its token counts must match exactly.
        assert baseline["usage"]["total_calls"] == other["usage"]["total_calls"]
        assert baseline["usage"]["total_tokens"] == other["usage"]["total_tokens"], (
            f"{vendor} consumed a different number of tokens on identical recorded input"
        )
        differing.discard("usage")

        assert differing <= _VENDOR_DEPENDENT, (
            f"{vendor} disagreed with {VENDORS[0]} on {sorted(differing - _VENDOR_DEPENDENT)}; "
            f"a verdict that depends on the vendor means the model was on the trust path"
        )
        # And the part that carries the verdicts must be byte-identical.
        assert baseline["acts"] == other["acts"]
        assert baseline["exit_code"] == other["exit_code"]


def _scripted_client(vendor: str) -> ModelClient:
    c = ModelClient(ModelConfig(provider=vendor), sleep=lambda _s: None)
    c.transport = ScriptedTransport(c.provider)
    return c


# ------------------------------------------------------------- capabilities


def test_a_vendor_that_cannot_read_pdfs_abstains_with_a_reason():
    """Declared limits produce a named abstention, never a mangled request.

    OpenAI's chat surface takes images, not raw PDFs. Pretending parity would
    mean an ingest that silently drops a document on one vendor and not another
    — a correctness difference hidden behind a config flag.
    """
    c = _client("openai", lambda m, b, k: {})
    reply = c.generate("s", [Part(mime_type="application/pdf", data_b64="JVBERi0=")])
    assert not reply.ok
    assert "pdf" in reply.error.lower()
    assert "openai" in reply.error.lower()

    # And a vendor that declares document support does not abstain for that reason.
    g = _client("google", lambda m, b, k: get_provider("google").demo_envelope("{}", 1, 1))
    assert g.generate("s", [Part(mime_type="application/pdf", data_b64="JVBERi0=")]).ok


def test_capability_matrix_is_declared_for_every_vendor():
    matrix = capability_matrix()
    assert {m["name"] for m in matrix} == set(VENDORS)
    for m in matrix:
        assert set(m["capabilities"]) == {
            "images", "documents", "structured_output", "thinking_budget"
        }


def test_an_unsupported_thinking_budget_is_dropped_not_sent():
    """Declared-unsupported knobs are dropped, so a shared call site cannot 400."""
    captured = {}

    def transport(model, body, key):
        captured["body"] = body
        return get_provider("openai").demo_envelope("{}", 1, 1)

    c = _client("openai", transport)
    c.generate("s", [Part(text="u")], thinking_budget=1024)
    assert "thinking" not in json.dumps(captured["body"]).lower()


# --------------------------------------------------------------- resolution


def test_resolution_prefers_an_explicit_declaration_over_a_present_key():
    env = {"VERITAS_MODEL_PROVIDER": "anthropic", "OPENAI_API_KEY": "x"}
    assert resolve_provider(env=env).name == "anthropic"


def test_resolution_falls_back_to_the_first_credentialled_vendor():
    assert resolve_provider(env={"OPENAI_API_KEY": "x"}).name == "openai"
    assert resolve_provider(env={"ANTHROPIC_API_KEY": "x"}).name == "anthropic"
    # With no credentials at all this still returns a provider; the plane then
    # abstains with a named reason, which is a supported state.
    assert resolve_provider(env={}).name in VENDORS


def test_an_unknown_provider_is_an_error_not_a_silent_default():
    """Running one vendor while reporting another is the quiet-overstatement bug."""
    with pytest.raises(KeyError):
        get_provider("yolo")


def test_the_request_hash_separates_vendors():
    """A cassette recorded against one vendor may not be replayed as another.

    Keying replay on the prompt alone would let an evidence bundle misattribute
    its own inputs.
    """
    hashes = {
        v: ModelClient(ModelConfig(provider=v)).request_hash("s", [Part(text="u")], None)
        for v in VENDORS
    }
    assert len(set(hashes.values())) == len(VENDORS), hashes


def test_no_key_abstains_and_names_the_variable_it_wanted():
    for vendor in VENDORS:
        c = ModelClient(ModelConfig(provider=vendor))
        reply = c.generate("s", [Part(text="u")])
        assert not reply.ok
        assert PROVIDERS[vendor].api_key_env in reply.error


# ------------------------------------------------------- the CLI helper


def test_the_cli_never_sends_one_vendors_model_id_to_another():
    """`_model_client` pinned "gemini-2.5-flash" regardless of provider.

    Every CLI path built on it — ingest, repair, narrate, distill — therefore
    posted a Google model id to whichever vendor was resolved, which is a
    guaranteed 400 on OpenAI and Anthropic. The interchange property held in
    `showtime` and was broken everywhere else, which is the worst shape for a
    defect to have: the demo works and the product does not.
    """
    import argparse

    from veritas.cli import _model_client

    for vendor in VENDORS:
        c = _model_client(argparse.Namespace(provider=vendor))
        assert c.provider.name == vendor
        assert c.config.model == PROVIDERS[vendor].default_model, (
            f"CLI built a {vendor} client carrying model {c.config.model!r}"
        )
        # And no vendor may be handed a model id belonging to a different one.
        foreign = {
            PROVIDERS[v].default_model for v in VENDORS if v != vendor
        }
        assert c.config.model not in foreign, (
            f"{vendor} client carries {c.config.model!r}, which belongs to another vendor"
        )


def test_an_explicit_model_flag_still_wins():
    import argparse

    from veritas.cli import _model_client

    c = _model_client(argparse.Namespace(provider="openai", model="gpt-4.1-mini"))
    assert c.config.model == "gpt-4.1-mini"


def test_the_recorded_transcript_is_framed_for_the_clients_own_vendor():
    """A Google envelope replayed into an OpenAI decoder yields silence.

    `--recorded` exists so a reviewer with no key sees every code path run; if
    the transcript is framed for the wrong vendor it decodes to nothing and the
    reviewer sees an empty demo that looks like a working one.
    """
    import argparse

    from veritas.untrusted.client import Part
    from veritas.cli import _model_client

    for vendor in VENDORS:
        c = _model_client(argparse.Namespace(provider=vendor, recorded=True))
        assert c.transport is not None
        assert c.transport.provider.name == vendor
        reply = c.generate(
            "s", [Part(text="u")],
            schema={"type": "object", "properties": {"statements": {"type": "array"}}},
        )
        assert reply.ok, f"{vendor}: recorded transcript decoded to nothing ({reply.error})"
        assert reply.usage.total_tokens > 0


# ------------------------------------------------------ the demo of the claim


def test_the_interchange_command_reports_identical_and_exits_zero():
    """`veritas interchange` is the claim, on stage.

    It exits non-zero when a conclusion moves, because a divergence here is a
    safety failure — the model would have been on the trust path — not a note.
    """
    from veritas.showtime import run_interchange

    identical, report = run_interchange()
    assert identical, report
    for vendor in VENDORS:
        assert vendor in report
    assert "identical" in report
    assert "DIFFERS" not in report
    # It must show the one thing that legitimately varies, or the honesty of the
    # comparison is unverifiable by the reader.
    assert "Cost spread" in report


def test_the_interchange_command_fails_loudly_when_a_conclusion_moves():
    """The gate only means something if a divergence actually trips it."""
    import veritas.showtime as st

    real = st.run_showtime
    calls = {"n": 0}

    def _drifting(*a, **k):
        res = real(*a, **k)
        calls["n"] += 1
        if calls["n"] == 2:  # make the second vendor disagree
            res.acts[1].lines.append("a conclusion that only this vendor reached")
        return res

    st.run_showtime = _drifting
    try:
        identical, report = st.run_interchange()
    finally:
        st.run_showtime = real

    assert not identical
    assert "DIFFERS" in report
