"""Unit & Integration tests for the Telemetry Engine.

Verifies real-time stream generators, solver execution tickers, microsecond latency metrics,
and real-time proof certificate feeds.
"""

from __future__ import annotations

import time
from veritas.celv import parse_prop
from veritas.engine import Engine
from veritas.judgment.model import Judgment, Kind
from veritas.telemetry import (
    CertificateStreamFeed,
    MicroLatencyMonitor,
    SolverState,
    SolverStepEvent,
    SolverTicker,
    SystemMetricsSnapshot,
    TelemetryStreamGenerator,
    global_certificate_feed,
    global_latency_monitor,
    global_solver_ticker,
)
from veritas.api.telemetry import (
    generate_simulated_tick,
    get_certificate_feed,
    get_metrics,
    get_solver_ticker,
    get_telemetry_snapshot,
)


def test_micro_latency_monitor_percentiles():
    mon = MicroLatencyMonitor(max_samples_per_category=100)
    # Record known sample series (10 to 100)
    for v in range(10, 101, 10):
        mon.record_us("test_cat", float(v))

    st = mon.get_stats("test_cat")
    assert st is not None
    assert st.count == 10
    assert st.min_us == 10.0
    assert st.max_us == 100.0
    assert st.mean_us == 55.0
    assert st.p50_us == 55.0
    assert st.jitter_us >= 0.0

    dict_repr = st.as_dict()
    assert dict_repr["category"] == "test_cat"
    assert dict_repr["count"] == 10


def test_micro_latency_monitor_timer_context():
    mon = MicroLatencyMonitor()
    with mon.time_block("block_test"):
        time.sleep(0.001)  # ~1ms

    st = mon.get_stats("block_test")
    assert st is not None
    assert st.count == 1
    assert st.mean_us >= 500.0  # Should be at least ~500 microseconds


def test_system_metrics_snapshot():
    mon = MicroLatencyMonitor()
    mon.increment_verifications(5)
    mon.record_cache_access(True)
    mon.record_cache_access(False)

    snap = mon.get_system_snapshot()
    assert isinstance(snap, SystemMetricsSnapshot)
    assert snap.total_verifications >= 5
    assert snap.cache_hit_ratio == 0.5
    assert "timestamp_iso" in snap.as_dict()


def test_solver_ticker_emission():
    ticker = SolverTicker(max_history=50)
    events_received = []

    def subscriber(evt: SolverStepEvent):
        events_received.append(evt)

    ticker.subscribe(subscriber)

    evt = ticker.emit_tick(
        solver_id="L2.smt",
        checker_level="L2",
        solver_name="L2SMTChecker",
        proposition_expr="x + y > 0",
        state=SolverState.CORE_EXTRACTION,
        step_number=42,
        step_latency_us=120.5,
        clauses_evaluated=10,
        active_bounds={"x": "[0, 10]"},
        unsat_core_size=2,
        log_line="SMT core extracted",
    )

    assert len(events_received) == 1
    assert events_received[0].solver_id == "L2.smt"
    assert events_received[0].state == SolverState.CORE_EXTRACTION

    recent = ticker.get_recent_ticks()
    assert len(recent) == 1
    assert recent[0].sequence_id == evt.sequence_id


def test_certificate_stream_feed_merkle_root():
    feed = CertificateStreamFeed(max_history=20)
    
    e1 = feed.emit_certificate(
        cert_id="cert-001",
        judgment_kind="CONSISTENCY",
        verdict="PASS",
        assurance_level="A0",
        proposition_reading="Reading 1",
        replay_bundle_hash="hash1",
        generation_latency_us=45.2,
    )
    
    e2 = feed.emit_certificate(
        cert_id="cert-002",
        judgment_kind="SATISFACTION",
        verdict="PASS",
        assurance_level="A1",
        proposition_reading="Reading 2",
        replay_bundle_hash="hash2",
        generation_latency_us=88.1,
    )

    assert e1.sequence_id == 1
    assert e2.sequence_id == 2
    assert len(feed.get_recent_entries()) == 2
    assert feed.get_merkle_root() != ""
    assert len(feed.get_merkle_root()) == 64  # SHA-256 hex string


def test_telemetry_stream_generator_sse_and_ndjson():
    gen = TelemetryStreamGenerator()
    evts = gen.generate_snapshot_events()
    assert len(evts) >= 4  # System, Latency, Ticker, Certificates

    sse_str = evts[0].to_sse()
    assert sse_str.startswith("event: system_metrics\ndata: {")
    assert sse_str.endswith("\n\n")

    ndjson_str = evts[0].to_ndjson()
    assert "system_metrics" in ndjson_str
    assert ndjson_str.endswith("\n")


def test_engine_publishes_no_telemetry_by_default():
    """The verdict path does not pay for the dashboard.

    Telemetry costs a lock and a percentile sample per check, and profiled at
    23% of `certify` before the feed was made lazy. `veritas ci` in a pull
    request is the hot path and no buyer consumes any of it, so the default is
    off and the demo opts in.
    """
    from veritas.telemetry import global_certificate_feed as feed

    before = len(feed.get_recent_entries(limit=10_000))
    Engine().certify(Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("1.0 <= 2.0")))
    assert len(feed.get_recent_entries(limit=10_000)) == before, (
        "a default Engine emitted onto the certificate feed"
    )


def test_engine_telemetry_integration():
    engine = Engine(telemetry=True)
    p = parse_prop("10.0 <= 20.0")
    j = Judgment(kind=Kind.CONSISTENCY, proposition=p)
    
    cert = engine.certify(j)
    assert cert.verdict.kind.value == "PASS"

    # Verify telemetry recorded events
    recent_ticks = global_solver_ticker.get_recent_ticks()
    assert len(recent_ticks) > 0

    recent_certs = global_certificate_feed.get_recent_entries()
    assert len(recent_certs) > 0
    assert recent_certs[-1].cert_id == cert.id

    lat_stats = global_latency_monitor.get_all_stats()
    assert "engine_certify_us" in lat_stats


def test_telemetry_api_handlers():
    snap = get_telemetry_snapshot()
    assert snap["ok"] is True
    assert "events" in snap

    metrics = get_metrics()
    assert "system" in metrics
    assert "latency_metrics" in metrics

    ticks = get_solver_ticker()
    assert "ticks" in ticks

    feed = get_certificate_feed()
    assert "merkle_root" in feed
    assert "certificates" in feed

    sim_tick = generate_simulated_tick()
    assert "solver_id" in sim_tick
    assert "step_latency_us" in sim_tick


# ---------------------------------------------------------------------------
# Provenance: a generated number may never be reported as a measured one
# ---------------------------------------------------------------------------


def test_a_measured_category_is_not_flagged_synthetic():
    mon = MicroLatencyMonitor()
    mon.record_us("real_us", 12.0)
    mon.record_us("real_us", 18.0)
    st = mon.get_stats("real_us")
    assert st.synthetic is False
    assert st.synthetic_samples == 0
    assert st.as_dict()["provenance"] == "measured on this host"


def test_one_synthetic_sample_taints_the_whole_category():
    """Meet semantics, the same rule the assurance lattice uses.

    A percentile computed over nine timings and one `random.uniform` is not a
    measurement, and reporting it unqualified is how a demo acquires a
    performance claim nobody earned.
    """
    mon = MicroLatencyMonitor()
    for _ in range(9):
        mon.record_us("mixed_us", 10.0)
    mon.record_us("mixed_us", 999.0, synthetic=True)
    st = mon.get_stats("mixed_us")
    assert st.synthetic is True
    assert st.synthetic_samples == 1
    assert st.count == 10
    assert "not a measurement" in st.as_dict()["provenance"]


def test_the_demo_stream_cannot_launder_generated_latency_into_metrics():
    """The regression this whole flag exists for.

    `generate_synthetic_tick` writes into the same monitor the API reports, so
    without the flag `p99_us` and `jitter_us` were fabricated numbers wearing a
    measurement's name.
    """
    from veritas.telemetry.metrics import MicroLatencyMonitor as _M
    from veritas.telemetry.solver_ticker import SolverTicker as _T
    from veritas.telemetry.stream import TelemetryStreamGenerator as _G

    mon = _M()
    gen = _G(latency_monitor=mon, solver_ticker=_T())
    for _ in range(5):
        gen.generate_synthetic_tick()

    stats = mon.get_all_stats()
    assert stats, "the synthetic tick recorded nothing at all"
    for cat, st in stats.items():
        assert st.synthetic, f"{cat} carries generated samples but is not flagged"


def test_the_metrics_endpoint_declares_contamination_at_the_top_level():
    """A consumer rendering one headline number must have to ignore a field."""
    generate_simulated_tick()
    m = get_metrics()
    assert m["contains_synthetic"] is True
    assert m["synthetic_categories"]
    assert "not measurements" in m["note"]


def test_the_synthetic_stream_is_reproducible():
    """The demo shows every viewer the same numbers, and replays.

    Module-global `random` made the one nondeterministic thing in this
    repository the demo itself — in a codebase whose Monte Carlo sampler draws
    from a counter-based hash precisely so a seed reproduces anywhere forever.
    """
    from veritas.telemetry.metrics import MicroLatencyMonitor as _M
    from veritas.telemetry.solver_ticker import SolverTicker as _T
    from veritas.telemetry.stream import TelemetryStreamGenerator as _G

    def run():
        g = _G(latency_monitor=_M(), solver_ticker=_T())
        return [g.generate_synthetic_tick().payload["step_latency_us"] for _ in range(6)]

    assert run() == run()


# ---------------------------------------------------------------------------
# Scaling: the feed must not make certification quadratic
# ---------------------------------------------------------------------------


def test_emitting_a_certificate_does_not_recompute_the_merkle_root():
    """Structural form of the performance bug, so it cannot come back quietly.

    `emit_certificate` used to rebuild the whole tree on every call. Profiling
    put it at 23% of `Engine.certify` and rising, because `_leaf_hashes` was
    unbounded — the cost of issuing certificate N grew with N.
    """
    feed = CertificateStreamFeed(max_history=100)
    for i in range(25):
        feed.emit_certificate(
            cert_id=f"c-{i}", judgment_kind="CONSISTENCY", verdict="PASS",
            assurance_level="A0", proposition_reading="r",
            replay_bundle_hash=f"h{i}", generation_latency_us=1.0,
        )
    # No emission may have paid for a root.
    assert feed._root_cache is None, "the root was computed during emission"

    root = feed.get_merkle_root()
    assert len(root) == 64
    assert feed._root_cache == root, "the root was not memoised after a read"

    # A further emission invalidates, and only a read pays again.
    feed.emit_certificate(
        cert_id="c-final", judgment_kind="CONSISTENCY", verdict="PASS",
        assurance_level="A0", proposition_reading="r",
        replay_bundle_hash="hf", generation_latency_us=1.0,
    )
    assert feed._root_cache is None


def test_feed_rings_are_bounded():
    """Unbounded leaf accumulation is what made the recomputation grow forever."""
    feed = CertificateStreamFeed(max_history=10)
    for i in range(50):
        feed.emit_certificate(
            cert_id=f"c-{i}", judgment_kind="CONSISTENCY", verdict="PASS",
            assurance_level="A0", proposition_reading="r",
            replay_bundle_hash=f"h{i}", generation_latency_us=1.0,
        )
    assert len(feed._history) == 10
    assert len(feed._leaf_hashes) == 10
    assert feed._history.maxlen == 10, "history must be a bounded ring, not a list"


def test_latency_samples_are_a_bounded_ring():
    """`list.pop(0)` is O(n); the monitor sits inside `Engine.certify`."""
    mon = MicroLatencyMonitor(max_samples_per_category=16)
    for i in range(200):
        mon.record_us("c", float(i))
    assert len(mon._samples["c"]) == 16
    assert mon._samples["c"].maxlen == 16
    # Totals still reflect every sample ever seen, not just the retained window.
    assert mon.get_stats("c").count == 200


def test_certification_throughput_does_not_degrade_with_uptime():
    """A coarse guard on the shape of the cost, not on absolute speed.

    Bound is deliberately loose (2x) so ordinary machine noise cannot fail the
    build; a reintroduced quadratic showed +55% over five batches and kept
    climbing, which this catches with room to spare.
    """
    import time as _t

    from veritas.celv import parse_prop
    from veritas.engine import Engine
    from veritas.judgment.model import Judgment, Kind

    def batch(n: int = 120) -> float:
        e = Engine()
        js = [Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop(f"x{i} <= {i}[kg]"))
              for i in range(n)]
        t0 = _t.perf_counter()
        for j in js:
            e.certify(j, record=False)
        return _t.perf_counter() - t0

    first = min(batch() for _ in range(2))
    for _ in range(6):
        batch()
    later = min(batch() for _ in range(2))

    assert later < first * 2.0, (
        f"certification slowed {later / first:.1f}x after sustained use — "
        f"something in the telemetry path is accumulating per certificate"
    )
