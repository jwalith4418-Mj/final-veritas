"""
L5 — external solver artifacts. The A3 promise, and its edges.

L5 answers exactly one question: *does the number in the report match the number
in the file the report cites?* It does not re-derive the physics, and the whole
value of the level is that it never pretends to. Confusing "the report agrees
with the FEA output" with "the FEA is correct" is the defect class this level
exists to make unrepresentable, so the tests below spend most of their effort on
the ways that confusion could creep back in:

  * a verdict that claims better than A3;
  * an artifact whose content no longer hashes to the locator the judgment cites
    (evidence substituted after the fact);
  * a field the extractor silently skipped, so a disagreement never surfaced;
  * a judgment with no artifact at all quietly passing.

The module sat at 27% coverage. Every failure path below was unreached.
"""

from __future__ import annotations

from fractions import Fraction

import pytest

from veritas.celv import parse_prop
from veritas.checkers.base import CheckRequest
from veritas.checkers.l4_library import DEFAULT_LIBRARY
from veritas.checkers.l5_artifact import (
    EXTRACTOR_VERSIONS,
    EXTRACTORS,
    Artifact,
    ArtifactStore,
    L5ArtifactChecker,
)
from veritas.judgment.model import Binding, Judgment, Kind, Provenance
from veritas.lattice import Assurance, VerdictKind


def _store_with(content: bytes, fmt: str = "json", **kw) -> tuple[ArtifactStore, Artifact]:
    store = ArtifactStore()
    art = Artifact(content=content, fmt=fmt, **kw)
    store.put(art)
    return store, art


def _judgment(locator: str, citation: str, value, unit: str = "1") -> Judgment:
    return Judgment(
        kind=Kind.DISCHARGE,
        proposition=parse_prop("stress <= 300"),
        bindings=(
            Binding(
                "stress", unit,
                value=Fraction(value) if value is not None else None,
                provenance=Provenance.artifact(locator, citation),
            ),
        ),
    )


def _req(j, store):
    return CheckRequest(
        judgment=j, seed=0, timeout_steps=1000, library_snapshot=DEFAULT_LIBRARY.snapshot
    )


def _check(j, store):
    return L5ArtifactChecker(store).check(_req(j, store))


# ---------------------------------------------------------------------------
# Content addressing — the integrity boundary
# ---------------------------------------------------------------------------


def test_artifact_hash_is_content_derived_and_stable():
    a = Artifact(content=b'{"stress": 250}', fmt="json")
    b = Artifact(content=b'{"stress": 250}', fmt="json", producer="nastran")
    assert a.hash == b.hash, "the hash must address content, not metadata"
    c = Artifact(content=b'{"stress": 251}', fmt="json")
    assert a.hash != c.hash


def test_store_roundtrips_by_hash_and_misses_cleanly():
    store, art = _store_with(b'{"stress": 250}')
    assert store.get(art.hash) is art
    assert store.get("b3:not-a-real-hash") is None


def test_missing_artifact_is_unverifiable_not_a_pass():
    """A cited artifact nobody submitted must never silently succeed."""
    j = _judgment("b3:absent", "stress", 250)
    v = _check(j, ArtifactStore())
    assert v.kind is VerdictKind.UNVERIFIABLE
    assert "ARTIFACT_NOT_PRESENT" in v.reason


def test_substituted_evidence_fails_on_integrity():
    """Store an artifact, then cite a locator that is not its content hash.

    This is the evidence-substitution case: the report points at a file whose
    contents have changed underneath it. It must be a FAIL with an integrity
    reason, never an UNVERIFIABLE that a reader could dismiss as noise.
    """
    store = ArtifactStore()
    art = Artifact(content=b'{"stress": 250}', fmt="json")
    store._by_hash["b3:wrong-locator"] = art  # cited hash != actual content hash
    j = _judgment("b3:wrong-locator", "stress", 250)
    v = L5ArtifactChecker(store).check(_req(j, store))
    assert v.kind is VerdictKind.FAIL
    assert v.reason == "EVIDENCE_INTEGRITY"
    assert v.witness["type"] == "artifact_hash_mismatch"


# ---------------------------------------------------------------------------
# The actual comparison
# ---------------------------------------------------------------------------


def test_agreement_passes_at_a3_and_never_higher():
    store, art = _store_with(b'{"stress": 250}')
    v = _check(_judgment(art.hash, "stress", 250), store)
    assert v.kind is VerdictKind.PASS
    assert v.assurance is Assurance.A3, (
        "matching a solver's output file is an attestation about a document, not "
        "a proof about the world; anything above A3 here launders the evidence"
    )


def test_disagreement_between_report_and_artifact_fails_with_both_numbers():
    """The witness must name what was stated AND what the file said."""
    store, art = _store_with(b'{"stress": 250}')
    v = _check(_judgment(art.hash, "stress", 999), store)
    assert v.kind is VerdictKind.FAIL
    assert v.reason == "REPORT_CONTRADICTS_ARTIFACT"
    f = v.witness["findings"][0]
    assert f["stated_si"] == "999" and f["artifact_si"] == "250"
    assert f["symbol"] == "stress"


def test_key_absent_from_artifact_is_unverifiable():
    store, art = _store_with(b'{"stress": 250}')
    v = _check(_judgment(art.hash, "margin", 250), store)
    assert v.kind is VerdictKind.UNVERIFIABLE
    assert "KEY_NOT_IN_ARTIFACT" in v.reason


def test_unknown_format_is_unverifiable_not_guessed():
    store, art = _store_with(b"stress: 250", fmt="yaml")
    v = _check(_judgment(art.hash, "stress", 250), store)
    assert v.kind is VerdictKind.UNVERIFIABLE
    assert "NO_EXTRACTOR_FOR_FORMAT" in v.reason


def test_judgment_with_no_artifact_bindings_is_unverifiable():
    j = Judgment(
        kind=Kind.DISCHARGE,
        proposition=parse_prop("stress <= 300"),
        bindings=(Binding("stress", "1", value=Fraction(250),
                          provenance=Provenance.doc("d", "L1")),),
    )
    v = L5ArtifactChecker(ArtifactStore()).check(_req(j, None))
    assert v.kind is VerdictKind.UNVERIFIABLE
    assert v.reason == "NO_ARTIFACT_BINDINGS"


def test_admits_only_discharge_judgments_carrying_artifact_provenance():
    c = L5ArtifactChecker()
    store, art = _store_with(b'{"stress": 250}')
    assert c.admits(_judgment(art.hash, "stress", 250)) is True
    doc_only = Judgment(
        kind=Kind.DISCHARGE,
        proposition=parse_prop("stress <= 300"),
        bindings=(Binding("stress", "1", value=Fraction(250),
                          provenance=Provenance.doc("d", "L1")),),
    )
    assert c.admits(doc_only) is False


# ---------------------------------------------------------------------------
# Extractors
# ---------------------------------------------------------------------------


def test_every_registered_extractor_declares_a_version():
    """An extraction with no versioned extractor is not reproducible."""
    for fmt in EXTRACTORS:
        assert fmt in EXTRACTOR_VERSIONS, f"extractor {fmt!r} has no declared version"


@pytest.mark.parametrize(
    "fmt,content,key",
    [
        ("json", b'{"stress": 250}', "stress"),
        ("csv", b"key,value\nstress,250\n", "stress.value"),
        ("kv", b"stress = 250\n", "stress"),
    ],
)
def test_each_format_extracts_the_same_quantity(fmt, content, key):
    store, art = _store_with(content, fmt=fmt)
    v = _check(_judgment(art.hash, key, 250), store)
    assert v.kind is VerdictKind.PASS, f"{fmt} extractor failed: {v.reason}"


def test_json_extractor_flattens_nested_paths():
    store, art = _store_with(b'{"run": {"stress": 250}}', fmt="json")
    table = EXTRACTORS["json"](art.content)
    assert any(k.endswith("stress") for k in table), f"nested keys lost: {list(table)}"


def test_extractors_return_exact_rationals_not_floats():
    """A float here would silently round a solver's output."""
    for fmt, content in (("json", b'{"x": 0.1}'), ("csv", b"key,value\nx,0.1\n"),
                         ("kv", b"x = 0.1\n")):
        for v in EXTRACTORS[fmt](content).values():
            assert isinstance(v, Fraction)


def test_cited_evidence_records_producer_and_extractor_version():
    """Reproducing an L5 verdict requires knowing which tool and which reader."""
    store, art = _store_with(
        b'{"stress": 250}', producer="nastran", producer_version="2023.1"
    )
    v = _check(_judgment(art.hash, "stress", 250), store)
    proof = v.proof or v.witness or {}
    blob = str(proof)
    assert "nastran" in blob and "2023.1" in blob and "json@" in blob


def test_interval_binding_is_cited_but_not_point_compared():
    """A binding with a range, not a point, has no scalar to contradict.

    `Binding` enforces exactly one of value|interval|distribution, so the
    "nothing stated" branch in `check` is reachable only this way -- an interval
    binding has no `si_value`. It must be cited as evidence and not compared,
    rather than being silently treated as a mismatch against zero.
    """
    store, art = _store_with(b'{"stress": 250}')
    j = Judgment(
        kind=Kind.DISCHARGE,
        proposition=parse_prop("stress <= 300"),
        bindings=(
            Binding("stress", "1", interval=(Fraction(240), Fraction(260)),
                    provenance=Provenance.artifact(art.hash, "stress")),
        ),
    )
    v = L5ArtifactChecker(store).check(_req(j, store))
    assert v.kind is not VerdictKind.FAIL
