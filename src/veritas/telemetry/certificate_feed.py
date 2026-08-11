"""Real-Time Proof Certificate Generation Feed.

Streams proof certificate emissions, maintains live SHA-256 Merkle root state,
and tags certificate streams with assurance levels (A0, A1, A2, A3) and replay digests.
"""

from __future__ import annotations

import collections
import hashlib
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional, Sequence


@dataclass(frozen=True)
class CertificateStreamEntry:
    """Stream entry for a newly issued proof certificate."""

    sequence_id: int
    cert_id: str
    judgment_kind: str
    verdict: str
    assurance_level: str  # "A0", "A1", "A2", "A3"
    proposition_reading: str
    merkle_leaf_hash: str
    current_merkle_root: str
    replay_bundle_hash: str
    generation_latency_us: float
    timestamp_us: int
    timestamp_iso: str
    conservativity_verified: bool

    def as_dict(self) -> Dict[str, Any]:
        return {
            "sequence_id": self.sequence_id,
            "cert_id": self.cert_id,
            "judgment_kind": self.judgment_kind,
            "verdict": self.verdict,
            "assurance_level": self.assurance_level,
            "proposition_reading": self.proposition_reading,
            "merkle_leaf_hash": self.merkle_leaf_hash,
            "current_merkle_root": self.current_merkle_root,
            "replay_bundle_hash": self.replay_bundle_hash,
            "generation_latency_us": round(self.generation_latency_us, 2),
            "timestamp_us": self.timestamp_us,
            "timestamp_iso": self.timestamp_iso,
            "conservativity_verified": self.conservativity_verified,
        }


class CertificateStreamFeed:
    """Live certificate emission feed and incremental Merkle accumulator."""

    def __init__(self, max_history: int = 500) -> None:
        self.max_history = max_history
        self._lock = threading.Lock()
        self._sequence_counter = 0
        # Both bounded rings. `list.pop(0)` is O(n) per insert, and
        # `_leaf_hashes` was not bounded at all — so the Merkle recomputation
        # below got monotonically more expensive for the life of the process.
        self._history: collections.deque = collections.deque(maxlen=max_history)
        self._leaf_hashes: collections.deque = collections.deque(maxlen=max_history)
        #: Memoised root; `None` means "a leaf arrived since the last read".
        self._root_cache: Optional[str] = None
        self._subscribers: List[Callable[[CertificateStreamEntry], None]] = []

    def subscribe(self, callback: Callable[[CertificateStreamEntry], None]) -> None:
        with self._lock:
            if callback not in self._subscribers:
                self._subscribers.append(callback)

    def unsubscribe(self, callback: Callable[[CertificateStreamEntry], None]) -> None:
        with self._lock:
            if callback in self._subscribers:
                self._subscribers.remove(callback)

    def _compute_merkle_root(self, hashes: Sequence[str]) -> str:
        """Compute SHA-256 Merkle root from leaf hashes.

        **This is not the ledger.** `judgment/ledger.py` holds the real
        tamper-evident Merkle tree — the one the VCF-1 conformance rules R8a and
        R8b check, over blake2b, with an anchored root. This is a display value
        for a live feed, and it is deliberately never presented as evidence.
        Two Merkle implementations is one more than a verification product
        should have; this one survives only because it is off the trust path.

        It is computed **lazily**. Recomputing on every emission made it O(n)
        per certificate and O(n²) over a run: profiling put it at 23% of
        `Engine.certify` and climbing. Nothing consumes a per-emission root, so
        nothing pays for one.
        """
        if not hashes:
            return hashlib.sha256(b"VERITAS_EMPTY_TREE").hexdigest()
        
        current = list(hashes)
        while len(current) > 1:
            if len(current) % 2 != 0:
                current.append(current[-1])
            nxt = []
            for i in range(0, len(current), 2):
                combined = (current[i] + current[i + 1]).encode("utf-8")
                nxt.append(hashlib.sha256(combined).hexdigest())
            current = nxt
        return current[0]

    def emit_certificate(
        self,
        cert_id: str,
        judgment_kind: str,
        verdict: str,
        assurance_level: str,
        proposition_reading: str,
        replay_bundle_hash: str,
        generation_latency_us: float,
        conservativity_verified: bool = True,
    ) -> CertificateStreamEntry:
        """Emit a proof certificate entry onto the streaming feed."""
        now_ns = time.time_ns()
        now_us = now_ns // 1_000
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now_ns / 1e9)) + f".{(now_us % 1000000):06d}Z"

        leaf_content = f"{cert_id}:{judgment_kind}:{verdict}:{assurance_level}:{replay_bundle_hash}:{now_us}"
        leaf_hash = hashlib.sha256(leaf_content.encode("utf-8")).hexdigest()

        with self._lock:
            self._sequence_counter += 1
            seq = self._sequence_counter

            self._leaf_hashes.append(leaf_hash)
            self._root_cache = None  # a leaf arrived; the cached root is stale
            merkle_root = ""  # resolved on read, see `_resolved`

            entry = CertificateStreamEntry(
                sequence_id=seq,
                cert_id=cert_id,
                judgment_kind=judgment_kind,
                verdict=verdict,
                assurance_level=assurance_level,
                proposition_reading=proposition_reading,
                merkle_leaf_hash=leaf_hash,
                current_merkle_root=merkle_root,
                replay_bundle_hash=replay_bundle_hash,
                generation_latency_us=generation_latency_us,
                timestamp_us=now_us,
                timestamp_iso=now_iso,
                conservativity_verified=conservativity_verified,
            )

            self._history.append(entry)  # deque(maxlen=) evicts in O(1)

            subs = list(self._subscribers)

        for cb in subs:
            try:
                cb(entry)
            except Exception:
                pass

        return entry

    def get_recent_entries(self, limit: int = 50) -> List[CertificateStreamEntry]:
        """Recent entries, each carrying the root as of this read.

        The root is filled in here rather than at emission because that is the
        only moment anyone needs it, and computing it per emission is what made
        the feed quadratic.
        """
        with self._lock:
            root = self._root()
            recent = list(self._history)[-limit:]
        return [replace(e, current_merkle_root=root) for e in recent]

    def _root(self) -> str:
        """Memoised root. Caller must hold the lock."""
        if self._root_cache is None:
            self._root_cache = self._compute_merkle_root(self._leaf_hashes)
        return self._root_cache

    def get_merkle_root(self) -> str:
        with self._lock:
            return self._root()


#: Shared global certificate feed instance
global_certificate_feed = CertificateStreamFeed()
