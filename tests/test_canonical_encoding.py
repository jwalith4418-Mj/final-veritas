"""
Conformance of the in-tree canonical CBOR encoder.

Judgment identity is a hash of these bytes, so the encoder is part of the trusted
computing base. Two properties are checked:

  1. Byte-for-byte equality with `cbor2(canonical=True)` on every value shape the
     normative forms use — when cbor2 is installed. (The WebAssembly discipline:
     the specification is the test suite, and an independent implementation
     agrees with it.)
  2. Determinism and dependency-independence: the same value always encodes to
     the same bytes, with zero third-party packages.
"""

from __future__ import annotations

import pytest

from veritas.celv.canonical import cbor_canonical, hash_obj

try:
    import cbor2
except Exception:  # pragma: no cover
    cbor2 = None


CASES = [
    0,
    1,
    23,
    24,
    255,
    256,
    65535,
    65536,
    2**32 - 1,
    2**32,
    2**64 - 1,
    2**64,  # bignum, tag 2
    2**130 + 7,
    -1,
    -24,
    -25,
    -256,
    -257,
    -(2**64),  # -1 - (2**64 - 1): still head-encodable
    -(2**64) - 1,  # negative bignum, tag 3
    "",
    "a",
    "veritas",
    "über",  # multi-byte UTF-8
    b"",
    b"\x00\xff",
    True,
    False,
    None,
    [],
    [1, 2, 3],
    ["k", 1, 2, "SI:kg"],
    {},
    {"b": 1, "a": 2},
    {"": 0, "aa": 1, "b": 2},  # canonical ordering: length first, then bytewise
    {1: "x", "1": "y"},  # int and str keys must order deterministically
    ["nested", [1, [2, [3]]], {"m": [4, 5]}],
    {"outer": {"inner": [1, {"deep": "leaf"}]}},
]


@pytest.mark.skipif(cbor2 is None, reason="cbor2 not installed; cross-check skipped")
@pytest.mark.parametrize("value", CASES, ids=[repr(c)[:40] for c in CASES])
def test_byte_identical_to_cbor2_canonical(value):
    assert cbor_canonical(value) == cbor2.dumps(value, canonical=True)


def test_deterministic_across_insertion_order():
    a = {"x": 1, "y": 2, "z": 3}
    b = {"z": 3, "x": 1, "y": 2}
    assert cbor_canonical(a) == cbor_canonical(b)
    assert hash_obj(a) == hash_obj(b)


def test_tuple_and_list_encode_identically():
    assert cbor_canonical((1, 2, "a")) == cbor_canonical([1, 2, "a"])


def test_float_is_a_defect_not_a_case():
    with pytest.raises(TypeError):
        cbor_canonical(1.5)
    with pytest.raises(TypeError):
        cbor_canonical({"k": [0.1]})


def test_shortest_form_heads():
    # Boundary widths, checked against RFC 8949 shortest-form rules directly.
    assert cbor_canonical(23) == bytes([0x17])
    assert cbor_canonical(24) == bytes([0x18, 24])
    assert cbor_canonical(255) == bytes([0x18, 255])
    assert cbor_canonical(256) == bytes([0x19, 0x01, 0x00])
    assert cbor_canonical(-1) == bytes([0x20])
    assert cbor_canonical("a") == bytes([0x61, ord("a")])
