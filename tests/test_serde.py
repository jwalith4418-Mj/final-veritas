"""V4.2: certificate JSON round-trip — a stranger's tooling can reload and re-verify."""

from __future__ import annotations

import json

import pytest

from veritas.celv import parse_prop
from veritas.engine import Engine
from veritas.judgment.model import (
    Binding,
    Judgment,
    Kind,
    Provenance,
    ProvenanceKind,
)
from veritas.judgment.serde import SerdeError, certificate_from_dict
from fractions import Fraction


def _emit(prop: str, bindings=()) -> dict:
    eng = Engine()
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop(prop), bindings=tuple(bindings), label="rt")
    cert = eng.certify(j)
    # through actual JSON text, as a stranger would receive it
    return cert, json.loads(json.dumps(cert.as_dict()))


def test_round_trip_preserves_identity_verdict_and_reading():
    cert, d = _emit("x <= 5 [m] and x >= 6 [m]")
    c2 = certificate_from_dict(d)
    assert c2.id == cert.id
    assert c2.judgment.id == cert.judgment.id
    assert c2.verdict.kind == cert.verdict.kind
    assert c2.assurance == cert.assurance
    assert c2.reading() == cert.reading()


def test_round_trip_with_valued_and_interval_bindings():
    src = Provenance(ProvenanceKind.DOC, "doc#L1", "spec")
    bindings = (
        Binding("x", "m", src, value=Fraction(7, 2)),
        Binding("y", "m", src, interval=(Fraction(1), Fraction(2))),
    )
    cert, d = _emit("x <= 5 [m] and y <= 3 [m]", bindings)
    c2 = certificate_from_dict(d)
    assert c2.id == cert.id
    assert c2.judgment.bindings[0].value == Fraction(7, 2)
    assert c2.judgment.bindings[1].interval == (Fraction(1), Fraction(2))


def test_tampered_assurance_is_rejected():
    _, d = _emit("x <= 5 [m] and x >= 6 [m]")
    d["assurance"] = "A0" if d["assurance"] != "A0" else "A3"
    with pytest.raises(SerdeError):
        certificate_from_dict(d)


def test_tampered_proposition_is_rejected():
    _, d = _emit("x <= 5 [m]")
    d["rendered"] = "x <= 500 [m]"
    with pytest.raises(SerdeError):
        certificate_from_dict(d)


def test_malformed_json_fails_closed():
    with pytest.raises(SerdeError):
        certificate_from_dict({"verdict": {"verdict": "PASS"}})
