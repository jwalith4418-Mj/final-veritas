"""VERITAS Unified Local Development & Production Server Bridge.

Serves static frontend assets from `web/` and dispatches `/api/*` endpoints
using the deterministic veritas verification engine and serverless handlers.

Usage:
    python dev_server.py [--port 8000] [--host 0.0.0.0]
"""

from __future__ import annotations

import argparse
import datetime
import json
import mimetypes
import os
import sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
from socketserver import ThreadingMixIn
from typing import Any, Callable, Dict, List, Tuple

# Ensure package root is in sys.path
REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_DIR = os.path.join(REPO_ROOT, "src")
WEB_DIR = os.path.join(REPO_ROOT, "web")

if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from veritas.api.serverless import ROUTES, ApiError
from veritas.engine import Engine

from urllib.parse import parse_qs, urlparse

from veritas.telemetry import global_search_audit_index

_CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "content-type, authorization",
}

_engine_instance = Engine()

#: Routes this server serves that the deployed surface does not, each with the
#: reason. The parity test treats anything here as a deliberate superset and
#: everything else as drift — which is what `/api/gate` and `/api/history` were
#: when they worked locally and 404'd in production.
DEV_ONLY_ROUTES = {
    "/api/history": "query-string filters; the deployed route takes a body only",
    "/api/history/add": "writes to a process-local index; a serverless instance is ephemeral",
    "/api/history/export": "streams a file download, not JSON",
    "/api/history/replay/": "path parameter; not expressible as one file-per-route handler",
    "/api/history/replay/load": "writes to a process-local index",
    "/api/telemetry/snapshot": "alias of /api/telemetry, kept for the local console",
    "/api/telemetry/metrics": "sub-resource of /api/telemetry",
    "/api/telemetry/solver-ticker": "sub-resource of /api/telemetry",
    "/api/telemetry/certificates": "sub-resource of /api/telemetry",
    "/api/telemetry/simulate-tick": "generates synthetic demo data; deliberately not public",
}


def _audit_row(path: str, body: dict, result: dict, ts: str) -> dict:
    """Derive an audit row from what actually happened.

    Every field here reads the result rather than asserting one. The previous
    per-route rows defaulted a missing assurance to `A0 (Proved)` and built
    "replay hashes" out of the wall clock; both are the same defect, which is a
    record claiming evidence it does not have.
    """
    verdict, tier, replay, category, query = "UNVERIFIABLE", "UNTRUSTED", "", "General", ""

    if path == "/api/check":
        query = body.get("expr", "")
        verdict = (result.get("verdict") or {}).get("verdict") or "UNVERIFIABLE"
        tier = result.get("assurance") or "UNTRUSTED"
        replay = result.get("judgment_id", "")
        category = "Proposition"
    elif path == "/api/ci":
        text = body.get("text", "")
        m = result.get("metrics") or {}
        query = text.split("\n")[0][:60] + ("..." if len(text) > 60 else "")
        verdict = "CONTRADICTION" if m.get("contradictions", 0) else (
            "FAIL" if m.get("fail", 0) else "PASS"
        )
        # A0 only if the run actually certified something.
        tier = "A0 (Proved)" if m.get("certificates", 0) else "UNTRUSTED"
        category = "CI Document"
    elif path == "/api/compile":
        query = body.get("statement", "")
        verdict = "UNTRUSTED"
        tier = result.get("assurance_ceiling", "UNTRUSTED")
        category = "N-Version Fleet"
    elif path == "/api/gate":
        pol = str(body.get("policy", "default")).upper()
        query = f"Policy gate ({pol}): {result.get('preconditions_checked', 0)} precondition(s)"
        verdict = "ALLOW" if result.get("allowed") else "REFUSE"
        # A vacuous pass proved nothing, so it is not A0.
        tier = "UNTRUSTED" if result.get("vacuous", True) else "A0 (Proved)"
        replay = result.get("merkle_root", "")
        category = "Governance"
    elif path == "/api/ingest":
        query = body.get("filename", "pasted.md")
        verdict = "UNTRUSTED"
        category = "Ingest"

    row = {
        "timestamp": ts, "route": path, "query": query, "verdict": verdict,
        "lattice_tier": tier, "category": category, "proof_payload": result,
    }
    # An absent hash stays absent: `add_record` derives a stable content address
    # rather than letting a timestamp impersonate one.
    if replay:
        row["replay_hash"] = replay
    return row


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    """Threaded HTTP server for concurrent requests."""
    daemon_threads = True


class VeritasBridgeHandler(SimpleHTTPRequestHandler):
    """HTTP Handler bridging static web frontend and Python serverless API functions."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def _send_cors_headers(self) -> None:
        for k, v in _CORS_HEADERS.items():
            self.send_header(k, v)

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_file_download(self, status: int, content: str, filename: str, content_type: str) -> None:
        body = content.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self) -> None:
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        params = parse_qs(parsed_url.query)

        # `/api/history` keeps a richer local implementation than the shared
        # route: it takes query-string filters that Vercel's body-only handler
        # cannot receive. Declared in DEV_ONLY_ROUTES with that reason so the
        # parity test treats it as a deliberate superset, not a drift.
        if path == "/api/history":
            q = params.get("query", [""])[0]
            cat = params.get("category", ["ALL"])[0]
            t = params.get("tier", ["ALL"])[0]
            verd = params.get("verdict", ["ALL"])[0]
            lim = int(params.get("limit", ["100"])[0])
            off = int(params.get("offset", ["0"])[0])
            res = global_search_audit_index.filter_records(
                query=q, category=cat, tier=t, verdict=verd, limit=lim, offset=off
            )
            # Add legacy list key for backwards compatibility
            res["history"] = res["records"]
            self._send_json(200, res)
        elif path in ROUTES and ROUTES[path][1] == "GET":
            # One table, two servers. See `serverless.ROUTES`.
            self._send_json(200, ROUTES[path][0]({}))
        elif path.startswith("/api/history/replay/"):
            audit_id = path.split("/api/history/replay/")[-1]
            bundle = global_search_audit_index.get_replay_bundle(audit_id)
            if bundle:
                self._send_json(200, bundle)
            else:
                self._send_json(404, {"error": f"Replay bundle for audit ID '{audit_id}' not found"})
        elif path == "/api/history/export":
            fmt = params.get("format", ["json"])[0].lower()
            q = params.get("query", [""])[0]
            cat = params.get("category", ["ALL"])[0]
            t = params.get("tier", ["ALL"])[0]
            verd = params.get("verdict", ["ALL"])[0]
            res = global_search_audit_index.filter_records(query=q, category=cat, tier=t, verdict=verd, limit=1000)
            recs = [r for r in global_search_audit_index._records if r.id in {x["id"] for x in res["records"]}]

            if fmt == "csv":
                csv_data = global_search_audit_index.export_csv(recs)
                self._send_file_download(200, csv_data, "veritas_search_history_audit.csv", "text/csv")
            else:
                json_data = global_search_audit_index.export_json(recs)
                self._send_file_download(200, json_data, "veritas_search_history_audit.json", "application/json")
        elif path == "/api/telemetry/snapshot":
            from veritas.api.telemetry import get_telemetry_snapshot
            self._send_json(200, get_telemetry_snapshot())
        elif path == "/api/telemetry/metrics":
            from veritas.api.telemetry import get_metrics
            self._send_json(200, get_metrics())
        elif path == "/api/telemetry/solver-ticker":
            from veritas.api.telemetry import get_solver_ticker
            self._send_json(200, get_solver_ticker())
        elif path == "/api/telemetry/certificates":
            from veritas.api.telemetry import get_certificate_feed
            self._send_json(200, get_certificate_feed())
        elif path.startswith("/api/"):
            self._send_json(404, {"error": f"Unknown GET API route: {path}"})
        else:
            # Fallback to static file server from WEB_DIR
            super().do_GET()

    def do_POST(self) -> None:
        path = self.path.split("?")[0]
        if not path.startswith("/api/"):
            self._send_json(404, {"error": "POST requests only supported on /api/* endpoints"})
            return

        try:
            length = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except json.JSONDecodeError as e:
                raise ApiError(400, f"Invalid JSON body: {e}") from None

            if not isinstance(body, dict):
                raise ApiError(400, "Request body must be a JSON object")

            ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            if path in ROUTES and ROUTES[path][1] == "POST":
                # One table, two servers (`serverless.ROUTES`). The four branches
                # this replaces each re-called the same shared function and then
                # attached a hand-written audit row — which is where three
                # fabrications lived: a `"b3:ci" + timestamp` "content address",
                # a hardcoded `A0 (Proved)` for any CI run, and an `A0` default
                # for a check that reported something weaker.
                result = ROUTES[path][0](body)
                global_search_audit_index.add_record(_audit_row(path, body, result, ts))
            elif path == "/api/history/add":
                rec = global_search_audit_index.add_record(body)
                result = {"ok": True, "record": rec.as_dict()}
            elif path == "/api/history/replay/load":
                rec = global_search_audit_index.import_replay_bundle(body)
                result = {"ok": True, "record": rec.as_dict(), "message": "Replay bundle imported successfully"}
            elif path == "/api/ingest":
                result = ingest(body.get("document", ""), body.get("filename", "pasted.md"))
            elif path == "/api/telemetry/simulate-tick":
                from veritas.api.telemetry import generate_simulated_tick
                result = generate_simulated_tick()
            else:
                raise ApiError(404, f"Unknown POST API route: {path}")

            self._send_json(200, result)
        except ApiError as e:
            self._send_json(e.status, {"error": e.message})
        except Exception as e:
            self._send_json(500, {"error": f"Internal server error: {str(e)}"})

    def log_message(self, format: str, *args: Any) -> None:
        sys.stdout.write(f"[{self.log_date_time_string()}] {format % args}\n")
        sys.stdout.flush()


def run_server(host: str = "0.0.0.0", port: int = 8000) -> None:
    server_address = (host, port)
    httpd = ThreadedHTTPServer(server_address, VeritasBridgeHandler)
    display_host = "localhost" if host == "0.0.0.0" else host
    print("\n========================================================")
    print(" VERITAS — Unified Development & Server Bridge Active")
    print("========================================================")
    print(f" Web Frontend UI : http://{display_host}:{port}/")
    print(f" API Health      : http://{display_host}:{port}/api/health")
    print(f" API History     : http://{display_host}:{port}/api/history")
    print(f" API Gate        : http://{display_host}:{port}/api/gate    [POST]")
    print(f" API Check       : http://{display_host}:{port}/api/check   [POST]")
    print(f" API CI          : http://{display_host}:{port}/api/ci      [POST]")
    print("--------------------------------------------------------")
    print(" Press Ctrl+C to stop the server.\n")

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down VERITAS bridge server.")
        httpd.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="VERITAS Local Server Bridge")
    parser.add_argument("--host", default="0.0.0.0", help="Host address to bind to (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    args = parser.parse_args()
    run_server(host=args.host, port=args.port)
