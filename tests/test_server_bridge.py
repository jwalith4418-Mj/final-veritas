"""Tests for the unified local development server bridge (src/veritas/api/server.py).

Verifies that FastAPI serves both static web assets and /api/* & /v1/* endpoints cleanly,
includes CORS headers for preflight requests, and maintains schema compatibility.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from veritas.api.server import app

client = TestClient(app)


def test_cors_preflight_headers():
    response = client.options("/api/health", headers={"origin": "http://localhost:3000", "access-control-request-method": "GET"})
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") in ("*", "http://localhost:3000")


def test_api_health_endpoint():
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert "version" in data
    assert "formalizers" in data
    assert data["verdict_from_model"] is False


def test_api_check_endpoint():
    response = client.post("/api/check", json={"expr": "x <= 3[kg]"})
    assert response.status_code == 200
    data = response.json()
    assert "judgment_id" in data
    assert "reading" in data


def test_api_ci_endpoint():
    doc = "The dry mass of Bus_1 shall not exceed 150 kg."
    response = client.post("/api/ci", json={"text": doc, "file": "test.md"})
    assert response.status_code == 200
    data = response.json()
    assert "report" in data
    assert "sarif" in data
    assert "metrics" in data


def test_api_compile_endpoint():
    response = client.post("/api/compile", json={"statement": "The dry mass shall not exceed 150 kg."})
    assert response.status_code == 200
    data = response.json()
    assert data["assurance_ceiling"] == "UNTRUSTED"
    assert "candidates" in data


def test_api_showtime_endpoint():
    response = client.get("/api/showtime")
    assert response.status_code == 200
    data = response.json()
    assert "acts" in data
    assert "total_ms" in data


def test_v1_healthz_endpoint():
    response = client.get("/v1/healthz")
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert "formalizers" in data


def test_static_asset_serving():
    response = client.get("/")
    assert response.status_code == 200
    assert "VERITAS" in response.text

    response_js = client.get("/data.js")
    assert response_js.status_code == 200
    assert "VERITAS_DATA" in response_js.text
