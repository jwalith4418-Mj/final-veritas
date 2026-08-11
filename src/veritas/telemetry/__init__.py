"""VERITAS Streaming Telemetry Engine.

Real-time telemetry stream generators, live solver execution tickers,
microsecond latency metrics monitoring, and real-time proof certificate feeds.
"""

from __future__ import annotations

from .certificate_feed import CertificateStreamEntry, CertificateStreamFeed, global_certificate_feed
from .metrics import LatencyStats, MicroLatencyMonitor, SystemMetricsSnapshot, global_latency_monitor
from .search_history import SearchAuditIndex, SearchAuditRecord, global_search_audit_index
from .solver_ticker import SolverState, SolverStepEvent, SolverTicker, global_solver_ticker
from .stream import TelemetryEvent, TelemetryEventType, TelemetryStreamGenerator

__all__ = [
    "CertificateStreamEntry",
    "CertificateStreamFeed",
    "global_certificate_feed",
    "LatencyStats",
    "MicroLatencyMonitor",
    "SystemMetricsSnapshot",
    "global_latency_monitor",
    "SearchAuditRecord",
    "SearchAuditIndex",
    "global_search_audit_index",
    "SolverStepEvent",
    "SolverTicker",
    "SolverState",
    "global_solver_ticker",
    "TelemetryEvent",
    "TelemetryStreamGenerator",
    "TelemetryEventType",
]

