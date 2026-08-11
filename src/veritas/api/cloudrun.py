"""Cloud Run entrypoint: the static site and the API from one stdlib process.

Deliberately not FastAPI. The deterministic plane has no third-party dependencies,
and the deployment should not be the thing that introduces the first one: a
stdlib server keeps the container small, the cold start short, and the supply
chain of a *verification* tool exactly as short as its own argument requires.
`veritas serve` still runs the FastAPI app for local development where reload and
OpenAPI docs are worth a dependency; this is what production runs.

Cloud Run contract: listen on $PORT (default 8080) on 0.0.0.0, and start fast.
"""

from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ..checkers.l2_smt import SoundnessIncident
from ..lattice import ConservativityViolation
from .serverless import ApiError

#: Repository web/ directory, resolved relative to the installed package so the
#: server works from any working directory (Cloud Run does not guarantee one).
WEB_ROOT = Path(os.environ.get("VERITAS_WEB_ROOT", "")) if os.environ.get("VERITAS_WEB_ROOT") else None

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".md": "text/markdown; charset=utf-8",
}

_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "content-type",
}

# Routes and the body cap come from `serverless.py`, which is the single
# declaration of this service's HTTP surface. This module used to keep its own
# copy of both and had silently fallen three endpoints behind — `/api/gate`,
# `/api/history` and `/api/telemetry` all 404'd on Cloud Run while working
# everywhere else. A second routing table is not a second implementation, it is
# a second thing to forget.
from .serverless import MAX_BODY_BYTES, ROUTES


def _web_root() -> Path:
    if WEB_ROOT and WEB_ROOT.is_dir():
        return WEB_ROOT
    # Installed layout: <root>/src/veritas/api/cloudrun.py -> <root>/web
    candidate = Path(__file__).resolve().parents[3] / "web"
    return candidate if candidate.is_dir() else Path(".")


class Handler(BaseHTTPRequestHandler):
    server_version = "veritas"
    protocol_version = "HTTP/1.1"

    # -- helpers -----------------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("content-type", content_type)
        self.send_header("content-length", str(len(body)))
        self.send_header("x-content-type-options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, json.dumps(payload).encode(), "application/json")

    def _dispatch(self, method: str) -> bool:
        route = ROUTES.get(self.path.split("?", 1)[0])
        if route is None:
            return False
        fn, want = route
        if method != want:
            self._json(405, {"error": f"method not allowed; use {want}"})
            return True
        try:
            if want == "POST":
                length = int(self.headers.get("content-length") or 0)
                if length > MAX_BODY_BYTES:
                    self._json(413, {"error": "request body too large"})
                    return True
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    body = json.loads(raw or b"{}")
                except json.JSONDecodeError as e:
                    raise ApiError(400, f"invalid JSON body: {e}") from None
                if not isinstance(body, dict):
                    raise ApiError(400, "request body must be a JSON object") from None
            else:
                body = {}
            self._json(200, fn(body))
        except ApiError as e:
            self._json(e.status, {"error": e.message})
        except (ConservativityViolation, SoundnessIncident):
            # The two exceptions this system exists to surface. Failing loudly is
            # the honest response; a tidy 500 would hide a soundness report.
            raise
        except Exception:
            self._json(500, {"error": "internal error"})
        return True

    def _serve_static(self) -> None:
        root = _web_root()
        rel = "index.html" if self.path in ("/", "") else self.path.lstrip("/").split("?", 1)[0]
        target = (root / rel).resolve()
        try:
            target.relative_to(root.resolve())  # no traversal outside web/
        except ValueError:
            self._send(403, b"forbidden", "text/plain; charset=utf-8")
            return
        if not target.is_file():
            self._send(404, b"not found", "text/plain; charset=utf-8")
            return
        self._send(200, target.read_bytes(), _CONTENT_TYPES.get(target.suffix, "application/octet-stream"))

    # -- verbs -------------------------------------------------------------
    def do_GET(self) -> None:
        if not self._dispatch("GET"):
            self._serve_static()

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_POST(self) -> None:
        if not self._dispatch("POST"):
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def log_message(self, fmt: str, *args) -> None:
        # One structured line per request; Cloud Logging parses JSON on stdout.
        print(json.dumps({"severity": "INFO", "message": fmt % args, "path": self.path}), flush=True)


def main() -> int:
    port = int(os.environ.get("PORT", "8080"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(json.dumps({"severity": "INFO", "message": f"veritas listening on {port}"}), flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
