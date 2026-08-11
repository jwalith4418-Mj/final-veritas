"""Telemetry & Live Solver Ticker API endpoints.

Provides real-time endpoints for microsecond latency metrics, live solver tickers,
real-time proof certificate feeds, and streaming telemetry payloads.
"""

from __future__ import annotations

from typing import Any, Dict

from ..telemetry import (
    TelemetryStreamGenerator,
    global_certificate_feed,
    global_latency_monitor,
    global_solver_ticker,
)

_generator = TelemetryStreamGenerator(
    latency_monitor=global_latency_monitor,
    solver_ticker=global_solver_ticker,
    certificate_feed=global_certificate_feed,
)


def get_metrics() -> Dict[str, Any]:
    """Retrieve microsecond latency statistics and system metrics snapshot.

    Every category reports its own `synthetic` flag; the top level additionally
    reports whether *any* of them is contaminated, so a consumer that renders a
    single headline number cannot present a generated one as measured without
    having ignored a field named `contains_synthetic`.
    """
    sys_snap = global_latency_monitor.get_system_snapshot()
    lat_stats = {
        cat: st.as_dict()
        for cat, st in global_latency_monitor.get_all_stats().items()
    }
    contaminated = sorted(c for c, s in lat_stats.items() if s["synthetic"])
    return {
        "system": sys_snap.as_dict(),
        "latency_metrics": lat_stats,
        "contains_synthetic": bool(contaminated),
        "synthetic_categories": contaminated,
        "note": (
            "categories listed in synthetic_categories contain generated samples "
            "and their percentiles are not measurements"
            if contaminated
            else "all reported latencies were measured on this host"
        ),
    }


def get_solver_ticker(limit: int = 50) -> Dict[str, Any]:
    """Retrieve recent solver execution ticker events."""
    ticks = global_solver_ticker.get_recent_ticks(limit=limit)
    return {
        "count": len(ticks),
        "ticks": [t.as_dict() for t in ticks],
    }


def get_certificate_feed(limit: int = 50) -> Dict[str, Any]:
    """Retrieve recent proof certificate emission feed and Merkle root."""
    entries = global_certificate_feed.get_recent_entries(limit=limit)
    root = global_certificate_feed.get_merkle_root()
    return {
        "merkle_root": root,
        "count": len(entries),
        "certificates": [e.as_dict() for e in entries],
    }


def get_telemetry_snapshot() -> Dict[str, Any]:
    """Retrieve complete telemetry snapshot combining metrics, tickers, and certificate feeds."""
    evts = _generator.generate_snapshot_events()
    return {
        "ok": True,
        "timestamp_us": evts[0].timestamp_us if evts else 0,
        "events": [e.payload for e in evts],
    }


def generate_simulated_tick() -> Dict[str, Any]:
    """Generate a live simulated solver tick and update microsecond latency metrics."""
    evt = _generator.generate_synthetic_tick()
    return evt.payload
