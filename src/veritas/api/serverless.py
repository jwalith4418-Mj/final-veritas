"""Framework-agnostic request handlers for the live demo (Vercel Python).

The deterministic plane has no dependencies, so the live demo needs none either:
these are plain functions over `Engine`/`NVersionCompiler`, plus a
`BaseHTTPRequestHandler` factory so each `api/*.py` on Vercel is ~3 lines. Every
endpoint here has an identical offline path — `veritas check`, and `veritas ci`,
which drives the same compile plane — so the service is a convenience, never a
source of trust.

The invariant survives the network boundary: `compile_statement` returns
candidate readings that are UNTRUSTED by construction, and *no endpoint emits a
verdict from a model*. The `/api/compile` surface exists precisely to show that —
an LLM proposes a formalisation, and the deterministic core is what adjudicates.
"""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler
from typing import Any, Callable, Dict, List, Sequence

from ..adapters import ci as ci_mod
from ..celv import ParseError, parse_prop
from ..checkers.l2_smt import SoundnessIncident
from ..compile import NVersionCompiler, available_llm_formalizers, default_fleet, fleet_with_llms
from ..engine import Engine
from ..gate import ADVISORY, DEFAULT, STRICT, JudgmentGate
from ..judgment.model import Judgment, Kind
from ..lattice import ConservativityViolation

#: Never a literal. A hand-typed version here is how "V5" outlived V6 in
#: `data.js` and `pyproject.toml` simultaneously.
from .. import __version__ as VERSION

# One engine/compiler per warm function instance. Deterministic and content-
# addressed, so sharing across requests is safe and the cache is a feature.
# The hosted demo opts in: `/api/telemetry` is a demo surface and this engine
# serves it. `veritas ci` — the path that runs in a customer's pull request —
# uses the default (off) and does not pay for it.
_engine = Engine(telemetry=True)
_compiler = NVersionCompiler(fleet_with_llms())

#: Hard cap on a request body, enforced before allocation. Comfortably above the
#: 40 kB `/api/ingest` document limit so the endpoint's own error is what a
#: legitimate oversized document sees.
MAX_BODY_BYTES = 256 * 1024


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# --------------------------------------------------------------------------
# Endpoints (pure over inputs; no framework types)
# --------------------------------------------------------------------------


def health() -> Dict[str, Any]:
    llm = [f.vendor for f in available_llm_formalizers()]
    return {
        "ok": True,
        "version": VERSION,
        "invariant": "Trust is conserved.",
        "verdict_from_model": False,
        "formalizers": {
            "deterministic": [f.id for f in default_fleet()],
            "llm_members_live": llm,
            "note": (
                "LLM members are UNTRUSTED peers; they translate, they never judge. "
                "With no API keys the deterministic trio still runs at full N."
            ),
        },
    }


def check(expr: str) -> Dict[str, Any]:
    """Certify one CEL-V proposition — the `veritas check` path, live."""
    if not isinstance(expr, str) or not expr.strip():
        raise ApiError(400, "field 'expr' must be a non-empty CEL-V proposition") from None
    try:
        p = parse_prop(expr)
    except ParseError as e:
        raise ApiError(400, f"CEL-V parse error: {e}") from None
    cert = _engine.certify(Judgment(kind=Kind.CONSISTENCY, proposition=p))
    d = cert.as_dict()
    d["reading"] = cert.reading()
    return d


#: The three shipped policy presets, by wire name. A request naming anything
#: else is an error rather than a silent fall-back to DEFAULT: evaluating under
#: one policy while reporting the caller's word for a different one is precisely
#: the class of quiet overstatement this system exists to refuse.
_POLICIES = {"strict": STRICT, "default": DEFAULT, "advisory": ADVISORY}


def gate(preconditions: Sequence[str], policy: str = "default") -> Dict[str, Any]:
    """Evaluate a `JudgmentGate` over CEL-V preconditions — the real decision.

    `allowed` here is `GateDecision.allowed`, computed by certifying every
    precondition through the engine and applying the policy's faults. It is
    never a constant, and the reasons a gate refused are returned verbatim so a
    refusal can be argued with.

    An empty precondition list is *vacuously* allowed — no claim was checked, so
    none failed. That is a true statement about an empty set and a useless one
    about a system, so the reply says `vacuous: true` rather than presenting an
    unexamined `allowed` as evidence of anything.
    """
    if not isinstance(policy, str) or policy.lower() not in _POLICIES:
        raise ApiError(
            400, f"unknown policy {policy!r}; expected one of {sorted(_POLICIES)}"
        ) from None
    if not isinstance(preconditions, (list, tuple)):
        raise ApiError(400, "field 'preconditions' must be a list of CEL-V propositions") from None

    pol = _POLICIES[policy.lower()]
    judgments: List[Judgment] = []
    for expr in preconditions:
        if not isinstance(expr, str) or not expr.strip():
            raise ApiError(400, "each precondition must be a non-empty CEL-V proposition") from None
        try:
            p = parse_prop(expr)
        except ParseError as e:
            raise ApiError(400, f"CEL-V parse error in {expr!r}: {e}") from None
        judgments.append(Judgment(kind=Kind.CONSISTENCY, proposition=p, label=expr.strip()))

    decision = JudgmentGate(_engine, pol).evaluate(judgments)
    out = decision.as_dict()
    out["vacuous"] = not judgments
    out["preconditions_checked"] = len(judgments)
    out["merkle_root"] = _engine.ledger.root()
    out["note"] = (
        "no precondition was supplied, so nothing was checked and 'allowed' "
        "carries no evidence"
        if not judgments
        else f"{len(judgments)} precondition(s) certified under the {pol.name.upper()} policy"
    )
    return out


def history(limit: int = 100) -> Dict[str, Any]:
    """The audit trail this instance can actually vouch for.

    Two honesty constraints are carried in the payload rather than left to the
    renderer. First, seeded rows are illustrative and are flagged `synthetic`;
    an audit trail that cannot separate a demonstration from a decision is not
    an audit trail. Second, a serverless instance is ephemeral and holds only
    what it served since it warmed — so this is a *window*, not the ledger, and
    `authoritative: false` says so. The durable record is the Merkle ledger.
    """
    from ..telemetry import global_search_audit_index as index

    records = [r.as_dict() for r in index._records[:limit]]
    return {
        "records": records,
        "history": records,  # legacy key the page still reads
        "total": len(index._records),
        "synthetic_count": sum(1 for r in records if r.get("synthetic")),
        "authoritative": False,
        "note": (
            "per-instance window over this process's activity, not the durable "
            "ledger; rows flagged synthetic were seeded for illustration and "
            "record no run of this engine"
        ),
    }


def run_ci(text: str, file: str = "requirements.md") -> Dict[str, Any]:
    """Run a requirements document through CI — SARIF + human report, live."""
    if not isinstance(text, str) or not text.strip():
        raise ApiError(400, "field 'text' must be a non-empty document") from None
    r = ci_mod.run(text, _engine, _compiler, file=file)
    return {"report": r.report(), "sarif": r.to_sarif(file), "metrics": r.attach_metrics()}


def compile_statement(statement: str, kind: str = "SATISFACTION") -> Dict[str, Any]:
    """N-version compile a sentence. Candidates are UNTRUSTED by construction.

    This is the AI-native seam: when OPENAI_API_KEY is set, an OpenAI member
    joins the fleet as one untrusted voter among the deterministic framings. Its
    reading reaches standing only through cross-vendor semantic agreement, and
    the ceiling is UNTRUSTED regardless. No verdict is emitted here.
    """
    if not isinstance(statement, str) or not statement.strip():
        raise ApiError(400, "field 'statement' must be a non-empty sentence") from None
    try:
        k = Kind(kind)
    except ValueError:
        raise ApiError(400, f"unknown kind {kind!r}") from None
    r = _compiler.compile(statement, k)
    return {
        "judgment": r.judgment.as_dict() if r.judgment else None,
        "ambiguous": r.ambiguous,
        "candidate_readings": list(r.display),
        "faithfulness": r.faithfulness.as_dict(),
        "assurance_ceiling": r.assurance_ceiling.value,
        "candidates": [
            {"formalizer": c.formalizer_id, "vendor": c.vendor, "ok": c.ok, "error": c.error}
            for c in r.candidates
        ],
        "note": (
            "UNTRUSTED by construction. A language model proposed a reading; the "
            "deterministic core adjudicated. No verdict is implied by this output."
        ),
    }


# --------------------------------------------------------------------------
# The untrusted plane, over HTTP
#
# These two endpoints exist because the untrusted plane was previously reachable
# only from the command line: the deployed demo mounted `health`, `check`, `ci`
# and `compile`, none of which touch a model. A reviewer opening the live URL
# therefore saw the deterministic core and none of the thing the core exists to
# contain. That is a presentation defect with the same shape as every other one
# this project has found in itself -- the system describing itself less
# accurately than it had built.
#
# Placement note: like `cli.py` and `showtime.py`, this module sits ABOVE
# `Engine.certify` and is not reachable from it, which is why it is listed in
# `tests/test_purity.py::GEMINI_IMPORT_ALLOWED`. The import is declared rather
# than laundered through a transitive edge.
# --------------------------------------------------------------------------


def showtime() -> Dict[str, Any]:
    """GET /api/showtime -- the five acts, computed live, as JSON.

    Wall time is ~100 ms against a 15 s function limit, so this is a request,
    not a job. With no `GEMINI_API_KEY` on the server the model *text* replays
    from the recorded transcript while every verdict, unsat core, repair
    decision, blast radius and certificate is computed live on the function
    instance. `live_model` in the payload says which state produced it, and the
    page is required to render that flag rather than hide it.
    """
    from ..showtime import run_showtime

    res = run_showtime()
    payload = res.as_dict()
    payload["note"] = (
        "Every verdict here was computed by a decision procedure during this "
        "request. Model output was replayed or live; either way it was never on "
        "the trust path, which is why replaying it changes nothing about what "
        "is proved."
    )
    return payload


def ingest(document: str, filename: str = "pasted.md") -> Dict[str, Any]:
    """POST /api/ingest {"document": "..."} -- prose in, decided verdicts out.

    The one capability with no offline substitute: unstructured text becomes
    atomic statements, each carrying a verbatim quote checked against the
    source, and each then formalised and decided by the deterministic plane.

    Text only, on purpose. The CLI accepts PDFs, scans and photographs; this
    endpoint does not, because accepting arbitrary binary uploads on a public
    unauthenticated function is a cost and abuse surface, not a demo. The page
    says so and prints the command that does the richer thing locally, rather
    than silently offering less than it claims.
    """
    if not isinstance(document, str) or not document.strip():
        raise ApiError(400, "field 'document' must be a non-empty document")
    if len(document) > 40_000:
        raise ApiError(413, "document exceeds the 40 kB demo limit; use `veritas ingest` locally")

    from ..untrusted import ModelClient, ModelConfig, ingest_bytes

    client = ModelClient(ModelConfig())
    result = ingest_bytes(
        client,
        document.encode("utf-8"),
        mime_type="text/plain",
        source_ref=filename,
        source_text=document,
    )

    if result.error:
        # Abstention is a supported state. A verification service that returns
        # an error page when a model is down has made the model load-bearing.
        return {
            "live_model": client.live,
            "extracted": [],
            "abstained": True,
            "reason": result.error,
            "fallback": run_ci(document, file=filename),
            "note": (
                "The untrusted plane abstained. The deterministic pipeline ran anyway "
                "and its findings are under 'fallback' -- no verdict was lost."
            ),
        }

    statements = [
        {
            "normalised": s.normalised,
            "quote": s.quote,
            "kind": s.kind,
            "section": s.section,
            "page": s.page,
            "quote_status": s.quote_status,
            "numbers_grounded": s.numbers_grounded(),
        }
        for s in result.statements
    ]
    # Every admitted statement is re-decided by the deterministic plane. The
    # model produced English; the verdicts below are not its opinion.
    checkable = "\n\n".join(s["normalised"] for s in statements if s["kind"] != "prose")
    findings = run_ci(checkable, file=filename) if checkable.strip() else None

    return {
        "live_model": client.live,
        "source_hash": result.source_hash,
        "extracted": statements,
        "rejected_by_quote_gate": result.rejected,
        "findings": findings,
        "note": (
            "The model segmented and transcribed. Every statement above carries a "
            "verbatim quote that was checked against the source before it was "
            "allowed through, and every verdict below it was issued by a "
            "decision procedure, not a model."
        ),
    }


# --------------------------------------------------------------------------
# Vercel Python handler factory (stdlib only)
# --------------------------------------------------------------------------

_CORS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "content-type",
}


# --------------------------------------------------------------------------
# The public HTTP surface, declared once
# --------------------------------------------------------------------------

#: path -> (handler over a parsed body, HTTP method).
#:
#: One registry, two consumers: `api/<name>.py` is a three-line shim that looks
#: itself up here for Vercel's file-per-route convention, and `dev_server.py`
#: dispatches from the same table. Before this existed both maintained their own
#: routing, and they drifted — `/api/gate` and `/api/history` worked locally and
#: 404'd in production, which is exactly where the two fabricated fallbacks in
#: `web/index.html` got to speak instead of the engine. Divergence is now a
#: failing test rather than a discovery.
ROUTES: Dict[str, tuple] = {
    "/api/health": (lambda _b: health(), "GET"),
    "/api/showtime": (lambda _b: showtime(), "GET"),
    "/api/history": (lambda _b: history(), "GET"),
    "/api/telemetry": (lambda _b: _telemetry_snapshot(), "GET"),
    "/api/check": (lambda b: check(b.get("expr", "")), "POST"),
    "/api/ci": (lambda b: run_ci(b.get("text", ""), b.get("file", "requirements.md")), "POST"),
    "/api/compile": (
        lambda b: compile_statement(b.get("statement", ""), b.get("kind", "SATISFACTION")),
        "POST",
    ),
    "/api/gate": (lambda b: gate(b.get("preconditions", []), b.get("policy", "default")), "POST"),
    "/api/ingest": (lambda b: ingest(b.get("document", ""), b.get("filename", "pasted.md")), "POST"),
}


def _telemetry_snapshot() -> Dict[str, Any]:
    """Imported lazily: the telemetry plane pulls in threading and a clock."""
    from .telemetry import get_telemetry_snapshot

    return get_telemetry_snapshot()


def route(path: str) -> tuple:
    """Look up `(fn, method)` for an `api/<name>.py` shim."""
    if path not in ROUTES:
        raise KeyError(f"no route {path!r}; declared: {sorted(ROUTES)}")
    return ROUTES[path]


def make_handler(fn: Callable[[Dict[str, Any]], Dict[str, Any]], method: str = "POST"):
    """Return a BaseHTTPRequestHandler subclass wrapping a pure endpoint.

    `fn` receives a dict (the parsed JSON body for POST, or {} for GET) and
    returns a JSON-serialisable dict. Every failure becomes a JSON error with a
    real status code — the client never sees a stack trace.
    """

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: Dict[str, Any]) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            for k, v in _CORS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _dispatch(self) -> None:
            try:
                if method == "POST":
                    length = int(self.headers.get("content-length") or 0)
                    # A declared length is an unauthenticated client's claim, and
                    # allocating against it lets one request ask for arbitrary
                    # memory. Refuse before reading, then read no more than the
                    # cap regardless of what was declared.
                    if length > MAX_BODY_BYTES:
                        raise ApiError(
                            413,
                            f"request body exceeds the {MAX_BODY_BYTES // 1024} kB limit",
                        )
                    raw = self.rfile.read(min(length, MAX_BODY_BYTES)) if length else b"{}"
                    try:
                        body = json.loads(raw or b"{}")
                    except json.JSONDecodeError as e:
                        raise ApiError(400, f"invalid JSON body: {e}") from None
                    if not isinstance(body, dict):
                        raise ApiError(400, "request body must be a JSON object") from None
                else:
                    body = {}
                self._send(200, fn(body))
            except ApiError as e:
                self._send(e.status, {"error": e.message})
            except (ConservativityViolation, SoundnessIncident):
                # The two exceptions the entire design exists to surface. If one
                # fires on a *live* request, VERITAS is reporting itself unsound;
                # the honest response is to fail loudly, not to launder it into a
                # tidy 500. Re-raise so the platform logs it and pages someone.
                raise
            except Exception:  # any other bug: generic 500, no internals on the wire
                self._send(500, {"error": "internal error"})

        def do_OPTIONS(self) -> None:  # CORS preflight for local cross-origin dev
            self.send_response(204)
            for k, v in _CORS.items():
                self.send_header(k, v)
            self.end_headers()

        def do_GET(self) -> None:
            if method != "GET":
                self._send(405, {"error": "method not allowed; use POST"})
            else:
                self._dispatch()

        def do_POST(self) -> None:
            if method != "POST":
                self._send(405, {"error": "method not allowed; use GET"})
            else:
                self._dispatch()

        def log_message(self, *_a) -> None:  # keep function logs quiet
            return

    return Handler
