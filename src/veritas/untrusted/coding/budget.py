"""Untrusted inference boundary with persisted, conservative token-cost reservations.

This meters published token prices, not the provider's invoice or credit balance.
Reservations are never refunded, including HTTP failures and unused output tokens.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_CEILING
import json
import os
from pathlib import Path
import sqlite3
import urllib.request

from .nebius import ModelError, NebiusNemotron

CATALOG = "https://tokenfactory.nebius.com/api/public/models_info"
SCALE = Decimal(1_000_000_000)


def nanos(value, *, positive=False):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or amount < 0 or (positive and amount <= 0):
            raise ValueError
        result = int((amount * SCALE).to_integral_value(rounding=ROUND_CEILING))
        if result > 2**63 - 1:
            raise ValueError
        return result
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise ValueError("Budget and token prices must be finite nonnegative dollar amounts") from None


class BudgetLedger:
    def __init__(self, path, limit_usd):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        limit = nanos(limit_usd)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS budget (id INTEGER PRIMARY KEY CHECK(id=1), limit_nanos INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS reservations (
                    id INTEGER PRIMARY KEY, model TEXT NOT NULL, amount_nanos INTEGER NOT NULL,
                    outcome TEXT NOT NULL DEFAULT 'reserved', usage_json TEXT, observed_nanos INTEGER,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
            """)
            db.execute("INSERT OR IGNORE INTO budget VALUES (1, ?)", (limit,))
            stored = db.execute("SELECT limit_nanos FROM budget WHERE id=1").fetchone()[0]
            if stored != limit:
                raise ValueError("Existing ledger has a different limit; its cumulative cap cannot change implicitly")

    def connect(self):
        return sqlite3.connect(self.path, timeout=20)

    def summary(self):
        with self.connect() as db:
            limit = db.execute("SELECT limit_nanos FROM budget WHERE id=1").fetchone()[0]
            total, count, observed = db.execute(
                "SELECT COALESCE(SUM(amount_nanos),0), COUNT(*), COALESCE(SUM(observed_nanos),0) FROM reservations"
            ).fetchone()
        return {"cap_usd": limit / 1e9, "reserved_usd": total / 1e9,
                "remaining_usd": (limit - total) / 1e9, "requests": count,
                "observed_token_cost_estimate_usd": observed / 1e9,
                "note": "Published-token-price estimate; not an invoice or available-credit balance. No refunds."}

    def reserve(self, model, request_bytes, max_tokens, input_price, output_price):
        # Extra headroom covers chat-template overhead; this is not an invoice guarantee.
        for price in (input_price, output_price):
            nanos(price)
        amount = nanos(((Decimal(request_bytes + 4096) * Decimal(str(input_price)))
                        + Decimal(max_tokens) * Decimal(str(output_price))) / Decimal(1_000_000))
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            limit = db.execute("SELECT limit_nanos FROM budget WHERE id=1").fetchone()[0]
            total = db.execute("SELECT COALESCE(SUM(amount_nanos),0) FROM reservations").fetchone()[0]
            if total + amount > limit:
                raise ModelError("Cumulative inference reservation cap would be exceeded; request was not sent")
            cursor = db.execute("INSERT INTO reservations(model,amount_nanos) VALUES (?,?)", (model, amount))
            return {"reservation_id": cursor.lastrowid, "reserved_upper_usd": amount / 1e9}

    def finish(self, reservation_id, *, usage=None, prices=None, failed=False):
        usage = {k: v for k, v in (usage.items() if isinstance(usage, dict) else [])
                 if k in {"prompt_tokens", "completion_tokens", "total_tokens"} and type(v) is int and v >= 0}
        observed = None
        if usage is not None and prices is not None:
            counts = [usage.get("prompt_tokens"), usage.get("completion_tokens")]
            if all(type(n) is int and n >= 0 for n in counts):
                observed = nanos(sum(Decimal(n) * Decimal(str(p)) for n, p in zip(counts, prices, strict=True)) / Decimal(1_000_000))
        with self.connect() as db:
            db.execute("UPDATE reservations SET outcome=?,usage_json=?,observed_nanos=? WHERE id=?",
                       ("failed" if failed else "completed", json.dumps(usage) if usage is not None else None,
                        observed, reservation_id))


def published_prices(model):
    try:
        with urllib.request.urlopen(CATALOG, timeout=20) as response:
            raw = response.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError
        catalog = json.loads(raw)
        for family in catalog:
            for flavor in family.get("flavors", []):
                if flavor.get("model_id") == model:
                    prices = (flavor["input_price_per_million_tokens"], flavor["output_price_per_million_tokens"])
                    for price in prices:
                        nanos(price)
                    return prices
    except (OSError, ValueError, KeyError, TypeError):
        raise ModelError("Could not verify published Nebius token prices; no inference sent") from None
    raise ModelError("Configured model was not found in the published Nebius price catalog")


def with_budget(model, ledger, *, prices=None):
    prices = published_prices(model.model) if prices is None else prices
    original = model.transport
    reservations = []

    def transport(request):
        body = json.loads(request.data)
        entry = ledger.reserve(model.model, len(request.data), body["max_tokens"], *prices)
        reservations.append(entry)
        try:
            result, headers = original(request)
        except Exception:
            ledger.finish(entry["reservation_id"], failed=True)
            raise
        ledger.finish(entry["reservation_id"], usage=result.get("usage", {}) if isinstance(result, dict) else {}, prices=prices)
        return result, headers

    complete = model.complete

    def recorded_complete(*args, **kwargs):
        start = len(reservations)
        receipts_before = len(model.receipts)
        try:
            return complete(*args, **kwargs)
        finally:
            if len(model.receipts) > receipts_before and len(reservations) > start:
                model.receipts[-1]["budget_reservations"] = reservations[start:]

    model.transport, model.complete = transport, recorded_complete
    model.budget_ledger = ledger
    return model


def budgeted_model(*, limit_usd=None, ledger_path=None, **model_options):
    limit = limit_usd if limit_usd is not None else os.environ.get("NEBIUS_BUDGET_USD")
    if limit is None:
        raise ModelError("Set NEBIUS_BUDGET_USD or --budget-usd before live inference")
    path = ledger_path or os.environ.get("NEBIUS_BUDGET_LEDGER") or Path.home() / ".veritas/coding-budget.sqlite3"
    ledger = BudgetLedger(path, limit)
    if ledger.summary()["remaining_usd"] <= 0:
        raise ModelError("Cumulative inference budget has no remaining reservation allowance")
    return with_budget(NebiusNemotron(**model_options), ledger)
