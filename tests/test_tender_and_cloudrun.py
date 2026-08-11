"""The tender retarget, the Gemini member, and the Cloud Run surface.

The tender profile is the same engine pointed at procurement instead of
spacecraft, so these tests check the property that makes the retarget honest: an
obligation the bidder never discharged is *generated from the clause*, not
recognised in the response — which is why it survives a reviewer who read the
document and saw the annexure attached.
"""

from __future__ import annotations

import json


from veritas.celv.dimensions import CURRENCY_INR, UNIT_REGISTRY
from veritas.compile import GeminiFormalizer, resolve_unit
from veritas.compile.plane import Candidate
from veritas.profiles import PROFILES, TENDER_SCHEMAS


# ---------------------------------------------------------------- Gemini member


def test_gemini_member_abstains_without_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    c = GeminiFormalizer().formalize("The dry mass shall not exceed 150 kg.", {})
    assert isinstance(c, Candidate) and not c.ok
    assert "GEMINI_API_KEY" in c.error


def test_gemini_member_is_a_distinct_vendor():
    """Heterogeneity is the whole point: a third lab, not a third prompt."""
    assert GeminiFormalizer().vendor == "google"


def test_gemini_member_parses_a_valid_reply():
    reply = json.dumps({"proposition": "Bus.dry_mass <= 150[kg]", "symbol": "Bus.dry_mass", "unit": "kg"})
    f = GeminiFormalizer(post=lambda s, u, m, k: reply)
    c = f.formalize("The dry mass shall not exceed 150 kg.", {})
    assert c.ok and "dry_mass" in str(c.proposition)


def test_gemini_member_contains_a_broken_transport():
    def boom(*_a, **_k):
        raise RuntimeError("quota exceeded")

    c = GeminiFormalizer(post=boom).formalize("anything", {})
    assert not c.ok and "abstained" in c.error


# ---------------------------------------------------------------- currency units


def test_currency_units_resolve_from_indian_surface_forms():
    for surface in ("INR", "rs", "rupees", "₹"):
        assert resolve_unit(surface) == "INR"


def test_counts_are_dimensionless():
    for surface in ("count", "years", "annexures"):
        assert resolve_unit(surface) == "1"


def test_currencies_are_mutually_incommensurable():
    """An exchange rate is an observation, not a definition — so no factor exists.

    A single shared "money" dimension would be the bug: neither INR nor USD has a
    meaningful SI factor, so both would sit at 1 and the registry would quietly
    assert that one rupee is one dollar. Each currency is therefore its own base
    dimension, and comparing them is incommensurable exactly as metres-to-seconds
    is. A rate may only enter as a stated, dated, attributable claim.
    """
    inr, usd, eur = UNIT_REGISTRY["INR"], UNIT_REGISTRY["USD"], UNIT_REGISTRY["EUR"]
    assert inr.dimension != usd.dimension != eur.dimension
    assert inr.dimension != eur.dimension
    assert inr.dimension == CURRENCY_INR


def test_no_currency_shares_a_dimension_with_a_physical_quantity():
    """Rupees are not kilograms, and the type system must know it."""
    from veritas.celv.dimensions import LENGTH, MASS, TIME

    for sym in ("INR", "USD", "EUR"):
        d = UNIT_REGISTRY[sym].dimension
        assert d not in (MASS, LENGTH, TIME)


def test_currency_units_carry_no_conversion_factor_between_them():
    """Belt and braces: even if dimensions were relaxed, no factor was declared."""
    factors = {s: UNIT_REGISTRY[s].factor for s in ("INR", "USD", "EUR")}
    assert set(factors.values()) == {1}, (
        "all currencies sit at factor 1, which is only safe because their "
        "dimensions differ — if they ever share a dimension this is a 1:1 rate"
    )


# ---------------------------------------------------------------- tender profile


def test_tender_profile_is_registered():
    assert "tender" in PROFILES
    schemas, honesty = PROFILES["tender"]
    assert len(schemas) == len(TENDER_SCHEMAS) == 7
    assert "not legal advice" in honesty


def test_every_tender_schema_has_a_rationale():
    """A schema without a stated reason is a rule nobody can argue with — and
    profiles are explicitly the unit of dispute (§9)."""
    for s in TENDER_SCHEMAS:
        assert s.rationale.strip(), f"{s.schema_id} has no rationale"
        assert len(s.rationale) > 80, f"{s.schema_id} rationale is too thin to argue with"


def test_tender_schema_ids_are_unique_and_namespaced():
    ids = [s.schema_id for s in TENDER_SCHEMAS]
    assert len(ids) == len(set(ids))
    assert all(i.startswith("tender.") for i in ids)


def test_tender_profile_fires_on_an_undischarged_bid():
    """The headline behaviour: a bid that looks complete is not.

    The example states every required figure and every supplied figure, and
    discharges none of the obligations that compare them. A human reads it as
    complete; the profile reports what was never checked.
    """
    from pathlib import Path

    from veritas.adapters import ci as ci_mod
    from veritas.compile import NVersionCompiler, default_fleet
    from veritas.engine import Engine

    doc = (Path(__file__).resolve().parents[1] / "examples" / "tender_bid.md").read_text()
    r = ci_mod.run(doc, Engine(), NVersionCompiler(default_fleet()), schemas=TENDER_SCHEMAS, file="tender_bid.md")
    m = r.attach_metrics()

    assert m["missing_obligations"] >= 5, "the undischarged bid must raise obligations"
    assert m["coverage"] > 0.8, "the tender vocabulary must be readable by the fleet"
    # And the findings name the clause, not just a symbol.
    assert "tender." in r.report()


def test_tender_and_space_profiles_are_independent():
    space, _ = PROFILES["space"]
    tender, _ = PROFILES["tender"]
    assert not ({s.schema_id for s in space} & {s.schema_id for s in tender})


# ---------------------------------------------------------------- Cloud Run


def test_cloudrun_routes_cover_the_documented_api():
    """Cloud Run serves the shared route table, not a copy of it.

    This test used to pin an explicit six-route set, and Cloud Run had drifted
    three routes behind the other surfaces — so the assertion was *enforcing*
    the drift rather than catching it. A hardcoded expected set turns a
    divergence test into a snapshot of whatever was true when it was written.
    """
    from veritas.api.cloudrun import ROUTES
    from veritas.api.serverless import ROUTES as CANON

    assert ROUTES is CANON, "cloudrun must serve the shared table, not its own"
    assert ROUTES["/api/health"][1] == "GET"
    assert ROUTES["/api/showtime"][1] == "GET"
    assert all(
        ROUTES[p][1] == "POST"
        for p in ("/api/check", "/api/ci", "/api/compile", "/api/ingest", "/api/gate")
    )


def test_cloudrun_serves_and_blocks_traversal(tmp_path, monkeypatch):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    from veritas.api import cloudrun

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<h1>ok</h1>")
    (tmp_path / "secret.txt").write_text("must not be served")
    monkeypatch.setattr(cloudrun, "WEB_ROOT", web)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), cloudrun.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
            assert r.status == 200 and b"ok" in r.read()
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
            assert json.loads(r.read())["ok"] is True
        # Escaping the web root must not serve a file outside it.
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/../secret.txt", timeout=5)
            assert False, "traversal should not succeed"
        except urllib.error.HTTPError as e:
            assert e.code in (403, 404)
    finally:
        srv.shutdown()


def test_cloudrun_rejects_oversized_bodies():
    from veritas.api.cloudrun import MAX_BODY_BYTES

    assert MAX_BODY_BYTES <= 5_000_000, "a document is not a denial-of-service"
