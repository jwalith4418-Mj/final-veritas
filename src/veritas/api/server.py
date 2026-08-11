"""
The HTTP service (ARCHITECTURE §21.4).

Deliberately small. The deterministic plane has **no external dependencies**,
which is what makes on-prem and air-gapped deployment cheap by construction
(§16.2) — so this service is a thin shell over `Engine`, and every endpoint it
exposes has an equivalent offline path. A customer who cannot call this API can
still verify everything with `veritas verify certificate.json`.

Endpoints:
  POST /v1/compile      NL -> candidate judgment (UNTRUSTED; N-version evidence)
  POST /v1/certify      judgment -> certificate
  POST /v1/verify       certificate -> offline replay result
  POST /v1/consistency  statements -> UNSAT core as plain English
  POST /v1/gate         preconditions + policy -> allow/refuse with reasons
  POST /v1/ci           document text -> SARIF
  GET  /v1/ledger/root  the current Merkle root (publishable)
  GET  /v1/metrics      the §22 metric set for this instance
  GET  /v1/healthz
"""

import os
from pathlib import Path
from fractions import Fraction
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..adapters import ci as ci_mod
from ..celv import ParseError, parse_prop
from ..compile import NVersionCompiler, default_fleet
from ..engine import Engine
from ..gate import ADVISORY, DEFAULT, STRICT, JudgmentGate
from ..judgment.model import Binding, Distribution, Judgment, Kind, Provenance
from .serverless import (
    ApiError,
    check as sl_check,
    gate as sl_gate,
    compile_statement as sl_compile,
    health as sl_health,
    ingest as sl_ingest,
    run_ci as sl_run_ci,
    showtime as sl_showtime,
)

app = FastAPI(
    title="VERITAS — the judgment plane",
    version="1.0.0",
    description="Trust is conserved. No verdict is ever emitted by a language model.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_engine = Engine()
_compiler = NVersionCompiler(default_fleet())
WEB_ROOT = Path(os.environ.get("VERITAS_WEB_ROOT", "")) if os.environ.get("VERITAS_WEB_ROOT") else Path(__file__).resolve().parents[3] / "web"


# --------------------------------------------------------------------------


class BindingIn(BaseModel):
    symbol: str
    unit: str
    value: Optional[str] = None
    interval: Optional[List[str]] = None
    distribution: Optional[Dict[str, Any]] = None
    provenance: str = Field("MISSING", description="DOC:<loc> | LIBRARY:<id@ver>:<cite> | ARTIFACT:<hash> | MISSING")

    def build(self) -> Binding:
        kind, _, rest = self.provenance.partition(":")
        if kind == "DOC":
            loc, _, span = rest.partition("#")
            prov = Provenance.doc(loc, span or "L1")
        elif kind == "LIBRARY":
            ref, _, cite = rest.partition(":")
            eid, _, ver = ref.partition("@")
            prov = Provenance.library(eid, ver or "unversioned", cite)
        elif kind == "ARTIFACT":
            prov = Provenance.artifact(rest)
        else:
            prov = Provenance.missing(rest)
        return Binding(
            symbol=self.symbol,
            unit=self.unit,
            provenance=prov,
            value=Fraction(self.value) if self.value is not None else None,
            interval=(Fraction(self.interval[0]), Fraction(self.interval[1])) if self.interval else None,
            distribution=(
                Distribution.of(self.distribution["family"], **{k: v for k, v in self.distribution.items() if k != "family"})
                if self.distribution
                else None
            ),
        )


class JudgmentIn(BaseModel):
    kind: str = "SATISFACTION"
    proposition: str
    bindings: List[BindingIn] = []
    assumptions: List[str] = []
    statement: str = ""
    label: str = ""

    def build(self) -> Judgment:
        try:
            p = parse_prop(self.proposition)
        except ParseError as e:
            raise HTTPException(400, f"CEL-V parse error: {e}") from None
        try:
            return Judgment(
                kind=Kind(self.kind),
                proposition=p,
                bindings=tuple(b.build() for b in self.bindings),
                assumptions=tuple(self.assumptions),
                statement=self.statement,
                label=self.label,
            )
        except (ValueError, TypeError) as e:
            raise HTTPException(400, str(e)) from None


class CompileIn(BaseModel):
    statement: str
    kind: str = "SATISFACTION"


class ConsistencyIn(BaseModel):
    statements: List[str]


class GateIn(BaseModel):
    preconditions: List[JudgmentIn]
    policy: str = Field("default", description="strict | default | advisory")


class CIIn(BaseModel):
    text: str
    file: str = "requirements.md"


class CheckApiIn(BaseModel):
    expr: str = ""


class GateApiIn(BaseModel):
    preconditions: List[str] = []
    policy: str = "default"


class CIApiIn(BaseModel):
    text: str = ""
    file: str = "requirements.md"


class CompileApiIn(BaseModel):
    statement: str = ""
    kind: str = "SATISFACTION"


class IngestApiIn(BaseModel):
    document: str = ""
    filename: str = "pasted.md"


# --------------------------------------------------------------------------
# Unified Local Server Bridge: /api/* Endpoints (frontend compatibility)
# --------------------------------------------------------------------------


@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    return sl_health()


@app.post("/api/check")
def api_check(body: CheckApiIn) -> Dict[str, Any]:
    try:
        return sl_check(body.expr)
    except ApiError as e:
        raise HTTPException(status_code=e.status, detail=e.message) from None


@app.post("/api/ci")
def api_ci(body: CIApiIn) -> Dict[str, Any]:
    try:
        return sl_run_ci(body.text, file=body.file)
    except ApiError as e:
        raise HTTPException(status_code=e.status, detail=e.message) from None


@app.post("/api/compile")
def api_compile(body: CompileApiIn) -> Dict[str, Any]:
    try:
        return sl_compile(body.statement, kind=body.kind)
    except ApiError as e:
        raise HTTPException(status_code=e.status, detail=e.message) from None


@app.get("/api/showtime")
def api_showtime() -> Dict[str, Any]:
    return sl_showtime()


@app.post("/api/ingest")
def api_ingest(body: IngestApiIn) -> Dict[str, Any]:
    try:
        return sl_ingest(body.document, filename=body.filename)
    except ApiError as e:
        raise HTTPException(status_code=e.status, detail=e.message) from None


@app.post("/api/gate")
def api_gate(body: GateApiIn) -> Dict[str, Any]:
    try:
        return sl_gate(body.preconditions, body.policy)
    except ApiError as e:
        raise HTTPException(status_code=e.status, detail=e.message) from None


@app.get("/api/telemetry")
def api_telemetry() -> Dict[str, Any]:
    from .telemetry import get_telemetry_snapshot

    return get_telemetry_snapshot()


@app.get("/api/history")
def api_history(
    query: str = "", category: str = "ALL", tier: str = "ALL", verdict: str = "ALL", limit: int = 100, offset: int = 0
) -> Dict[str, Any]:
    from ..telemetry import global_search_audit_index
    res = global_search_audit_index.filter_records(
        query=query, category=category, tier=tier, verdict=verdict, limit=limit, offset=offset
    )
    res["history"] = res["records"]
    return res



# --------------------------------------------------------------------------
# /v1/* Endpoints (FastAPI API surface)
# --------------------------------------------------------------------------


@app.get("/v1/healthz")
def healthz() -> Dict[str, Any]:
    h = sl_health()
    return {"ok": True, "version": h["version"], "invariant": h["invariant"], "formalizers": h["formalizers"]}


@app.post("/v1/compile")
def compile_statement(body: CompileIn) -> Dict[str, Any]:
    return sl_compile(body.statement, kind=body.kind)


@app.post("/v1/certify")
def certify(body: JudgmentIn) -> Dict[str, Any]:
    return _engine.certify(body.build()).as_dict()


@app.post("/v1/verify")
def verify(cert: Dict[str, Any]) -> Dict[str, Any]:
    raise HTTPException(
        501,
        "Certificate verification is intentionally an offline operation: run "
        "`veritas verify <certificate.json>` on your own hardware. Asking VERITAS "
        "whether a VERITAS certificate is valid defeats the purpose (ARCHITECTURE §5.2).",
    )


@app.post("/v1/consistency")
def consistency(body: ConsistencyIn) -> Dict[str, Any]:
    c = ci_mod.consistency_run(body.statements, _engine, _compiler)
    if c is None:
        raise HTTPException(422, "no statement contained a checkable quantitative assertion")
    d = c.as_dict()
    w = c.verdict.witness or {}
    d["contradiction_report"] = w.get("explanation", "")
    return d


@app.post("/v1/gate")
def gate(body: GateIn) -> Dict[str, Any]:
    pol = {"strict": STRICT, "default": DEFAULT, "advisory": ADVISORY}.get(body.policy)
    if pol is None:
        raise HTTPException(400, f"unknown policy {body.policy!r}")
    g = JudgmentGate(_engine, pol)
    return g.evaluate([p.build() for p in body.preconditions]).as_dict()


@app.post("/v1/ci")
def ci(body: CIIn) -> Dict[str, Any]:
    r = ci_mod.run(body.text, _engine, _compiler, file=body.file)
    return {"sarif": r.to_sarif(body.file), "metrics": r.attach_metrics(), "report": r.report()}


@app.get("/v1/ledger/root")
def ledger_root() -> Dict[str, Any]:
    return {
        "root": _engine.ledger.root(),
        "tree_size": len(_engine.ledger.leaves),
        "anchored_prefix": _engine.ledger.anchored_prefix,
        "chain_verifies": _engine.ledger.verify_chain(),
        "note": "Publish this root. Inclusion proofs verify offline without VERITAS.",
    }


@app.get("/v1/metrics")
def metrics() -> Dict[str, Any]:
    return {
        "cache_hit_ratio": round(_engine.stats.ratio, 4),
        "cache_hits": _engine.stats.hits,
        "cache_misses": _engine.stats.misses,
        "policy_table_hash": _engine.policy.hash,
        "library_snapshot": _engine.library.snapshot,
        "ledger_size": len(_engine.ledger.leaves),
        "note": "The metrics that bind are published on ClaimBench, not here. See ARCHITECTURE §22.",
    }


# --------------------------------------------------------------------------
# Static Assets router for local dev server (`veritas serve`)
# --------------------------------------------------------------------------


if WEB_ROOT and WEB_ROOT.is_dir():
    @app.get("/")
    def serve_index():
        return FileResponse(WEB_ROOT / "index.html")

    @app.get("/{file_path:path}")
    def serve_web_asset(file_path: str):
        if file_path.startswith("api/") or file_path.startswith("v1/"):
            raise HTTPException(404, "Not Found")
        target = (WEB_ROOT / file_path).resolve()
        try:
            target.relative_to(WEB_ROOT.resolve())
        except ValueError:
            raise HTTPException(403, "Forbidden") from None
        if target.is_file():
            return FileResponse(target)
        return FileResponse(WEB_ROOT / "index.html")

