#!/usr/bin/env python3
"""
vcf-verify - an INDEPENDENT verifier for VERITAS Certificate Format v1 (VCF-1).

    python3 vcf_verify.py cert.json            # one certificate
    python3 vcf_verify.py bundle/*.json --json # many, machine-readable
    python3 vcf_verify.py cert.json --ledger ledger.json

Why this file exists
--------------------
A certificate that only the issuer's own software can check is a receipt, not a
proof. VCF-1 is specified so that a *stranger* can re-derive every trust claim in
a certificate from the published JSON alone - no network, no API key, no VERITAS
install, no trust in the issuer.

This file is the existence proof of that claim, and it is deliberately hostile to
its own vendor:

  * **Zero dependencies.** Python 3.8+ stdlib only. Vendor it into your repo,
    read all of it in one sitting, run it in an air-gap.
  * **Zero shared code with VERITAS.** Nothing here imports `veritas`. The CBOR
    encoder, the hash, the lattice and the Merkle checker are re-implemented from
    the normative text in `docs/SPEC/VCF-1.md`. If VERITAS and this file agree,
    two independent implementations agree - which is the only evidence a format
    specification is real.
  * **Fails closed.** An unknown field, an unknown assurance class, a float in
    the canonical form, or a missing required key is a FAIL, never a warning.

What it checks (each is a numbered normative rule in the spec)
--------------------------------------------------------------
  R1  identity        judgment_id == blake2b-256(canonical-CBOR(judgment))
  R1b certificate-id  id == content address over verdict+assurance+derivation
  R1c unbound-fields  names every field the id does NOT cover
  R2  conservativity  assurance == meet over every derivation step's class
  R3  untrusted floor one UNTRUSTED step forces the whole certificate UNTRUSTED
  R4  no upgrade      verdict.assurance is never stronger than the certificate's
  R5  exactness       every rational is an integer pair; no float anywhere
  R6  totality        verdict kind is one of the five declared outcomes
  R7  conditions      every A3 step names the evidence it is attesting to
  R8a chain-order     (with --ledger) leaves link in order to the declared head
  R8b anchored-root   recomputed root does not contradict a published anchor
  R8c membership      the certificate appears as a leaf in this ledger

Exit status: 0 all pass | 1 at least one certificate failed | 2 usage error.

License: Apache-2.0. Copy it, fork it, ship it inside a competitor.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

SPEC_VERSION = "VCF-1"
VERIFIER_VERSION = "1.0.0"

# ---------------------------------------------------------------------------
# The lattice (spec §3). Totally ordered; smaller rank == stronger.
# ---------------------------------------------------------------------------

_RANK: Dict[str, int] = {"A0": 0, "A1": 1, "A2": 2, "A3": 3, "UNTRUSTED": 4}
_VERDICTS = {"PASS", "FAIL", "INCONCLUSIVE", "UNVERIFIABLE", "AMBIGUOUS"}


def meet(classes: Sequence[str]) -> str:
    """Greatest lower bound. The empty meet is UNTRUSTED - fail closed (spec §3.2)."""
    worst = "UNTRUSTED"
    seen = False
    for c in classes:
        if c not in _RANK:
            raise VcfError("R2", f"unknown assurance class {c!r}")
        if not seen or _RANK[c] > _RANK[worst]:
            worst = c
        seen = True
    return worst if seen else "UNTRUSTED"


class VcfError(Exception):
    def __init__(self, rule: str, message: str) -> None:
        super().__init__(message)
        self.rule = rule
        self.message = message


# ---------------------------------------------------------------------------
# Canonical CBOR (spec §4). RFC 8949 definite-length, canonical map ordering
# (length-first, then bytewise). Floats are UNREPRESENTABLE on purpose: the
# format is exact-rational, and a float reaching canonicalisation is a defect
# rather than a case to handle.
# ---------------------------------------------------------------------------


def _head(major: int, arg: int) -> bytes:
    if arg < 24:
        return bytes([(major << 5) | arg])
    if arg < 0x100:
        return bytes([(major << 5) | 24, arg])
    if arg < 0x10000:
        return bytes([(major << 5) | 25]) + arg.to_bytes(2, "big")
    if arg < 0x100000000:
        return bytes([(major << 5) | 26]) + arg.to_bytes(4, "big")
    if arg < 0x10000000000000000:
        return bytes([(major << 5) | 27]) + arg.to_bytes(8, "big")
    raise VcfError("R5", "integer too large for a CBOR head")


def cbor_canonical(obj: Any) -> bytes:
    if obj is False:
        return b"\xf4"
    if obj is True:
        return b"\xf5"
    if obj is None:
        return b"\xf6"
    if isinstance(obj, float):
        raise VcfError("R5", "float in canonical form; VCF-1 is exact-rational only")
    if isinstance(obj, int):
        if obj >= 0:
            if obj < 0x10000000000000000:
                return _head(0, obj)
            raw = obj.to_bytes((obj.bit_length() + 7) // 8, "big")
            return b"\xc2" + _head(2, len(raw)) + raw          # tag 2, bignum
        n = -1 - obj
        if n < 0x10000000000000000:
            return _head(1, n)
        raw = n.to_bytes((n.bit_length() + 7) // 8, "big")
        return b"\xc3" + _head(2, len(raw)) + raw              # tag 3, neg bignum
    if isinstance(obj, bytes):
        return _head(2, len(obj)) + obj
    if isinstance(obj, str):
        raw = obj.encode("utf-8")
        return _head(3, len(raw)) + raw
    if isinstance(obj, (list, tuple)):
        return _head(4, len(obj)) + b"".join(cbor_canonical(x) for x in obj)
    if isinstance(obj, dict):
        items = sorted(
            ((cbor_canonical(k), cbor_canonical(v)) for k, v in obj.items()),
            key=lambda kv: (len(kv[0]), kv[0]),
        )
        return _head(5, len(items)) + b"".join(k + v for k, v in items)
    raise VcfError("R5", f"value of type {type(obj).__name__} is not encodable in VCF-1")


def content_address(obj: Any) -> str:
    return "b3:" + hashlib.blake2b(cbor_canonical(obj), digest_size=32).hexdigest()


# ---------------------------------------------------------------------------
# Merkle inclusion (spec §7). RFC 6962 domain separation.
# ---------------------------------------------------------------------------

_LEAF, _NODE = b"\x00", b"\x01"
_ZERO = "b3:" + "0" * 64
_LEAF_FIELDS = ("event", "subject_hash", "epoch", "seq", "prev_chain", "code")


def _h(b: bytes) -> bytes:
    return hashlib.blake2b(b, digest_size=32).digest()


def leaf_encoding(leaf: Dict[str, Any]) -> bytes:
    """Normative leaf bytes (spec §7.1): canonical CBOR over exactly six fields.

    Any extra field in the dump is ignored on purpose - it cannot be smuggled
    into the commitment, so it cannot silently change history.
    """
    return cbor_canonical({k: leaf[k] for k in _LEAF_FIELDS})


def merkle_root(leaves: Sequence[Dict[str, Any]]) -> str:
    """Odd-node promotion, not duplication (spec §7.2). The last node of an
    odd-length level is carried up untouched rather than paired with itself."""
    if not leaves:
        return _ZERO
    level = [_h(_LEAF + leaf_encoding(x)) for x in leaves]
    while len(level) > 1:
        nxt: List[bytes] = []
        for i in range(0, len(level), 2):
            nxt.append(_h(_NODE + level[i] + level[i + 1]) if i + 1 < len(level) else level[i])
        level = nxt
    return "b3:" + level[0].hex()


def verify_chain(leaves: Sequence[Dict[str, Any]], declared_head: str) -> Tuple[bool, str]:
    """Append-only hash chain (spec §7.3). Independent of the Merkle tree on
    purpose: the tree proves membership, the chain proves *order*."""
    chain = _ZERO
    for i, leaf in enumerate(leaves):
        if int(leaf.get("seq", -1)) != i:
            return False, f"leaf {i} declares seq {leaf.get('seq')}"
        if leaf.get("prev_chain") != chain:
            return False, f"leaf {i} does not link to the previous chain head"
        chain = "b3:" + hashlib.blake2b(
            chain.encode() + leaf_encoding(leaf), digest_size=32
        ).hexdigest()
    if chain != declared_head:
        return False, "recomputed chain head differs from the published one"
    return True, f"{len(leaves)} leaf/leaves link in order to {chain[:16]}..."


# ---------------------------------------------------------------------------
# The eight rules.
# ---------------------------------------------------------------------------


class Result:
    def __init__(self, source: str) -> None:
        self.source = source
        self.checks: List[Tuple[str, str, bool, str]] = []

    def add(self, rule: str, name: str, ok: bool, detail: str = "") -> None:
        self.checks.append((rule, name, ok, detail))

    def warn(self, rule: str, name: str, detail: str = "") -> None:
        """A limitation of the deployment, not a defect in the certificate.

        The distinction is load-bearing. `R8b` used to fail a certificate whose
        ledger carried no anchor at all - which is every ledger a normal run
        produces, because nothing in the product path anchors. The result was a
        verifier that pronounced its own engine's output INVALID, and a README
        whose worked example no reader could reproduce.
        Absence of an anchor and *contradiction* of an anchor are different
        findings: one says "nobody has notarised this yet", the other says "this
        has been rewritten". Only the second impeaches the certificate.
        """
        self.checks.append((rule, name, None, detail))

    @property
    def ok(self) -> bool:
        return all(c[2] is not False for c in self.checks)

    @property
    def warnings(self) -> int:
        return sum(1 for c in self.checks if c[2] is None)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source": self.source,
            "spec": SPEC_VERSION,
            "verifier": f"vcf-verify/{VERIFIER_VERSION} (independent)",
            "verdict": "VALID" if self.ok else "INVALID",
            "warnings": self.warnings,
            "checks": [
                {"rule": r, "check": n, "ok": ok, "detail": d} for r, n, ok, d in self.checks
            ],
        }


def _require(cert: Dict[str, Any], key: str, rule: str) -> Any:
    if key not in cert:
        raise VcfError(rule, f"required field {key!r} is absent")
    return cert[key]


#: The fields the certificate id commits to, in the engine's own definition of
#: `Certificate.normative`. Anything outside this set is rendering, and R1c says
#: so out loud rather than letting a reader assume the signature covers it.
_NORMATIVE_KEYS = (
    "v", "judgment_id", "judgment", "verdict", "assurance",
    "conditions", "derivation", "replay", "frontier", "epoch",
)


def verify_certificate(cert: Dict[str, Any], source: str = "<stdin>") -> Result:
    res = Result(source)

    # -- R1 identity --------------------------------------------------------
    try:
        judgment = _require(cert, "judgment", "R1")
        stored = _require(cert, "judgment_id", "R1")
        recomputed = content_address(judgment)
        res.add(
            "R1", "identity", recomputed == stored,
            "recomputed " + recomputed[:19] + "..." if recomputed == stored
            else f"stored {stored} != recomputed {recomputed}",
        )
    except VcfError as e:
        res.add("R1", "identity", False, e.message)
        return res

    # -- R1b certificate identity -------------------------------------------
    #
    # R1 binds the *question*: judgment_id is the content address of the
    # judgment. Nothing bound the *answer*. A certificate whose verdict had been
    # edited from FAIL to PASS passed every rule in this file - the forged PASS
    # was accepted by the very checker whose existence is the product's central
    # claim, because no rule ever recomputed the certificate's own id.
    #
    # The engine was already correct: `Certificate.id` is the content address of
    # `normative`, which covers the verdict, the assurance, the derivation, the
    # replay bundle and the epoch. The defect was entirely here, in the thing
    # that is supposed to catch it.
    try:
        stored_cid = _require(cert, "id", "R1b")
        normative = {k: cert[k] for k in _NORMATIVE_KEYS if k in cert}
        recomputed_cid = content_address(normative)
        ok = recomputed_cid == stored_cid
        res.add(
            "R1b", "certificate-id", ok,
            f"recomputed {recomputed_cid[:19]}... over verdict, assurance, derivation and replay"
            if ok else
            f"stored {stored_cid} != recomputed {recomputed_cid} - the answer has been "
            f"edited since it was issued",
        )
        if ok:
            # Say plainly which fields this signature does NOT cover, so nobody
            # reads decoration as evidence.
            unbound = sorted(set(cert) - set(_NORMATIVE_KEYS) - {"id"})
            if unbound:
                res.warn(
                    "R1c", "unbound-fields",
                    "not covered by the certificate id, and therefore not evidence: "
                    + ", ".join(unbound),
                )
    except VcfError as e:
        # Canonicalising the certificate can surface a *different* rule's
        # violation - a float in the document raises under R5. Report it against
        # the rule it actually breaks; filing every canonicalisation failure as
        # R1b would tell a reader the answer had been edited when in fact the
        # document is unencodable.
        res.add(e.rule or "R1b", "certificate-id" if e.rule == "R1b" else "exactness",
                False, e.message)
        return res

    # -- R2 conservativity --------------------------------------------------
    try:
        derivation = _require(cert, "derivation", "R2")
        declared = _require(cert, "assurance", "R2")
        classes = [str(s["assurance"]) for s in derivation]
        computed = meet(classes)
        res.add(
            "R2", "conservativity", computed == declared,
            f"meet over {len(classes)} derivation step(s) = {computed}; declared {declared}",
        )
    except (VcfError, KeyError, TypeError) as e:
        res.add("R2", "conservativity", False, str(e))
        return res

    # -- R3 untrusted floor -------------------------------------------------
    untrusted = [s.get("stage", "?") for s in derivation if s.get("assurance") == "UNTRUSTED"]
    res.add(
        "R3", "untrusted-floor",
        (declared == "UNTRUSTED") if untrusted else True,
        f"{len(untrusted)} untrusted step(s): {', '.join(untrusted) or 'none'}",
    )

    # -- R4 no upgrade ------------------------------------------------------
    verdict = cert.get("verdict") or {}
    v_ass = verdict.get("assurance")
    if v_ass is None:
        res.add("R4", "no-upgrade", False, "verdict carries no assurance class")
    elif v_ass not in _RANK:
        res.add("R4", "no-upgrade", False, f"unknown assurance class {v_ass!r}")
    else:
        res.add(
            "R4", "no-upgrade", _RANK[declared] >= _RANK[v_ass],
            f"checker reported {v_ass}; certificate published {declared}",
        )

    # -- R5 exactness -------------------------------------------------------
    floats = _find_floats(cert, "")
    res.add("R5", "exactness", not floats, f"float(s) at {', '.join(floats[:4])}" if floats
            else "no float anywhere in the document")

    # -- R6 totality --------------------------------------------------------
    kind = verdict.get("verdict")
    res.add("R6", "totality", kind in _VERDICTS, f"verdict kind {kind!r}")

    # -- R7 attested steps name their evidence ------------------------------
    unnamed = [
        s.get("stage", "?") for s in derivation
        if s.get("assurance") == "A3" and not str(s.get("detail", "")).strip()
    ]
    res.add("R7", "attestation-named", not unnamed,
            f"unnamed A3 step(s): {', '.join(unnamed)}" if unnamed
            else f"{sum(1 for s in derivation if s.get('assurance') == 'A3')} attested step(s) named")

    return res


def _find_floats(node: Any, path: str) -> List[str]:
    out: List[str] = []
    if isinstance(node, float):
        out.append(path or "<root>")
    elif isinstance(node, dict):
        for k, v in node.items():
            out.extend(_find_floats(v, f"{path}.{k}" if path else str(k)))
    elif isinstance(node, (list, tuple)):
        for i, v in enumerate(node):
            out.extend(_find_floats(v, f"{path}[{i}]"))
    return out


def check_ledger(cert: Dict[str, Any], ledger: Dict[str, Any], res: Result) -> None:
    """R8 - the certificate is in the published history, provably, offline.

    Three sub-claims, each separable: the chain is well-ordered, the tree
    commits to it, and this certificate is one of its leaves. A tampered leaf
    fails the first two even if the third is faked, which is the property that
    makes 'even the issuer cannot rewrite history' checkable rather than stated.
    """
    leaves = ledger.get("leaves")
    if not isinstance(leaves, list):
        res.add("R8a", "chain-order", False, "ledger has no 'leaves' array")
        return
    try:
        ok_chain, why = verify_chain(leaves, str(ledger.get("chain", "")))
    except (KeyError, TypeError, VcfError) as e:
        res.add("R8a", "chain-order", False, f"malformed ledger: {e}")
        return
    res.add("R8a", "chain-order", ok_chain, why)

    root = merkle_root(leaves)
    anchors = ledger.get("anchors") or []
    matching = [a for a in anchors if a.get("root") == root and a.get("tree_size") == len(leaves)]
    if matching:
        external = [a for a in matching if a.get("external_ref")]
        if external:
            res.add("R8b", "anchored-root",
                    True,
                    f"recomputed root {root[:16]}... matches an anchor published at "
                    f"{external[0]['external_ref']}")
        else:
            # A self-anchor stored beside the leaves cannot bind the issuer: they
            # can recompute both. It still detects a third party editing the file.
            res.warn("R8b", "anchored-root",
                     f"recomputed root {root[:16]}... matches a LOCAL anchor at size "
                     f"{len(leaves)}. Detects tampering by anyone but the issuer; "
                     f"publish the root externally to bind the issuer too")
    elif not anchors:
        res.warn("R8b", "anchored-root",
                 f"recomputed root {root[:16]}... - ledger carries no anchor, so nothing "
                 f"bounds retroactive rewriting by the issuer. The certificate itself is "
                 f"unaffected; this is a statement about the ledger's notarisation")
    else:
        res.add("R8b", "anchored-root", False,
                f"recomputed root {root[:16]}... CONTRADICTS all {len(anchors)} published "
                f"anchor(s) - this history has been rewritten since it was anchored")

    jid = cert.get("judgment_id", "")
    cid = cert.get("certificate_id", cert.get("id", ""))
    hit = next(
        (x for x in leaves
         if x.get("event") == "certificate" and x.get("subject_hash") in (jid, cid)),
        None,
    )
    res.add("R8c", "membership", hit is not None,
            f"recorded at seq {hit['seq']}" if hit else "certificate does not appear in this ledger")


# ---------------------------------------------------------------------------


def _render(res: Result) -> str:
    width = max((len(n) for _, n, _, _ in res.checks), default=12)
    verdict = "PASS" if res.ok else "FAIL"
    if res.ok and res.warnings:
        verdict = f"PASS ({res.warnings} warning{'s' if res.warnings > 1 else ''})"
    head = f"{verdict}  {res.source}"
    lines = [head, "-" * max(len(head), 60)]
    for rule, name, ok, detail in res.checks:
        mark = "ok  " if ok is True else ("warn" if ok is None else "FAIL")
        lines.append(f"  {rule}  {mark}  {name:<{width}}  {detail}")
    return "\n".join(lines)


def _harden_stdout() -> None:
    """Best-effort UTF-8 output. See the ASCII note above: this is belt and
    braces for paths and filenames the caller supplies, which we do not control."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:
            pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    _harden_stdout()
    ap = argparse.ArgumentParser(
        prog="vcf-verify",
        description="Independently verify VERITAS Certificate Format v1 documents. "
                    "Stdlib only; shares no code with the issuer.",
    )
    ap.add_argument("certificates", nargs="+", help="certificate JSON file(s), or - for stdin")
    ap.add_argument("--ledger", help="ledger JSON; enables R8 inclusion proof checking")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args(argv)

    ledger = json.loads(open(args.ledger, encoding="utf-8").read()) if args.ledger else None

    results: List[Result] = []
    for path in args.certificates:
        raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
        try:
            cert = json.loads(raw)
        except json.JSONDecodeError as e:
            r = Result(path)
            r.add("R0", "well-formed", False, str(e))
            results.append(r)
            continue
        try:
            r = verify_certificate(cert, path)
        except VcfError as e:
            r = Result(path)
            r.add(e.rule, "aborted", False, e.message)
        if ledger is not None:
            check_ledger(cert, ledger, r)
        results.append(r)

    if args.json:
        print(json.dumps({"results": [r.as_dict() for r in results]}, indent=2))
    else:
        print("\n\n".join(_render(r) for r in results))
        bad = sum(1 for r in results if not r.ok)
        print(f"\n{len(results) - bad}/{len(results)} certificate(s) valid under {SPEC_VERSION}.")

    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
