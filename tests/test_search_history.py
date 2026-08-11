"""Tests for Past Search Explorer & Verification Audit Trail Indexing, Query Filter,
Replay Bundle Loader, and JSON/CSV Exporters.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from veritas.cli import cmd_history, cmd_replay
from veritas.telemetry import SearchAuditIndex, SearchAuditRecord


def test_search_audit_record_instantiation() -> None:
    rec = SearchAuditRecord(
        id="audit-test-1",
        timestamp="2026-07-29T21:00:00Z",
        route="/api/check",
        query="x <= 100",
        category="Test Category",
        lattice_tier="A0 (Proved)",
        verdict="PASS",
        replay_hash="b3:test12345",
    )
    d = rec.as_dict()
    assert d["id"] == "audit-test-1"
    assert d["verdict"] == "PASS"
    assert d["lattice_tier"] == "A0 (Proved)"


def test_search_audit_index_filtering() -> None:
    idx = SearchAuditIndex()
    # Query filter for Aerospace
    res_aero = idx.filter_records(category="Aerospace")
    assert res_aero["total_count"] >= 1
    assert any("Aerospace" in r["category"] for r in res_aero["records"])

    # Query filter for CONTRADICTION
    res_contra = idx.filter_records(verdict="REJECT")
    assert res_contra["total_count"] >= 1
    assert all(r["verdict"] in ("CONTRADICTION", "REJECT_UNSAT", "REJECT") for r in res_contra["records"])

    # Full text search query
    res_q = idx.filter_records(query="battery")
    assert res_q["total_count"] >= 1
    assert any("battery" in r["query"].lower() or "battery" in r["category"].lower() for r in res_q["records"])


def test_one_click_replay_bundle_generation() -> None:
    idx = SearchAuditIndex()
    bundle = idx.get_replay_bundle("audit-101")
    assert bundle is not None
    assert bundle["bundle_type"] == "VERITAS_VERIFICATION_REPLAY_V1"
    assert bundle["audit_id"] == "audit-101"
    assert "proof_payload" in bundle
    assert bundle["engine_metadata"]["replayable"] is True


def test_replay_bundle_import() -> None:
    idx = SearchAuditIndex()
    custom_bundle = {
        "audit_id": "audit-custom-999",
        "timestamp": "2026-07-29T21:30:00Z",
        "query": "custom_prop <= 42",
        "category": "Custom Domain",
        "lattice_tier": "A0 (Proved)",
        "verdict": "PASS",
        "replay_hash": "b3:custom_root_hash_999",
        "duration_us": 150.0,
        "proof_payload": {"custom_witness": True},
    }
    imported_rec = idx.import_replay_bundle(custom_bundle)
    assert imported_rec.id == "audit-custom-999"

    fetched = idx.get_replay_bundle("audit-custom-999")
    assert fetched is not None
    assert fetched["query"] == "custom_prop <= 42"


def test_export_json_and_csv(tmp_path: Path) -> None:
    idx = SearchAuditIndex()
    json_str = idx.export_json()
    parsed_json = json.loads(json_str)
    assert "records" in parsed_json
    assert len(parsed_json["records"]) >= 5

    csv_str = idx.export_csv()
    assert "ID,Timestamp,Route,Query" in csv_str
    assert "audit-101" in csv_str


def test_cli_history_and_replay_commands(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    class Args:
        query = "Bus_1"
        category = "ALL"
        tier = "ALL"
        verdict = "ALL"
        export = None
        format = None

    ret_h = cmd_history(Args())
    assert ret_h == 0
    captured_h = capsys.readouterr().out
    assert "VERITAS Past Search & Verification Audit Trail" in captured_h
    assert "audit-101" in captured_h

    # Replay command test
    class ReplayArgs:
        target = "audit-101"

    ret_r = cmd_replay(ReplayArgs())
    assert ret_r == 0
    captured_r = capsys.readouterr().out
    assert "ONE-CLICK VERIFICATION REPLAY BUNDLE EXECUTOR" in captured_r
    assert "b3:83e14583420a04cf3de51b560df0482830099de7d2e9f78f0ba0e7b6bb1aa05d" in captured_r
