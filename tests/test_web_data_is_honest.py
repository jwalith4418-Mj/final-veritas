"""The public page may not overstate the repository.

The headline numbers on a project's own site are the cheapest place to quietly
claim more than it has earned — which is the one defect class this system exists
to catch, so it is enforced here rather than trusted. These tests fail the build
if `web/` and reality disagree:

  * the exported theorem count equals the theorems actually documented, and each
    documented theorem is machine-checked by a named test;
  * `data.js` (what the browser loads) carries exactly the payload of
    `data.json` (what the exporter wrote), so the served page cannot go stale;
  * the page cites no CLI command that does not exist.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def _data_json() -> dict:
    return json.loads((WEB / "data.json").read_text(encoding="utf-8"))


def _data_js() -> dict:
    js = (WEB / "data.js").read_text(encoding="utf-8")
    m = re.search(r"window\.VERITAS_DATA\s*=\s*(\{.*\})\s*;?\s*$", js, re.S)
    assert m, "data.js must assign a JSON object to window.VERITAS_DATA"
    return json.loads(m.group(1))


def test_data_js_matches_data_json():
    """The browser loads data.js; the exporter's source of truth is data.json.

    If these drift, the site shows numbers no longer produced by the engine.
    """
    assert _data_js() == _data_json(), (
        "web/data.js and web/data.json disagree — rerun `python tools/export_web_data.py`, "
        "which writes both from one payload"
    )


def test_exported_theorem_count_matches_the_theorem_document():
    documented = re.findall(r"^## T(\d+)", (ROOT / "docs" / "THEOREMS.md").read_text(encoding="utf-8"), re.M)
    assert documented, "no theorems found in docs/THEOREMS.md"
    assert _data_json()["meta"]["theorems"] == len(documented)


def test_every_documented_theorem_is_machine_checked():
    """A theorem without a test is a claim, and claims are what this repo distrusts."""
    doc = (ROOT / "docs" / "THEOREMS.md").read_text(encoding="utf-8")
    suite = "\n".join(
        p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py")
    )
    for n in re.findall(r"^## T(\d+)", doc, re.M):
        # Each theorem names at least one test; the tests are named T<n>_ or theorem<n>_.
        assert re.search(rf"def test_[a-zA-Z0-9_]*(T{n}|theorem{n})[a-zA-Z0-9_]*\(", suite), (
            f"theorem T{n} is documented but no test pins it"
        )


def test_every_endpoint_the_page_calls_is_deployed():
    """A fetch with no handler is a 404 on the deployed site, and a 404 is where
    a fabricated fallback gets to speak instead of the engine.

    `/api/gate` and `/api/history` were reachable from `dev_server.py` and absent
    from `api/`, so the two panels that shipped to the public URL were the two
    that never called a solver.
    """
    html = (WEB / "index.html").read_text(encoding="utf-8")
    called = {m for m in re.findall(r"['\"](/api/[a-z_]+)", html)}
    deployed = {f"/api/{p.stem}" for p in (ROOT / "api").glob("*.py")}
    missing = called - deployed
    assert not missing, (
        f"web/index.html calls {sorted(missing)} but no handler exists in api/ — "
        f"these 404 in production; deployed: {sorted(deployed)}"
    )


def test_no_fetch_fallback_fabricates_a_verdict():
    """A failed request may report the failure. It may not report a result.

    The two `.catch` handlers on `/api/gate` and `/api/history` used to answer an
    unreachable server with 'OFFLINE GOVERNANCE EVALUATION … Trust boundary
    enforced' and two invented audit rows carrying invented `b3:` replay hashes
    at assurance A0. Nothing had been evaluated in either case. This is the one
    defect class the product exists to catch, so it is pinned rather than
    trusted to review.
    """
    html = (WEB / "index.html").read_text(encoding="utf-8")
    # Body of every .catch(...) handler, up to the closing of the fetch chain.
    for block in re.findall(r"\.catch\(function\s*\([^)]*\)\s*\{(.*?)\n\s{4}\}\)", html, re.S):
        low = block.lower()
        # A fallback may name a verdict only to say none was produced.
        for claim in ("policy allowed", "gate allowed", "trust boundary enforced",
                      "evaluated locally", "evaluated under"):
            assert claim not in low, (
                f"a fetch fallback claims {claim!r} after the request failed; "
                "an unreachable endpoint computed nothing and may report nothing"
            )
        # No fabricated content addresses or assurance badges in a failure path.
        assert not re.search(r"b3:[0-9a-f]{6,}", block), (
            "a fetch fallback fabricates a b3: content address; a hash that "
            "addresses no computed artifact is a forged provenance record"
        )
        assert not re.search(r"assurance\s*:\s*['\"]A[0-3]", block), (
            "a fetch fallback asserts an assurance class for an uncomputed result"
        )


def test_audit_records_default_to_the_weakest_reading():
    """`meet` takes the worst input, so an unlabelled record is the worst class.

    `add_record` defaulted `lattice_tier` to A0 and `verdict` to PASS, and
    `import_replay_bundle` did the same for a file supplied by a stranger — so
    omitting a field promoted the row to the highest assurance class.
    """
    from veritas.telemetry.search_history import SearchAuditIndex

    ix = SearchAuditIndex()
    rec = ix.add_record({"query": "x <= 3[kg]", "route": "/api/check"})
    assert rec.lattice_tier == "UNTRUSTED", "an unlabelled record must not default to a proved class"
    assert rec.verdict == "UNVERIFIABLE", "an unlabelled record must not default to PASS"

    imported = ix.import_replay_bundle({"audit_id": "a-1"})
    assert imported.lattice_tier == "UNTRUSTED", "an external bundle must not self-promote to A0"
    assert imported.verdict == "UNVERIFIABLE"


def test_replay_hashes_are_stable_across_processes():
    """A content address computed with builtin `hash()` is salted per process.

    Two people replaying the same record disagreed about its identity, which is
    the one property a content address may not have.
    """
    import subprocess
    import sys

    prog = (
        "from veritas.telemetry.search_history import SearchAuditIndex;"
        "print(SearchAuditIndex().add_record({'query':'x <= 3[kg]'}).replay_hash)"
    )
    runs = {
        subprocess.run(
            [sys.executable, "-c", prog], capture_output=True, text=True, cwd=ROOT, check=True
        ).stdout.strip()
        for _ in range(2)
    }
    assert len(runs) == 1, f"replay hash differs between processes: {runs}"
    assert runs.pop().startswith("b3:"), "replay hash must be a b3: content address"


def test_seeded_audit_rows_are_flagged_synthetic():
    """The explorer ships with illustrative rows. They may not pass for records.

    The repository's stated policy for the synthetic numbers in `selftest` is to
    label them at every surface that shows them; an audit trail that cannot
    separate a demonstration from a decision is not an audit trail.
    """
    from veritas.telemetry.search_history import SearchAuditIndex

    seeded = SearchAuditIndex()._records
    assert seeded, "no seeded rows to check"
    assert all(r.synthetic for r in seeded), (
        "a seeded illustrative row is not flagged synthetic and will render as a real decision"
    )

    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert "synthetic" in html.lower(), (
        "the page renders audit rows without ever consulting the synthetic flag"
    )


def test_site_cites_only_real_cli_commands():
    """Every `veritas <cmd>` shown on the page must be a real subcommand."""
    cli_src = (ROOT / "src" / "veritas" / "cli.py").read_text(encoding="utf-8")
    real = set(re.findall(r"add_parser\(\s*[\"']([a-z-]+)", cli_src))
    assert real, "could not enumerate CLI subcommands"

    html = (WEB / "index.html").read_text(encoding="utf-8")
    cited = set(re.findall(r"veritas\s+([a-z-]+)", html))
    # Words that follow "veritas" but are prose/flags, not subcommands.
    cited -= {"data", "is", "the", "core", "demo-", "and", "package"}
    unknown = {c for c in cited if c not in real}
    assert not unknown, f"web/index.html cites non-existent CLI command(s): {sorted(unknown)}"


def test_the_test_suite_does_not_silently_skip():
    """A skipped test reads exactly like a passing one in a summary line.

    The 38 canonical-encoding skips were invisible for exactly this reason: the
    cross-check that validates our encoder against an *independent* CBOR
    implementation was not running, and nothing said so louder than a dot. The
    `dev` extra now pulls cbor2 so the default developer install cannot hide it;
    this test fails if that regresses.
    """
    import importlib.util

    assert importlib.util.find_spec("cbor2") is not None, (
        "cbor2 is missing, so the canonical-encoding cross-check will skip and "
        "an unvalidated claim will wear a green tick — install with '.[dev]'"
    )


# ---------------------------------------------------------------------------
# One route table, two servers
# ---------------------------------------------------------------------------


def test_every_declared_route_has_a_deployed_handler():
    """`ROUTES` is the contract; `api/*.py` must satisfy it exactly.

    Both directions matter. A route with no file 404s in production; a file with
    no route is an endpoint nobody declared, which is how a surface grows
    without anyone deciding it should.
    """
    from veritas.api.serverless import ROUTES

    declared = {p.removeprefix("/api/") for p in ROUTES}
    deployed = {p.stem for p in (ROOT / "api").glob("*.py")}
    assert declared == deployed, (
        f"route table and api/ disagree — missing files: {sorted(declared - deployed)}; "
        f"undeclared files: {sorted(deployed - declared)}"
    )


def test_every_http_surface_serves_the_whole_route_table():
    """Four servers, one contract.

    `ROUTES` is served by the Vercel shims, by `dev_server.py`, by the FastAPI
    app and by the Cloud Run handler. Three of them had drifted: `/api/gate`
    was missing from all three, `/api/history` and `/api/telemetry` from Cloud
    Run — so the governance panel was dead on two deployment targets while
    working locally. A surface that answers a different set of routes from the
    others is a deployment target where the product silently loses a feature.
    """
    import re

    from veritas.api import cloudrun
    from veritas.api.serverless import ROUTES

    declared = set(ROUTES)

    fastapi_routes = set(
        re.findall(
            r'@app\.\w+\(\s*"(/api/[a-z_]+)"',
            (ROOT / "src" / "veritas" / "api" / "server.py").read_text(encoding="utf-8"),
        )
    )
    assert declared <= fastapi_routes, (
        f"FastAPI surface is missing {sorted(declared - fastapi_routes)}"
    )

    # Cloud Run must not keep a second table; it imports the first.
    assert cloudrun.ROUTES is ROUTES, (
        "cloudrun.py defines its own ROUTES; a second routing table is not a "
        "second implementation, it is a second thing to forget"
    )


def test_the_dev_server_serves_no_undeclared_route():
    """Anything `dev_server.py` answers is deployed, or listed as dev-only.

    This is the gate on the specific bug that shipped: `/api/gate` and
    `/api/history` were reachable locally, absent from `api/`, and therefore
    served their fabricated frontend fallbacks to anyone visiting the real URL.
    A local-only route is now a line in `DEV_ONLY_ROUTES` with a reason, or a
    failing build.
    """
    import re

    import dev_server
    from veritas.api.serverless import ROUTES

    src = (ROOT / "dev_server.py").read_text(encoding="utf-8")
    # Every literal route string the handler compares against.
    served = set(re.findall(r'path (?:==|\.startswith\()\s*"(/api/[a-z/_-]*)"', src))
    served |= set(re.findall(r'path in \("(/api/[a-z/_-]*)"', src))

    unexplained = served - set(ROUTES) - set(dev_server.DEV_ONLY_ROUTES)
    assert not unexplained, (
        f"dev_server serves {sorted(unexplained)} which is neither in the deployed "
        f"route table nor declared in DEV_ONLY_ROUTES with a reason"
    )
    # And every dev-only declaration must carry a non-empty justification.
    for path, reason in dev_server.DEV_ONLY_ROUTES.items():
        assert reason.strip(), f"{path} is declared dev-only with no reason"


def test_a_request_body_is_capped_before_allocation():
    """A declared content-length is an unauthenticated claim, not a promise."""
    from veritas.api.serverless import MAX_BODY_BYTES, make_handler

    assert 0 < MAX_BODY_BYTES <= 1024 * 1024

    handler_cls = make_handler(lambda b: {"ok": True}, method="POST")
    reads: list = []

    class _Fake(handler_cls):  # type: ignore[misc,valid-type]
        def __init__(self):  # noqa: D107 - bypass BaseHTTPRequestHandler socket setup
            self.headers = {"content-length": str(MAX_BODY_BYTES + 1)}
            self.sent = []

        class _RFile:
            @staticmethod
            def read(n):
                reads.append(n)
                return b"{}"

        rfile = _RFile()

        def _send(self, status, payload):
            self.sent.append((status, payload))

    f = _Fake()
    f._dispatch()
    assert f.sent and f.sent[0][0] == 413, f"oversized body was not refused: {f.sent}"
    assert not reads, "the handler read from the socket before rejecting the declared size"


def test_the_measured_payload_travels_with_the_package():
    """`showtime`'s evidence must survive being pip-installed.

    It was read from `Path(__file__).parents[2] / "web" / "data.json"` — the repo
    root in a source checkout, and site-packages in every serverless deployment.
    On Vercel the scoreboard therefore rendered empty: the EVIDENCE, MOAT, DEPTH
    and COST block silently vanished from the one surface a judge visits, and
    nothing failed to say so.
    """
    import json as _json

    pkg = ROOT / "src" / "veritas" / "measured.json"
    assert pkg.exists(), "run `python tools/export_web_data.py`; the package copy is missing"
    assert _json.loads(pkg.read_text(encoding="utf-8")) == _data_json(), (
        "the packaged copy and web/data.json disagree — both are written from one "
        "payload by the exporter, so a difference means one was edited by hand"
    )


def test_showtime_finds_its_evidence_without_a_repo_root():
    """Simulate site-packages: the package alone, with no repository above it."""
    import shutil
    import subprocess
    import sys
    import tempfile

    tmp = tempfile.mkdtemp()
    try:
        shutil.copytree(ROOT / "src" / "veritas", Path(tmp) / "veritas")
        r = subprocess.run(
            [sys.executable, "-c",
             f"import sys; sys.path.insert(0, r'{tmp}')\n"
             "from veritas.showtime import _measured\n"
             "m = _measured()\n"
             "assert m, 'evidence scoreboard was empty in an installed layout'\n"
             "print(m['tests'])"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert r.returncode == 0, f"installed-layout import failed: {r.stderr[-400:]}"
        assert r.stdout.strip().isdigit()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_the_package_manifest_ships_the_measured_payload():
    """A data file the code needs must be declared, or the wheel drops it."""
    toml = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "measured.json" in toml, (
        "src/veritas/measured.json is read at runtime but not listed in "
        "[tool.setuptools.package-data]; an installed wheel will not contain it"
    )
