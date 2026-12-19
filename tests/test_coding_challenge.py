"""The external oracle must not accept empty success or candidate-shaped lies."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from challenge_saved_patches import score


@pytest.mark.parametrize("stdout,passed", [("", False), ("[]", False), ('[{"value":1}]', False),
                                           ('[{"value":true}]', True), ('[{"value":true},null]', False)])
def test_external_oracle_requires_exact_typed_values(stdout, passed):
    record = {"status": "PASS", "source_unchanged": True, "stdout": stdout}
    assert score(record, [{"value": True}])["passed"] is passed


@pytest.mark.parametrize("change", [{"stdout_truncated": True}, {"source_unchanged": False}, {"status": "TIMEOUT"}])
def test_external_oracle_rejects_untrustworthy_execution(change):
    record = {"status": "PASS", "source_unchanged": True, "stdout": '[{"value":true}]', **change}
    assert not score(record, [{"value": True}])["passed"]
