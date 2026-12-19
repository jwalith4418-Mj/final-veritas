"""A persistent cap must survive restarts, concurrent requests and failed HTTP calls."""
from concurrent.futures import ThreadPoolExecutor
import json
import urllib.error

import pytest

from veritas.untrusted.coding.budget import BudgetLedger, budgeted_model, with_budget
from veritas.untrusted.coding.nebius import ModelError, NebiusNemotron


def test_atomic_concurrent_reservations_and_restart(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    ledger = BudgetLedger(path, "0.01")
    def attempt(_):
        try:
            ledger.reserve("nvidia/test", 1000, 1000, 1, 1)
            return True
        except ModelError:
            return False
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert sum(results) == 1
    assert BudgetLedger(path, "0.01").summary()["reserved_usd"] == .006096
    with pytest.raises(ValueError, match="different limit"):
        BudgetLedger(path, ".02")


def test_failed_http_retries_each_reserve_and_never_refund(tmp_path):
    ledger = BudgetLedger(tmp_path / "ledger", ".015")
    sent = []
    def failing(request):
        sent.append(json.loads(request.data))
        raise urllib.error.HTTPError("https://api.tokenfactory.nebius.com/v1/chat/completions", 503, "", {}, None)
    model = with_budget(NebiusNemotron(api_key="secret", transport=failing, sleep=lambda _: None), ledger, prices=(1, 1))
    with pytest.raises(ModelError, match="cap would be exceeded"):
        model.complete("Return JSON", {})
    assert len(sent) == 1
    assert ledger.summary()["requests"] == 1
    assert ledger.summary()["reserved_usd"] > .012


def test_zero_budget_and_missing_explicit_budget_make_no_network_call(tmp_path, monkeypatch):
    monkeypatch.delenv("NEBIUS_BUDGET_USD", raising=False)
    with pytest.raises(ModelError, match="Set NEBIUS_BUDGET_USD"):
        budgeted_model()
    with pytest.raises(ModelError, match="no remaining"):
        budgeted_model(limit_usd=0, ledger_path=tmp_path / "zero")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-0.01", True, None])
def test_invalid_limits_are_rejected(tmp_path, value):
    with pytest.raises(ValueError):
        BudgetLedger(tmp_path / "ledger", value)
