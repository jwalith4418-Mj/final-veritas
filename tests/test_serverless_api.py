"""The live-demo endpoints are the CLI over HTTP — same engine, same invariant.

These tests exercise the framework-agnostic functions directly, then drive one
handler through a real localhost socket to prove the Vercel Python contract
(a `handler` BaseHTTPRequestHandler with do_GET/do_POST) actually serves.
"""

from __future__ import annotations

import json
import threading
import urllib.request
from http.server import HTTPServer

import pytest

from veritas.api.serverless import (
    ApiError,
    check,
    compile_statement,
    health,
    make_handler,
    run_ci,
)


def test_health_reports_invariant_and_no_model_verdict():
    h = health()
    assert h["ok"] is True
    assert h["verdict_from_model"] is False
    assert h["invariant"] == "Trust is conserved."
    assert len(h["formalizers"]["deterministic"]) == 3


def test_check_certifies_a_proposition():
    d = check("x <= 3[kg]")
    assert "reading" in d and d["reading"]
    assert d["judgment_id"].startswith("b3:")


def test_check_rejects_empty_and_garbage():
    with pytest.raises(ApiError) as e:
        check("")
    assert e.value.status == 400
    with pytest.raises(ApiError) as e:
        check("this is not CEL-V @@")
    assert e.value.status == 400


def test_ci_finds_the_contradiction():
    doc = (
        "The dry mass of Bus_1 shall be at least 180 kg.\n"
        "The dry mass of Bus_1 shall not exceed 150 kg.\n"
    )
    out = run_ci(doc)
    assert "sarif" in out and "report" in out
    # SARIF is a JSON-serialisable dict carrying at least one result.
    assert out["sarif"]["runs"][0]["results"]
    assert "CONTRADICTION" in out["report"]


def test_compile_output_is_untrusted_by_construction():
    out = compile_statement("The dry mass shall not exceed 150 kg.")
    assert out["assurance_ceiling"] == "UNTRUSTED"
    assert "No verdict is implied" in out["note"]
    assert isinstance(out["candidates"], list)


def test_handler_serves_over_a_real_socket():
    Handler = make_handler(lambda body: check(body.get("expr", "")), method="POST")
    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/check",
            data=json.dumps({"expr": "x <= 3[kg]"}).encode(),
            headers={"content-type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
            payload = json.loads(r.read().decode())
        assert payload["judgment_id"].startswith("b3:")

        # A bad body returns a JSON 400, never a stack trace.
        bad = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/check",
            data=b"not json",
            headers={"content-type": "application/json"},
        )
        try:
            urllib.request.urlopen(bad, timeout=5)
            assert False, "expected HTTP 400"
        except urllib.error.HTTPError as e:
            assert e.code == 400
            assert "error" in json.loads(e.read().decode())
    finally:
        server.shutdown()
