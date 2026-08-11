"""Real-time Telemetry Stream Generator & SSE Handler.

Generates unified multi-channel telemetry event streams (system metrics, solver tickers,
microsecond latencies, proof certificate feeds) formatted for Server-Sent Events (SSE)
or NDJSON text streaming.
"""

from __future__ import annotations

import enum
import json
import random
import time
from dataclasses import dataclass
from typing import Any, Dict, Generator, List, Optional

from .certificate_feed import CertificateStreamFeed, global_certificate_feed
from .metrics import MicroLatencyMonitor, global_latency_monitor
from .solver_ticker import SolverState, SolverTicker, global_solver_ticker


class TelemetryEventType(str, enum.Enum):
    SYSTEM_METRICS = "system_metrics"
    SOLVER_TICK = "solver_tick"
    LATENCY_STATS = "latency_stats"
    CERTIFICATE_EMITTED = "certificate_emitted"
    HEARTBEAT = "heartbeat"


@dataclass(frozen=True)
class TelemetryEvent:
    """Unified telemetry event payload."""

    event_type: TelemetryEventType
    sequence_id: int
    timestamp_us: int
    payload: Dict[str, Any]

    def to_sse(self) -> str:
        """Format event as Server-Sent Event (SSE) message string."""
        data_json = json.dumps(
            {
                "event_type": self.event_type.value,
                "sequence_id": self.sequence_id,
                "timestamp_us": self.timestamp_us,
                "payload": self.payload,
            }
        )
        return f"event: {self.event_type.value}\ndata: {data_json}\n\n"

    def to_ndjson(self) -> str:
        """Format event as line-delimited JSON."""
        return json.dumps(
            {
                "event_type": self.event_type.value,
                "sequence_id": self.sequence_id,
                "timestamp_us": self.timestamp_us,
                "payload": self.payload,
            }
        ) + "\n"


class TelemetryStreamGenerator:
    """Unified telemetry stream generator yielding real-time or synthetic events."""

    def __init__(
        self,
        latency_monitor: Optional[MicroLatencyMonitor] = None,
        solver_ticker: Optional[SolverTicker] = None,
        certificate_feed: Optional[CertificateStreamFeed] = None,
        seed: int = 0x7E1E,
    ) -> None:
        self.latency_monitor = latency_monitor or global_latency_monitor
        self.solver_ticker = solver_ticker or global_solver_ticker
        self.certificate_feed = certificate_feed or global_certificate_feed
        self._seq = 0
        #: A dedicated, seeded stream. Module-global `random` made the demo show
        #: different numbers to every viewer and made the synthetic path
        #: unreplayable — in a repository whose L3 sampler goes to the trouble of
        #: drawing from a counter-based hash so a seed reproduces on any machine
        #: forever, the demo stream should not be the one nondeterministic thing.
        self._rng = random.Random(seed)

    def next_sequence(self) -> int:
        self._seq += 1
        return self._seq

    def generate_snapshot_events(self) -> List[TelemetryEvent]:
        """Generate a complete set of current telemetry events for polling clients."""
        events: List[TelemetryEvent] = []
        now_us = time.time_ns() // 1_000

        # 1. System Metrics
        sys_snap = self.latency_monitor.get_system_snapshot()
        events.append(
            TelemetryEvent(
                event_type=TelemetryEventType.SYSTEM_METRICS,
                sequence_id=self.next_sequence(),
                timestamp_us=now_us,
                payload=sys_snap.as_dict(),
            )
        )

        # 2. Latency Stats
        lat_stats = {
            cat: st.as_dict()
            for cat, st in self.latency_monitor.get_all_stats().items()
        }
        events.append(
            TelemetryEvent(
                event_type=TelemetryEventType.LATENCY_STATS,
                sequence_id=self.next_sequence(),
                timestamp_us=now_us,
                payload=lat_stats,
            )
        )

        # 3. Solver Ticks (recent)
        recent_ticks = [t.as_dict() for t in self.solver_ticker.get_recent_ticks(20)]
        events.append(
            TelemetryEvent(
                event_type=TelemetryEventType.SOLVER_TICK,
                sequence_id=self.next_sequence(),
                timestamp_us=now_us,
                payload={"recent_ticks": recent_ticks},
            )
        )

        # 4. Certificate Feed (recent)
        recent_certs = [c.as_dict() for c in self.certificate_feed.get_recent_entries(20)]
        events.append(
            TelemetryEvent(
                event_type=TelemetryEventType.CERTIFICATE_EMITTED,
                sequence_id=self.next_sequence(),
                timestamp_us=now_us,
                payload={
                    "recent_certificates": recent_certs,
                    "merkle_root": self.certificate_feed.get_merkle_root(),
                },
            )
        )

        return events

    def generate_synthetic_tick(self) -> TelemetryEvent:
        """Generate synthetic solver ticker step for demonstration/testing streams.

        Two properties this owes the rest of the system, both learned the hard
        way. It draws from a **seeded** generator, so a demo replays identically
        rather than showing different numbers to every viewer; and every latency
        it produces is recorded as `synthetic=True`, so it cannot be aggregated
        into a percentile that gets reported as measured performance.
        """
        now_us = time.time_ns() // 1_000
        solvers = [
            ("L0", "L0UnitsChecker", "mass_kg > 0"),
            ("L1", "L1IntervalPropagation", "velocity_m_s <= 100.0"),
            ("L2", "L2SMTSolver", "thrust_N / mass_kg == accel_m_s2"),
            ("L3", "L3MonteCarloSampler", "failure_prob < 0.001"),
        ]
        rng = self._rng
        lvl, name, expr = rng.choice(solvers)
        states = [SolverState.PROPAGATING, SolverState.CHECKING_SAT, SolverState.CORE_EXTRACTION, SolverState.SOLVED_UNSAT]
        st = rng.choice(states)
        step_num = rng.randint(1, 150)
        lat_us = rng.uniform(12.5, 450.0)

        tick_evt = self.solver_ticker.emit_tick(
            solver_id=f"solver-{rng.randint(100, 999)}",
            checker_level=lvl,
            solver_name=name,
            proposition_expr=expr,
            state=st,
            step_number=step_num,
            step_latency_us=lat_us,
            clauses_evaluated=rng.randint(5, 80),
            active_bounds={"mass_kg": "[10.0, 50.0]", "accel_m_s2": "[0.0, 9.81]"},
            unsat_core_size=2 if st == SolverState.SOLVED_UNSAT else 0,
            residual_error=0.0,
            log_line=f"[{lvl}] {name} tick at step {step_num}: state={st.value} lat={lat_us:.1f}us",
        )

        # Record latency in the monitor, flagged. Without the flag this line
        # laundered `random.uniform(12.5, 450.0)` into the reported p50/p99/
        # jitter of a category indistinguishable from a real measurement.
        self.latency_monitor.record_us(f"{lvl.lower()}_solver_us", lat_us, synthetic=True)

        return TelemetryEvent(
            event_type=TelemetryEventType.SOLVER_TICK,
            sequence_id=self.next_sequence(),
            timestamp_us=now_us,
            payload=tick_evt.as_dict(),
        )

    def sse_stream(self, interval_sec: float = 1.0, max_events: Optional[int] = None) -> Generator[str, None, None]:
        """Generator yielding SSE formatted strings continuously."""
        count = 0
        while max_events is None or count < max_events:
            for evt in self.generate_snapshot_events():
                yield evt.to_sse()
                count += 1
                if max_events is not None and count >= max_events:
                    break
            time.sleep(interval_sec)
