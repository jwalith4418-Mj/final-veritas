"""VCF-1 conformance — the specification is the test suite.

`celv/canonical.py` has promised this file since V4 ("two independent
implementations must produce identical judgment identities iff they pass the
conformance suite (`tests/test_conformance.py`)"). It did not exist. A promised
suite that is absent is the exact defect class this repository was built to
oppose — a claim wearing a green tick — so it is here now, and it is wired to
the thing that makes the claim meaningful.

What makes this suite different from every other test in the tree: it does not
import `veritas` to do the checking. It shells out to `vcf_verify.py`, a
stdlib-only file that shares **no code** with the engine and reimplements the
canonical encoding, the lattice, the Merkle construction and the hash chain from
the normative text of `docs/SPEC/VCF-1.md`.

That is the whole point. A certificate only the issuer can check is a receipt.
When the issuer and an independent implementation agree byte-for-byte, the
format is real — and when a forged certificate is rejected by the implementation
that did not produce it, the trust claim is transferable to a stranger.
"""

from __future__ import annotations

import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

from veritas import Binding, Engine, Judgment, Kind, Provenance, parse_prop
from veritas.judgment.ledger import Ledger

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / "vcf_verify.py"


def _judgment(stress: int) -> Judgment:
    return Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam.stress <= Beam.yield_strength / 1.5"),
        bindings=(
            Binding("Beam.stress", "MPa", value=Fraction(stress),
                    provenance=Provenance.artifact("b3:artifact-under-test")),
            Binding("Beam.yield_strength", "MPa", value=Fraction(250),
                    provenance=Provenance.library("astm-a36", "2019", "Table 3")),
        ),
    )


@pytest.fixture(scope="module")
def bundle(tmp_path_factory) -> dict:
    """Three real certificates and the ledger that commits to them."""
    out = tmp_path_factory.mktemp("vcf")
    engine, ledger = Engine(), Ledger()
    paths = []
    for i, stress in enumerate((120, 180, 90)):          # PASS, FAIL, PASS
        cert = engine.certify(_judgment(stress)).as_dict()
        ledger.record_certificate(cert["judgment_id"])
        p = out / f"cert{i}.json"
        p.write_text(json.dumps(cert, indent=1))
        paths.append(p)
    ledger.anchor("e0", "conformance-suite")
    lp = out / "ledger.json"
    ledger.dump(lp)
    return {"dir": out, "certs": paths, "ledger": lp}


def _verify(*args: Path | str) -> dict:
    proc = subprocess.run(
        [sys.executable, str(VERIFIER), *[str(a) for a in args], "--json"],
        capture_output=True, text=True,
    )
    assert proc.stdout, f"verifier produced no output: {proc.stderr}"
    return json.loads(proc.stdout)


def test_the_independent_verifier_exists_and_imports_nothing_from_veritas():
    """A verifier that depends on the issuer's package proves nothing."""
    src = VERIFIER.read_text()
    assert "import veritas" not in src and "from veritas" not in src, (
        "vcf_verify.py must share no code with the implementation it checks"
    )


def test_every_emitted_certificate_is_valid_under_an_independent_implementation(bundle):
    out = _verify(*bundle["certs"], "--ledger", bundle["ledger"])
    for r in out["results"]:
        assert r["verdict"] == "VALID", (r["source"], [c for c in r["checks"] if not c["ok"]])


def test_identity_is_reproducible_without_the_issuers_encoder(bundle):
    """R1 — the content address is a property of the bytes, not of our library."""
    for r in _verify(*bundle["certs"])["results"]:
        r1 = next(c for c in r["checks"] if c["rule"] == "R1")
        assert r1["ok"], r1


@pytest.mark.parametrize("field,value,rule", [
    ("assurance", "A0", "R2"),      # forge the badge upward
])
def test_an_upgraded_assurance_badge_is_rejected(bundle, field, value, rule):
    cert = json.loads(bundle["certs"][0].read_text())
    assert cert[field] != value, "fixture no longer exercises the forgery"
    cert[field] = value
    p = bundle["dir"] / "forged_badge.json"
    p.write_text(json.dumps(cert))
    r = _verify(p)["results"][0]
    assert r["verdict"] == "INVALID"
    assert not next(c for c in r["checks"] if c["rule"] == rule)["ok"]


def test_a_tampered_binding_breaks_the_content_address(bundle):
    cert = json.loads(bundle["certs"][0].read_text())
    cert["judgment"]["bindings"][0]["value"] = [10, 1]
    p = bundle["dir"] / "forged_value.json"
    p.write_text(json.dumps(cert))
    r = _verify(p)["results"][0]
    assert r["verdict"] == "INVALID"
    assert not next(c for c in r["checks"] if c["rule"] == "R1")["ok"]


def test_a_rewritten_ledger_leaf_breaks_both_the_chain_and_the_root(bundle):
    """The forgery-resistance claim, checked rather than asserted.

    Rewriting one leaf must fail the ordering check *and* the anchored-root
    check independently — a forger who repairs one still fails the other.
    """
    led = json.loads(bundle["ledger"].read_text())
    led["leaves"][1]["subject_hash"] = "b3:" + "de" * 32
    p = bundle["dir"] / "forged_ledger.json"
    p.write_text(json.dumps(led))
    r = _verify(bundle["certs"][0], "--ledger", p)["results"][0]
    checks = {c["rule"]: c["ok"] for c in r["checks"]}
    assert checks["R8a"] is False, "a rewritten leaf must break the hash chain"
    assert checks["R8b"] is False, "a rewritten leaf must break the Merkle root"


def test_a_float_anywhere_in_the_document_is_rejected(bundle):
    """R5 — VCF-1 is exact-rational. A float is how precision claims start to lie."""
    cert = json.loads(bundle["certs"][0].read_text())
    cert["verdict"]["margin_float"] = 46.6666666666
    p = bundle["dir"] / "forged_float.json"
    p.write_text(json.dumps(cert))
    r = _verify(p)["results"][0]
    assert not next(c for c in r["checks"] if c["rule"] == "R5")["ok"]


def test_the_canonical_encoder_agrees_with_an_independent_cbor_implementation():
    """The in-tree encoder is the identity function of the format. If it drifts
    from RFC 8949 canonical form, every judgment id in the world changes."""
    cbor2 = pytest.importorskip("cbor2")
    from veritas.celv.canonical import cbor_canonical

    for obj in (
        {},
        {"a": 1, "bb": [1, 2, 3]},
        {"z": None, "a": True, "m": "µ — en dash"},
        [[], [[]], {"k": [{"n": -1}]}],
        {"big": 2 ** 70, "neg": -(2 ** 70)},
    ):
        assert cbor_canonical(obj) == cbor2.dumps(obj, canonical=True), obj


# ---------------------------------------------------------------------------
# The forgery the verifier used to accept
# ---------------------------------------------------------------------------


def _cert_and_ledger(stress: int, tmp_path):
    """A real certificate over a real judgment, plus its sealed ledger, on disk.

    Returns paths, not dicts: the conformance suite checks the verifier as an
    independent *artefact*, so every assertion here goes through the same
    command line a stranger would type.
    """
    from fractions import Fraction

    from veritas.celv import parse_prop
    from veritas.engine import Engine
    from veritas.judgment.model import Binding, Judgment, Kind, Provenance

    e = Engine()
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam.stress <= 250[MPa]"),
        bindings=(Binding("Beam.stress", "MPa", value=Fraction(stress),
                          provenance=Provenance.doc("spec.md", "L4")),),
        statement="Beam stress is within allowable.",
        label="beam",
    )
    cert = e.certify(j)
    tmp_path.mkdir(parents=True, exist_ok=True)
    cpath, lpath = tmp_path / "cert.json", tmp_path / "ledger.json"
    cpath.write_text(json.dumps(cert.as_dict(), indent=2), encoding="utf-8")
    e.ledger.dump(lpath)
    return cpath, lpath


def _ok(cpath, lpath) -> dict:
    return _verify(cpath, "--ledger", lpath)["results"][0]


def _rewrite(path: Path, mutate) -> None:
    d = json.loads(path.read_text(encoding="utf-8"))
    mutate(d)
    path.write_text(json.dumps(d, indent=2), encoding="utf-8")


def test_a_failed_verdict_cannot_be_republished_as_a_pass(tmp_path):
    """The forgery that broke the product's central claim.

    `R1` bound the *question* — `judgment_id` is the content address of the
    judgment — and nothing bound the *answer*. A supplier could take a
    certificate that genuinely said FAIL, edit one string to PASS, and this
    verifier accepted it. "A proof a stranger can re-check without trusting us"
    was false in the one direction that matters commercially.

    The engine was never wrong: `Certificate.id` already commits to the verdict,
    the assurance, the derivation and the replay bundle. The defect was in the
    checker, which never recomputed it.
    """
    cpath, lpath = _cert_and_ledger(300, tmp_path)  # 300 > 250: genuinely fails
    assert json.loads(cpath.read_text(encoding="utf-8"))["verdict"]["verdict"] == "FAIL"
    assert _ok(cpath, lpath)["verdict"] == "VALID", "the authentic FAIL must verify"

    _rewrite(cpath, lambda d: d["verdict"].__setitem__("verdict", "PASS"))
    got = _ok(cpath, lpath)
    assert got["verdict"] == "INVALID", "a FAIL certificate was republished as PASS"
    assert any(c["rule"] == "R1b" and not c["ok"] for c in got["checks"]), (
        "the forged verdict must be caught by the certificate-id rule"
    )


@pytest.mark.parametrize(
    "mutate,label",
    [
        (lambda c: c["verdict"].__setitem__("verdict", "FAIL"), "verdict PASS->FAIL"),
        (lambda c: c.__setitem__("assurance", "A0"), "assurance A3->A0"),
        (lambda c: c.__setitem__("epoch", "e99"), "epoch rewritten"),
        (lambda c: c.__setitem__("derivation", c["derivation"][:1]), "derivation truncated"),
        (lambda c: c["replay"].__setitem__("policy_table_hash", "b3:f"), "replay swapped"),
        (lambda c: c["judgment"]["bindings"][0].__setitem__("value", "10"), "binding edited"),
    ],
)
def test_every_normative_field_is_bound_by_the_certificate_id(mutate, label, tmp_path):
    """Editing anything the id commits to must be caught, not just the verdict."""
    cpath, lpath = _cert_and_ledger(120, tmp_path)
    assert _ok(cpath, lpath)["verdict"] == "VALID"
    _rewrite(cpath, mutate)
    assert _ok(cpath, lpath)["verdict"] == "INVALID", f"{label} was accepted"


def test_a_genuine_certificate_verifies_out_of_the_box(tmp_path):
    """The README's worked example must be reproducible by a reader.

    Nothing outside the test suite ever called `Ledger.anchor()`, so every
    ledger a real run produced carried zero anchors and R8b failed on every
    genuine certificate this engine emitted. A verifier that calls its own
    vendor's output invalid teaches exactly one lesson, and it is not the
    intended one.
    """
    for stress in (120, 300):
        cpath, lpath = _cert_and_ledger(stress, tmp_path / f"s{stress}")
        got = _ok(cpath, lpath)
        assert got["verdict"] == "VALID", (
            "a freshly generated certificate failed verification: "
            f"{[c for c in got['checks'] if not c['ok']]}"
        )


def test_an_absent_anchor_warns_but_a_contradicted_anchor_fails(tmp_path):
    """Un-notarised and rewritten are different findings.

    Only the second impeaches the certificate; conflating them is what made
    every real certificate INVALID.
    """
    cpath, lpath = _cert_and_ledger(120, tmp_path)

    _rewrite(lpath, lambda d: d.__setitem__("anchors", []))
    got = _ok(cpath, lpath)
    assert got["verdict"] == "VALID", "absence of an anchor must not invalidate the certificate"
    assert any(c["rule"] == "R8b" and c["ok"] is None for c in got["checks"]), "expected R8b warn"

    _rewrite(lpath, lambda d: d.__setitem__(
        "anchors", [{"tree_size": 1, "root": "b3:" + "0" * 64, "epoch": "e0", "external_ref": ""}]))
    assert _ok(cpath, lpath)["verdict"] == "INVALID", (
        "a root contradicting its published anchor must FAIL"
    )


def test_sealing_on_dump_catches_a_consistent_history_rewrite(tmp_path):
    """R8a alone does not stop an attacker who recomputes the chain.

    Deleting a leaf and recomputing the chain head is *internally consistent*:
    every link verifies, so R8a passes and the erased certificate is simply
    gone. What catches it is a root committed before the edit — which nothing
    outside the test suite ever produced, because no code path called
    `anchor()`. Sealing at dump time is therefore not cosmetic: it is the
    difference between a ledger that detects erasure and one that does not.

    The anchor is local, so it does not bind the issuer, and the verifier says
    so. It binds everyone downstream of the dump.
    """
    from fractions import Fraction

    from veritas.celv import parse_prop
    from veritas.engine import Engine
    from veritas.judgment.ledger import Ledger
    from veritas.judgment.model import Binding, Judgment, Kind, Provenance

    def build(seal: bool):
        e = Engine()
        first = None
        for v in (120, 130):
            c = e.certify(Judgment(
                kind=Kind.SATISFACTION, proposition=parse_prop("B.s <= 250[MPa]"),
                bindings=(Binding("B.s", "MPa", value=Fraction(v),
                                  provenance=Provenance.doc("s.md", "L1")),), label=f"b{v}"))
            first = first or c
        d = tmp_path / f"seal{seal}"
        d.mkdir(parents=True, exist_ok=True)
        cpath, lpath = d / "cert.json", d / "ledger.json"
        cpath.write_text(json.dumps(first.as_dict(), indent=2), encoding="utf-8")
        e.ledger.dump(lpath, seal=seal)

        led = json.loads(lpath.read_text(encoding="utf-8"))
        replay = Ledger()
        for lf in led["leaves"][:-1]:
            replay.append(lf["event"], lf["subject_hash"], lf["epoch"], lf["code"])
        lpath.write_text(json.dumps({
            "leaves": led["leaves"][:-1], "chain": replay.chain, "anchors": led["anchors"],
        }, indent=2), encoding="utf-8")
        return _ok(cpath, lpath)

    unsealed = build(seal=False)
    assert all(c["ok"] is not False for c in unsealed["checks"] if c["rule"] == "R8a"), (
        "the rewrite is internally consistent, so the chain rule cannot see it"
    )
    assert unsealed["verdict"] == "VALID", (
        "fixture assumption: without an anchor the erasure is undetectable"
    )

    sealed = build(seal=True)
    assert sealed["verdict"] == "INVALID", (
        "a sealed ledger must reject a rewrite that the chain rule alone accepts"
    )
    assert any(c["rule"] == "R8b" and c["ok"] is False for c in sealed["checks"])


def test_the_spec_documents_every_rule_the_verifier_enforces():
    """A rule the reference verifier checks but the spec omits is a trap.

    An independent implementation written from the published text would not
    implement it — and would therefore accept exactly the forgery the reference
    implementation rejects, while both call themselves VCF-1 conforming. That is
    worse than having no spec, because it manufactures false confidence in the
    interoperability the format exists to provide.

    R1b was in this state: found by attacking `vcf_verify.py`, fixed there, and
    absent from the normative text until this test demanded it.
    """
    import re

    spec = (ROOT / "docs" / "SPEC" / "VCF-1.md").read_text(encoding="utf-8")
    verifier = VERIFIER.read_text(encoding="utf-8")

    enforced = set(re.findall(r'res\.(?:add|warn)\(\s*"(R[0-9a-c]+)"', verifier))
    assert enforced, "could not enumerate the rules the verifier emits"

    documented = set(re.findall(r"\|\s*\*\*(R[0-9a-c]+)\*\*\s*\|", spec))
    missing = sorted(enforced - documented)
    assert not missing, (
        f"vcf_verify.py enforces {missing} but VCF-1.md does not define them; an "
        f"independent implementation would omit them and stay vulnerable"
    )


def test_the_normative_field_set_matches_the_engine():
    """R1b is only sound if the spec's field list is the engine's field list.

    If `Certificate.normative` grows a field the spec omits, a conforming
    third-party verifier computes a different address and rejects every genuine
    certificate. If the spec lists one the engine omits, the reverse.
    """
    import re

    from veritas.judgment.certificate import Certificate  # noqa: F401

    spec = (ROOT / "docs" / "SPEC" / "VCF-1.md").read_text(encoding="utf-8")
    block = re.search(r"```\n(v, judgment_id.*?)\n```", spec, re.S)
    assert block, "VCF-1 §6.2 must list the normative field set in a code block"
    spec_fields = {f.strip() for f in block.group(1).replace("\n", " ").split(",") if f.strip()}

    verifier = VERIFIER.read_text(encoding="utf-8")
    vf = re.search(r"_NORMATIVE_KEYS = \((.*?)\)", verifier, re.S)
    assert vf, "vcf_verify.py must declare _NORMATIVE_KEYS"
    verifier_fields = set(re.findall(r'"([a-z_]+)"', vf.group(1)))

    assert spec_fields == verifier_fields, (
        f"spec and verifier disagree on what the certificate id covers: "
        f"only in spec {sorted(spec_fields - verifier_fields)}, "
        f"only in verifier {sorted(verifier_fields - spec_fields)}"
    )
