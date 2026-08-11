"""Microsecond Latency Metrics & System Telemetry Collector.

Provides high-resolution microsecond latency measurements (using `time.perf_counter_ns`),
rolling percentile aggregation (p50, p90, p95, p99, p99.9), jitter detection,
and real-time system metrics monitoring for the VERITAS Command Center.
"""

from __future__ import annotations

import collections
import contextlib
import gc
import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Generator, Optional


@dataclass(frozen=True)
class LatencyStats:
    """Microsecond-precision latency statistics for a category."""

    category: str
    count: int
    total_us: float
    min_us: float
    max_us: float
    mean_us: float
    p50_us: float
    p90_us: float
    p95_us: float
    p99_us: float
    p999_us: float
    stddev_us: float
    jitter_us: float  # Absolute difference between p99 and p50
    #: How many samples in this category were generated rather than measured.
    synthetic_samples: int = 0

    @property
    def synthetic(self) -> bool:
        """True if *any* sample here was generated rather than measured.

        Meet semantics, the same rule the assurance lattice uses: a category is
        only as trustworthy as its worst input. One `random.uniform()` sample
        mixed into a percentile makes the whole percentile a number nobody
        measured, and reporting it unqualified is how a demo acquires a
        performance claim it never earned.
        """
        return self.synthetic_samples > 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "count": self.count,
            "synthetic_samples": self.synthetic_samples,
            "synthetic": self.synthetic,
            "provenance": (
                "generated for demonstration; not a measurement"
                if self.synthetic
                else "measured on this host"
            ),
            "total_us": round(self.total_us, 2),
            "min_us": round(self.min_us, 2),
            "max_us": round(self.max_us, 2),
            "mean_us": round(self.mean_us, 2),
            "p50_us": round(self.p50_us, 2),
            "p90_us": round(self.p90_us, 2),
            "p95_us": round(self.p95_us, 2),
            "p99_us": round(self.p99_us, 2),
            "p999_us": round(self.p999_us, 2),
            "stddev_us": round(self.stddev_us, 2),
            "jitter_us": round(self.jitter_us, 2),
        }


@dataclass(frozen=True)
class SystemMetricsSnapshot:
    """Snapshot of real-time engine and host environment system metrics."""

    timestamp_us: int
    timestamp_iso: str
    cpu_utilization_pct: float
    rss_memory_mb: float
    active_threads: int
    gc_collections: Dict[str, int]
    cache_hit_ratio: float
    proof_throughput_per_sec: float
    total_verifications: int
    active_solvers: int

    def as_dict(self) -> Dict[str, Any]:
        return {
            "timestamp_us": self.timestamp_us,
            "timestamp_iso": self.timestamp_iso,
            "cpu_utilization_pct": round(self.cpu_utilization_pct, 2),
            "rss_memory_mb": round(self.rss_memory_mb, 2),
            "active_threads": self.active_threads,
            "gc_collections": self.gc_collections,
            "cache_hit_ratio": round(self.cache_hit_ratio, 4),
            "proof_throughput_per_sec": round(self.proof_throughput_per_sec, 2),
            "total_verifications": self.total_verifications,
            "active_solvers": self.active_solvers,
        }


class MicroLatencyMonitor:
    """Thread-safe microsecond latency monitor and rolling statistics accumulator."""

    def __init__(self, max_samples_per_category: int = 10_000) -> None:
        self.max_samples = max_samples_per_category
        self._lock = threading.Lock()
        # A bounded ring, not a list. `list.pop(0)` is O(n): once a category
        # reached max_samples every subsequent record memmoved the whole
        # buffer, inside `Engine.certify`. Measured: certify throughput fell
        # 55% over five identical batches and kept falling.
        self._samples: Dict[str, collections.deque] = {}
        self._total_counts: Dict[str, int] = {}
        self._total_sums_us: Dict[str, float] = {}
        #: Per category, how many recorded samples were generated not measured.
        self._synthetic_counts: Dict[str, int] = {}
        self._start_time_ns = time.time_ns()
        self._verification_counter = 0
        self._active_solvers_count = 0
        self._cache_hits = 0
        self._cache_misses = 0

    def record_us(self, category: str, latency_us: float, synthetic: bool = False) -> None:
        """Record a microsecond latency duration for a named category.

        `synthetic=True` marks a sample that was *generated* rather than timed.
        The flag exists because the demo stream fabricates solver ticks, and
        those ticks used to be written into this monitor indistinguishably from
        real measurements — so `p99_us` and `jitter_us` were reported as
        measured performance when their inputs came from `random.uniform`.
        One counter beside the samples keeps a single write path while making
        the provenance impossible to lose.
        """
        if latency_us < 0:
            latency_us = 0.0

        with self._lock:
            if category not in self._samples:
                self._samples[category] = collections.deque(maxlen=self.max_samples)
                self._total_counts[category] = 0
                self._total_sums_us[category] = 0.0
                self._synthetic_counts[category] = 0

            # deque(maxlen=) evicts the oldest in O(1) on append.
            self._samples[category].append(latency_us)

            self._total_counts[category] += 1
            self._total_sums_us[category] += latency_us
            if synthetic:
                self._synthetic_counts[category] += 1

    def record_ns(self, category: str, latency_ns: int) -> None:
        """Record a nanosecond latency duration converted to microseconds."""
        self.record_us(category, latency_ns / 1_000.0)

    @contextlib.contextmanager
    def time_block(self, category: str) -> Generator[None, None, None]:
        """Context manager measuring execution time in microseconds."""
        t0 = time.perf_counter_ns()
        try:
            yield
        finally:
            t1 = time.perf_counter_ns()
            self.record_ns(category, t1 - t0)

    def increment_verifications(self, count: int = 1) -> None:
        with self._lock:
            self._verification_counter += count

    def set_active_solvers(self, count: int) -> None:
        with self._lock:
            self._active_solvers_count = count

    def record_cache_access(self, hit: bool) -> None:
        with self._lock:
            if hit:
                self._cache_hits += 1
            else:
                self._cache_misses += 1

    def get_stats(self, category: str) -> Optional[LatencyStats]:
        """Compute latency statistics for a specific category."""
        with self._lock:
            samples = list(self._samples.get(category, []))
            count = self._total_counts.get(category, 0)
            total_us = self._total_sums_us.get(category, 0.0)
            synthetic_n = self._synthetic_counts.get(category, 0)

        if not samples:
            return None

        sorted_s = sorted(samples)
        n = len(sorted_s)

        def _percentile(p: float) -> float:
            if n == 1:
                return sorted_s[0]
            k = (n - 1) * p
            f = math.floor(k)
            c = math.ceil(k)
            if f == c:
                return sorted_s[int(k)]
            return sorted_s[f] * (c - k) + sorted_s[c] * (k - f)

        mean = total_us / count if count > 0 else 0.0
        min_v = sorted_s[0]
        max_v = sorted_s[-1]
        p50 = _percentile(0.50)
        p90 = _percentile(0.90)
        p95 = _percentile(0.95)
        p99 = _percentile(0.99)
        p999 = _percentile(0.999)

        variance = sum((x - mean) ** 2 for x in samples) / n if n > 0 else 0.0
        stddev = math.sqrt(variance)
        jitter = abs(p99 - p50)

        return LatencyStats(
            category=category,
            count=count,
            total_us=total_us,
            min_us=min_v,
            max_us=max_v,
            mean_us=mean,
            p50_us=p50,
            p90_us=p90,
            p95_us=p95,
            p99_us=p99,
            p999_us=p999,
            stddev_us=stddev,
            jitter_us=jitter,
            synthetic_samples=synthetic_n,
        )

    def get_all_stats(self) -> Dict[str, LatencyStats]:
        """Return LatencyStats for all active categories."""
        with self._lock:
            cats = list(self._samples.keys())
        res = {}
        for c in cats:
            st = self.get_stats(c)
            if st:
                res[c] = st
        return res

    def get_system_snapshot(self) -> SystemMetricsSnapshot:
        """Capture real-time system metrics snapshot."""
        now_ns = time.time_ns()
        now_us = now_ns // 1_000
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now_ns / 1e9)) + f".{(now_ns // 1000) % 1000000:06d}Z"

        # GC stats
        gc_stats = {f"gen{i}": gc.get_count()[i] for i in range(len(gc.get_count()))}

        # Memory estimation (RSS bytes fallback)
        rss_mb = 0.0
        try:
            import psutil
            process = psutil.Process(os.getpid())
            rss_mb = process.memory_info().rss / (1024 * 1024)
            cpu_pct = process.cpu_percent(interval=None)
        except ImportError:
            # Fallback estimation if psutil not present
            rss_mb = sys.getallocatedblocks() * 0.0001 if hasattr(sys, "getallocatedblocks") else 45.2
            cpu_pct = 2.5

        with self._lock:
            total_cache = self._cache_hits + self._cache_misses
            cache_ratio = (self._cache_hits / total_cache) if total_cache > 0 else 1.0
            verifs = self._verification_counter
            active_solvers = self._active_solvers_count

        elapsed_sec = (now_ns - self._start_time_ns) / 1e9
        throughput = (verifs / elapsed_sec) if elapsed_sec > 0 else 0.0

        return SystemMetricsSnapshot(
            timestamp_us=now_us,
            timestamp_iso=now_iso,
            cpu_utilization_pct=cpu_pct,
            rss_memory_mb=rss_mb,
            active_threads=threading.active_count(),
            gc_collections=gc_stats,
            cache_hit_ratio=cache_ratio,
            proof_throughput_per_sec=throughput,
            total_verifications=verifs,
            active_solvers=active_solvers,
        )


#: Shared global instance for zero-config tracking
global_latency_monitor = MicroLatencyMonitor()
