"""Review export must preserve evidence and render untrusted strings as data."""
import json
import re

import pytest

from veritas.cli import main
from veritas.untrusted.coding.review import collect_runs, export_review
from veritas.untrusted.coding.workspace import file_hashes


@pytest.fixture
def evidence(tmp_path):
    root = tmp_path / "evidence"
    root.mkdir()
    report = {"schema": "veritas.coding-run.v1", "task": {"instruction": "</script><script>alert(1)</script>&"},
              "status": "CHECKS_PASSED", "attempts": [{"number": 1}]}
    (root / "report.json").write_text(json.dumps(report), encoding="utf-8")
    (root / "attempt-1").mkdir()
    (root / "attempt-1/candidate.patch").write_text("--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-bad\n+good\n", encoding="utf-8")
    (root / "manifest.json").write_text(json.dumps({"algorithm": "sha256", "files": file_hashes(root)}))
    return root


def test_offline_export_roundtrips_untrusted_data_without_script_injection(evidence, tmp_path):
    original = file_hashes(evidence)
    out = export_review(evidence, tmp_path / "review.html")
    html = out.read_text(encoding="utf-8")
    embedded = re.search(r'<script id="run-data" type="application/json">(.*?)</script>', html, re.S)[1]
    data = json.loads(embedded)
    assert data["runs"][0]["report"]["task"]["instruction"] == "</script><script>alert(1)</script>&"
    assert "<script>alert" not in html
    assert "-bad\n+good" in data["runs"][0]["patches"]["1"]
    assert file_hashes(evidence) == original


def test_corrupt_evidence_refuses_export(evidence, tmp_path):
    (evidence / "attempt-1/candidate.patch").write_text("changed")
    with pytest.raises(ValueError, match="hash mismatch"):
        export_review(evidence, tmp_path / "review.html")


def test_added_unrecorded_file_refuses_export(evidence):
    (evidence / "unexpected.txt").write_text("unexpected")
    with pytest.raises(ValueError, match="added or removed"):
        collect_runs(evidence)


def test_output_cannot_change_evidence_or_overwrite_file(evidence, tmp_path):
    with pytest.raises(ValueError, match="outside"):
        export_review(evidence, evidence / "review.html")
    out = tmp_path / "existing.html"
    out.write_text("preserve")
    with pytest.raises(ValueError, match="already exists"):
        export_review(evidence, out)
    assert out.read_text() == "preserve"


def test_cli_review_does_not_require_provider_credentials(evidence, tmp_path, monkeypatch):
    monkeypatch.delenv("NEBIUS_API_KEY", raising=False)
    out = tmp_path / "cli.html"
    assert main(["agent", "review", str(evidence), "--output", str(out)]) == 0
    assert out.exists()


def test_collect_multiple_runs_and_reject_empty(tmp_path, evidence):
    assert len(collect_runs(tmp_path)["runs"]) == 1
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(ValueError, match="No coding run reports"):
        collect_runs(empty)
