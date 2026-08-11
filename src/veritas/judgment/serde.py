"""
Certificate deserialization (ARCHITECTURE V4.2 §L5 support).

A certificate's portability story is only complete if a *stranger's* tooling can
load the JSON back into the typed objects and get the same content address. This
module is that inverse: `certificate_from_dict(as_dict_output)` reconstructs the
full object graph and — load-bearing detail — **recomputes and checks the id**.
A certificate whose recomputed id differs from its stored id has been tampered
with or corrupted, and that is a `SerdeError`, not a warning.

The proposition round-trips through `parse_prop(rendered)`; the invariant
`canonical_equal(parse_prop(render_prop(p)), p)` is already pinned by
`test_celv.py`, so the recomputed judgment id is guaranteed to match the
original's for any untampered certificate.

Placement: this is a pure function of the dict. It performs no I/O, reads no
clock, and reconstruction re-runs `Certificate.__post_init__`, so Conservativity
is re-checked on load — a forged badge fails here before anything downstream
sees it.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Dict

from ..celv import parse_prop
from ..lattice import Assurance, DerivationStep, VerdictKind
from .certificate import (
    Attestation,
    Certificate,
    Condition,
    FrontierEntry,
    ReplayBundle,
)
from .model import (
    Binding,
    Distribution,
    Faithfulness,
    Judgment,
    Kind,
    Provenance,
    ProvenanceKind,
    Verdict,
)


class SerdeError(Exception):
    """Malformed or tampered certificate JSON. Fails closed."""


def _frac(pair: Any) -> Fraction:
    return Fraction(int(pair[0]), int(pair[1]))


def provenance_from_dict(d: Dict[str, Any]) -> Provenance:
    return Provenance(ProvenanceKind(d["kind"]), d.get("locator", ""), d.get("citation", ""))


def binding_from_dict(d: Dict[str, Any]) -> Binding:
    dist = None
    if d.get("distribution"):
        dd = d["distribution"]
        dist = Distribution(
            dd["family"],
            tuple(sorted((k, _frac(v)) for k, v in dd["params"].items())),
        )
    return Binding(
        symbol=d["symbol"],
        unit=d["unit"],
        provenance=provenance_from_dict(d["provenance"]),
        value=_frac(d["value"]) if d.get("value") is not None else None,
        interval=(
            (_frac(d["interval"][0]), _frac(d["interval"][1]))
            if d.get("interval") is not None
            else None
        ),
        distribution=dist,
    )


def judgment_from_dict(d: Dict[str, Any]) -> Judgment:
    if "rendered" not in d:
        raise SerdeError("judgment dict lacks 'rendered' proposition")
    f = d.get("faithfulness") or {}
    j = Judgment(
        kind=Kind(d["kind"]),
        proposition=parse_prop(d["rendered"]),
        bindings=tuple(binding_from_dict(b) for b in d.get("bindings", ())),
        assumptions=tuple(d.get("assumptions", ())),
        statement=d.get("statement", ""),
        statement_provenance=(
            provenance_from_dict(d["statement_provenance"]) if d.get("statement_provenance") else None
        ),
        faithfulness=Faithfulness(
            n_versions=f.get("n_versions", 0),
            agreement=f.get("agreement", 0),
            attestation=f.get("attestation"),
            dissent=tuple(f.get("dissent", ())),
        ),
        profile=d.get("profile", "core"),
        label=d.get("label", ""),
    )
    stored = d.get("id")
    if stored and j.id != stored:
        raise SerdeError(f"judgment id mismatch: stored {stored[:14]}…, recomputed {j.id[:14]}…")
    return j


def verdict_from_dict(d: Dict[str, Any]) -> Verdict:
    return Verdict(
        kind=VerdictKind(d["verdict"]),
        assurance=Assurance(d["assurance"]),
        margin=Fraction(d["margin"]) if d.get("margin") is not None else None,
        witness=d.get("witness"),
        missing=tuple(d.get("missing", ())),
        reason=d.get("reason", ""),
        interval=tuple(d["interval"]) if d.get("interval") else None,  # type: ignore[arg-type]
        proof=d.get("proof"),
        checker=d.get("checker", ""),
        checker_version=d.get("checker_version", ""),
    )


def certificate_from_dict(d: Dict[str, Any]) -> Certificate:
    """Inverse of `Certificate.as_dict`, with id integrity checked on load.

    The certificate's normative form embeds `judgment.normative` (identity
    fields only) plus a top-level `rendered` proposition. Non-normative
    judgment fields (statement, label, faithfulness) do not participate in
    identity and are not present in the JSON; reconstruction restores the
    identity-bearing judgment exactly, so the recomputed ids match.
    """
    try:
        jd = dict(d["judgment"])
        jd.setdefault("rendered", d.get("rendered", ""))
        jd.setdefault("id", d.get("judgment_id"))
        cert = Certificate(
            judgment=judgment_from_dict(jd),
            verdict=verdict_from_dict(d["verdict"]),
            assurance=Assurance(d["assurance"]),
            conditions=tuple(
                Condition(c["type"], c["text"], c.get("discharged_by", "")) for c in d.get("conditions", ())
            ),
            derivation=tuple(
                DerivationStep(
                    s["stage"], s["detail"], Assurance(s["assurance"]), s.get("preservation", "not-applicable")
                )
                for s in d.get("derivation", ())
            ),
            replay=ReplayBundle(
                judgment=d["replay"]["judgment"],
                seed=d["replay"]["seed"],
                checker_id=d["replay"]["checker_id"],
                checker_version=d["replay"]["checker_version"],
                policy_table_hash=d["replay"]["policy_table_hash"],
                library_snapshot=d["replay"]["library_snapshot"],
                runtime_digest=d["replay"]["runtime_digest"],
                timeout_steps=d["replay"]["timeout_steps"],
            ),
            frontier=tuple(
                FrontierEntry(f["kind"], f["ref"], f["version"]) for f in d.get("frontier", ())
            ),
            attestations=tuple(
                Attestation(a["role"], a["signer"], a["signature"], a["over"])
                for a in d.get("attestations", ())
            ),
            epoch=d.get("epoch", "e0"),
            validity=d.get("validity", "current"),
        )
    except SerdeError:
        raise
    except (KeyError, TypeError, ValueError) as e:
        raise SerdeError(f"malformed certificate JSON: {e}") from e

    stored = d.get("id")
    if stored and cert.id != stored:
        raise SerdeError(
            f"certificate id mismatch: stored {stored[:14]}…, recomputed {cert.id[:14]}… — tampered or corrupted"
        )
    return cert
