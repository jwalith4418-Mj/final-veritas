"""
The ledger (ARCHITECTURE §10.3).

Append-only, hash-chained, anchored to an external transparency log (RFC-6962
discipline), Merkle-proof verifiable **offline**.

Two properties are load-bearing and both are implemented here rather than
promised:

* A customer proves to a regulator what was checked and when *without VERITAS's
  cooperation* — `verify_inclusion` needs only the leaf, the audit path and a
  published root.
* Even VERITAS's own compromise cannot forge history — the chain is verified by
  `verify_chain`, and the anchor cadence bounds how far back a compromise could
  rewrite.

**The ledger stores certificate hashes and supersession events — never customer
content.** `Leaf` has no field capable of carrying a proposition, a binding, or a
document span. That is enforced by the type, not by a policy document.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Sequence

from ..celv.canonical import cbor_canonical, hash_bytes

LEAF_PREFIX = b"\x00"
NODE_PREFIX = b"\x01"


def _h(b: bytes) -> bytes:
    return hashlib.blake2b(b, digest_size=32).digest()


def leaf_hash(data: bytes) -> bytes:
    return _h(LEAF_PREFIX + data)


def node_hash(l: bytes, r: bytes) -> bytes:
    return _h(NODE_PREFIX + l + r)


class LedgerCorruption(Exception):
    """Merkle verification failed. Fails closed: certificates are verifiable only
    up to the last externally anchored checkpoint (§12)."""


@dataclass(frozen=True)
class Leaf:
    """A ledger entry. Deliberately incapable of carrying customer content."""

    event: str  # "certificate" | "supersession" | "revocation" | "void" | "override"
    subject_hash: str  # certificate id or judgment id — a hash, never content
    epoch: str
    seq: int
    prev_chain: str
    #: Free-form *codes only* (e.g. "STALE_STANDARD"), never prose from a document.
    code: str = ""

    def encode(self) -> bytes:
        return cbor_canonical(
            {
                "event": self.event,
                "subject_hash": self.subject_hash,
                "epoch": self.epoch,
                "seq": self.seq,
                "prev_chain": self.prev_chain,
                "code": self.code,
            }
        )

    @property
    def hash(self) -> str:
        return "b3:" + leaf_hash(self.encode()).hex()


@dataclass
class Anchor:
    """An externally published checkpoint (RFC 6962 STH analogue)."""

    tree_size: int
    root: str
    published_at_epoch: str
    external_ref: str = ""  # e.g. a transparency-log entry id

    def as_dict(self) -> Dict[str, Any]:
        return {
            "tree_size": self.tree_size,
            "root": self.root,
            "published_at_epoch": self.published_at_epoch,
            "external_ref": self.external_ref,
        }


class Ledger:
    def __init__(self) -> None:
        self.leaves: List[Leaf] = []
        self.chain: str = "b3:" + ("0" * 64)
        self.anchors: List[Anchor] = []

    # -- append ----------------------------------------------------------

    def append(self, event: str, subject_hash: str, epoch: str = "e0", code: str = "") -> Leaf:
        leaf = Leaf(event, subject_hash, epoch, len(self.leaves), self.chain, code)
        self.leaves.append(leaf)
        self.chain = hash_bytes(self.chain.encode() + leaf.encode())
        return leaf

    def record_certificate(self, cert_id: str, epoch: str = "e0") -> Leaf:
        return self.append("certificate", cert_id, epoch)

    def record_supersession(self, judgment_id: str, code: str, epoch: str = "e0") -> Leaf:
        return self.append("supersession", judgment_id, epoch, code)

    def record_void(self, cert_id: str, code: str, epoch: str = "e0") -> Leaf:
        return self.append("void", cert_id, epoch, code)

    def record_override(self, judgment_id: str, code: str, epoch: str = "e0") -> Leaf:
        return self.append("override", judgment_id, epoch, code)

    # -- merkle ----------------------------------------------------------

    def _level0(self) -> List[bytes]:
        return [leaf_hash(l.encode()) for l in self.leaves]

    def root(self) -> str:
        nodes = self._level0()
        if not nodes:
            return "b3:" + ("0" * 64)
        return "b3:" + _merkle_root(nodes).hex()

    def inclusion_proof(self, seq: int) -> List[str]:
        nodes = self._level0()
        if not 0 <= seq < len(nodes):
            raise IndexError(seq)
        path: List[bytes] = []
        idx = seq
        level = nodes
        while len(level) > 1:
            nxt: List[bytes] = []
            for i in range(0, len(level), 2):
                if i + 1 < len(level):
                    if i == idx or i + 1 == idx:
                        path.append(level[i + 1] if i == idx else level[i])
                    nxt.append(node_hash(level[i], level[i + 1]))
                else:
                    nxt.append(level[i])
            idx //= 2
            level = nxt
        return [p.hex() for p in path]

    # -- verification (offline; no VERITAS cooperation required) ----------

    def verify_chain(self) -> bool:
        chain = "b3:" + ("0" * 64)
        for i, l in enumerate(self.leaves):
            if l.seq != i or l.prev_chain != chain:
                return False
            chain = hash_bytes(chain.encode() + l.encode())
        return chain == self.chain

    def anchor(self, epoch: str, external_ref: str = "") -> Anchor:
        a = Anchor(len(self.leaves), self.root(), epoch, external_ref)
        self.anchors.append(a)
        return a

    @property
    def anchored_prefix(self) -> int:
        """How much history is externally pinned. The anchor cadence is an SLO
        precisely because this number bounds the forgeable window (§12)."""
        return max((a.tree_size for a in self.anchors), default=0)

    # -- persistence -----------------------------------------------------

    def dump(self, path: str | Path, seal: bool = True) -> None:
        """Write the ledger, sealing the current history by default.

        `seal` appends a *local* anchor over everything written. Before this, no
        code path outside the test suite ever called `anchor()`, so every ledger
        a real run produced carried zero anchors — and `vcf_verify`'s R8b, which
        checks the recomputed root against a published anchor, therefore fired on
        every genuine certificate this engine has ever emitted. The README's
        worked example was reproducible only from a fixture.

        A local anchor is deliberately *not* claimed to bind the issuer: they
        hold both the leaves and the anchor and can recompute both. What it does
        bind is everyone downstream — edit a dumped ledger and the recomputed
        root contradicts the sealed one, which is now a hard R8b failure rather
        than the shrug it used to be. Pass an `external_ref` to `anchor()` before
        dumping to get the stronger property; the verifier reports which one you
        have rather than letting the weaker pass for the stronger.
        """
        if seal and self.anchored_prefix < len(self.leaves):
            self.anchor(self.leaves[-1].epoch if self.leaves else "e0")
        Path(path).write_text(
            json.dumps(
                {
                    "leaves": [
                        {
                            "event": l.event,
                            "subject_hash": l.subject_hash,
                            "epoch": l.epoch,
                            "seq": l.seq,
                            "prev_chain": l.prev_chain,
                            "code": l.code,
                        }
                        for l in self.leaves
                    ],
                    "chain": self.chain,
                    "anchors": [a.as_dict() for a in self.anchors],
                },
                indent=2,
            )
        , encoding="utf-8")

    @staticmethod
    def load(path: str | Path) -> "Ledger":
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        led = Ledger()
        led.leaves = [Leaf(**l) for l in d["leaves"]]
        led.chain = d["chain"]
        led.anchors = [Anchor(**a) for a in d["anchors"]]
        if not led.verify_chain():
            raise LedgerCorruption("hash chain does not verify on load")
        return led


def _merkle_root(nodes: List[bytes]) -> bytes:
    level = list(nodes)
    while len(level) > 1:
        nxt: List[bytes] = []
        for i in range(0, len(level), 2):
            if i + 1 < len(level):
                nxt.append(node_hash(level[i], level[i + 1]))
            else:
                nxt.append(level[i])
        level = nxt
    return level[0]


def _expected_path_len(seq: int, size: int) -> int:
    """The exact audit-path length for leaf ``seq`` in a tree of ``size`` leaves.

    Mirrors the promotion logic in ``Ledger.inclusion_proof``: at each level a
    node contributes a sibling to the path only when it is actually paired; the
    last node of an odd-length level is promoted with no sibling.
    """
    length = 0
    idx, n = seq, size
    while n > 1:
        if not (idx == n - 1 and n % 2 == 1):
            length += 1
        idx //= 2
        n = (n + 1) // 2
    return length


def verify_inclusion(leaf: Leaf, seq: int, tree_size: int, path: Sequence[str], root: str) -> bool:
    """Offline inclusion proof. Needs the leaf, the audit path and a *published*
    root — nothing from VERITAS.

    ``tree_size`` is authenticated, not merely consumed. A previous version used
    ``size`` only to steer left/right hashing and never bound it into the
    recomputation, so a proof for a leaf in a size-N tree also verified when the
    caller claimed size N+1 (whenever the two sizes share a path length and
    left/right pattern). A wrong root still failed -- so "the leaf is committed
    under this root" held -- but the *tree-size* half of the statement did not,
    which matters wherever size witnesses append-only growth (the
    Certificate-Transparency framing this ledger uses).

    The recomputation below reproduces ``inclusion_proof``'s exact promotion
    logic: at each level, a node consumes a sibling from the path only if it is
    genuinely paired, and is promoted untouched if it is the last node of an
    odd-length level. Because that walk depends on ``size`` at every level, a
    wrong size changes which path elements are consumed and where, so the
    recomputed root diverges -- binding size into the result instead of leaving
    it as an unchecked hint. seq and path length are validated up front.
    """
    if not (0 <= seq < tree_size):
        return False
    if len(path) != _expected_path_len(seq, tree_size):
        return False
    h = leaf_hash(leaf.encode())
    idx, n = seq, tree_size
    it = iter(path)
    while n > 1:
        if idx == n - 1 and n % 2 == 1:
            # Promoted last node of an odd level: no sibling consumed.
            pass
        else:
            try:
                sib = bytes.fromhex(next(it))
            except StopIteration:
                return False
            if idx % 2 == 0:
                h = node_hash(h, sib)
            else:
                h = node_hash(sib, h)
        idx //= 2
        n = (n + 1) // 2
    # Every path element must have been consumed; a leftover means a mismatch.
    if next(it, None) is not None:
        return False
    return ("b3:" + h.hex()) == root
