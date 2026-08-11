"""
The worked example (`veritas selftest`).

A real requirement set from a small satellite programme, run end to end. Every
number here is **synthetic** — invented for this example, not measured from a real
programme. That is stated here, printed by the example itself, and stated again in
the README, because a verification company that quietly ships fabricated evidence
in its own demo has answered the only question that matters about it.

What the example demonstrates, in order:
  1. L0 catches a unit-system interface defect (the MCO defect) — A0, decisive.
  2. A requirement set that is UNSAT, with a minimal core rendered as English.
  3. An UNVERIFIABLE verdict that names exactly what is missing, and is not a FAIL.
  4. Genuine N-version AMBIGUITY: the formalizers disagree, no verdict is emitted,
     both readings are shown to the engineer.
  5. A MISSING_OBLIGATION: nothing is wrong with what was written; the problem is
     what was not written.
  6. Conservativity holding across a derivation: an A0 proof over an A3 library
     constant yields A3, never A0.
  7. A certificate, its ledger inclusion proof, and offline verification.
"""

from __future__ import annotations

from fractions import Fraction

from .adapters import ci as ci_mod
from .graph.obligations import obligations
from .celv import parse_prop, render_prop
from .compile import NVersionCompiler, default_fleet
from .engine import Engine
from .judgment.certificate import verify_offline
from .judgment.ledger import verify_inclusion
from .judgment.model import Binding, Judgment, Kind, Provenance
from .lattice import Assurance
from .profiles import PROFILE_HONESTY, SPACE_SCHEMAS

BANNER = "=" * 78

SYNTHETIC_NOTICE = """\
!! EVERY NUMBER IN THIS EXAMPLE IS SYNTHETIC.                                  !!
!! It was invented to exercise the machinery, not measured from a real         !!
!! programme. No claim about real hardware is made or implied. VERITAS reports !!
!! its own evidence the way it requires customers to report theirs.            !!
"""


def _h(n: int, title: str) -> None:
    print()
    print(BANNER)
    print(f"{n}. {title}")
    print(BANNER)


def worked_example() -> int:
    print(BANNER)
    print("VERITAS selftest — the worked example.   Trust is conserved.")
    print(BANNER)
    print(SYNTHETIC_NOTICE)

    engine = Engine()
    compiler = NVersionCompiler(default_fleet())
    failures = 0

    # ---------------------------------------------------------------- 1
    _h(1, "L0 catches the interface unit defect (the Mars Climate Orbiter defect)")
    j = Judgment(
        kind=Kind.CONSISTENCY,
        proposition=parse_prop("Thruster.impulse_supplier == Thruster.impulse_prime"),
        bindings=(
            Binding("Thruster.impulse_supplier", "lbf_s", value=Fraction(3200),
                    provenance=Provenance.doc("supplier-ICD-rev-B", "L14")),
            Binding("Thruster.impulse_prime", "N_s", value=Fraction(3200),
                    provenance=Provenance.doc("prime-ICD-rev-B", "L9")),
        ),
        statement="The impulse the supplier delivers equals the impulse the prime expects.",
        label="ICD:impulse",
    )
    c = engine.certify(j)
    print(f"verdict   : {c.verdict.kind.value} at {c.assurance.value}")
    print(f"reason    : {c.verdict.reason}")
    print()
    print("Both sides wrote 3200. Neither wrote a wrong number. The defect is in the")
    print("*type*, and it is decidable in microseconds at A0 — the highest assurance")
    print("this system can emit — the instant both sides are formalised.")
    failures += 0 if c.verdict.kind.value == "FAIL" else 1

    # ---------------------------------------------------------------- 2
    _h(2, "An inconsistent requirement set, with a minimal core in English")
    reqs = [
        "The dry mass of Bus 1 shall not exceed 150 kg.",
        "The dry mass of Bus 1 shall be at least 180 kg.",
    ]
    for r in reqs:
        print(f"  - {r}")
    cert = ci_mod.consistency_run(reqs, engine, compiler)
    if cert is None:
        print("  (no checkable assertion — compile failed)")
        failures += 1
    else:
        print()
        print(f"verdict   : {cert.verdict.kind.value} at {cert.assurance.value}")
        w = cert.verdict.witness or {}
        if w.get("explanation"):
            print()
            print(w["explanation"])
        print()
        print("The core is minimal and independently re-checked by a second procedure")
        print("before emission (`lra.check_core`). The certificate carries the core, so")
        print("a reviewer can refute it without running VERITAS.")
        failures += 0 if cert.verdict.kind.value == "FAIL" else 1

    # ---------------------------------------------------------------- 3
    _h(3, "UNVERIFIABLE is not FAIL, and it names what is missing")
    comp = compiler.compile(
        "The yield strength of Beam 42 shall not exceed 250 MPa.", Kind.SATISFACTION
    )
    if comp.judgment is None:
        # CompileResult.judgment is Optional: a fleet that reaches no quorum
        # abstains and returns None. This sentence always compiles, so this is
        # unreachable in the shipped example -- but dereferencing without the
        # guard was a latent None-crash the type checker correctly flagged, and
        # a worked example that can crash on an abstention is not worked.
        print("formalisation abstained (no quorum); nothing to certify")
        failures += 1
    else:
        c = engine.certify(comp.judgment)
        print(f"statement : {comp.judgment.statement}")
        print(f"formalised: {render_prop(comp.judgment.proposition)}")
        print(f"verdict   : {c.verdict.kind.value} at {c.assurance.value}")
        print(f"missing   : {list(c.verdict.missing)}")
        print()
        print("A tool that returned PASS here — 'the units check out' — would be the")
        print("single most dangerous thing in the engineer's toolchain, because it would")
        print("answer a question nobody asked in the voice of the question they did ask.")
        print("L0 is gate-only: its PASS is not a verdict about the judgment.")
        failures += 0 if c.verdict.kind.value == "UNVERIFIABLE" else 1

    # ---------------------------------------------------------------- 4
    _h(4, "Genuine ambiguity: the formalizers disagree, so no verdict is emitted")
    amb = "The battery shall support 3 hours of operation at 5 A."
    ar = compiler.compile(amb, Kind.SATISFACTION)
    print(f"statement : {amb!r}")
    print(f"ambiguous : {ar.ambiguous}   (method: {ar.method})")
    for i, d in enumerate(ar.display, 1):
        print(f"  reading {i}: {d}")
    if not ar.display:
        print("  (no formalizer in the offline fleet admits this sentence)")
    print()
    print("VERITAS does not pick. It shows the engineer that they wrote something with")
    print("more than one meaning — which is a finding, and often the valuable one.")

    # ---------------------------------------------------------------- 5
    _h(5, "MISSING_OBLIGATION: the problem is what was not written")
    from .graph.vkg import VKG

    g = VKG()
    mass = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Bus_1.mass <= Bus_1.mass_limit"),
        bindings=(
            Binding("Bus_1.mass", "kg", value=Fraction(142),
                    provenance=Provenance.doc("mass-budget-rev-C", "row 41")),
            Binding("Bus_1.mass_limit", "kg", value=Fraction(150),
                    provenance=Provenance.doc("SRD-rev-A", "REQ-014")),
        ),
        statement="Bus 1 dry mass is within its allocation.",
        label="mass:bus1",
    )
    g.add(mass)
    c = engine.certify(mass)
    g.record(mass.id, c.verdict)
    print(f"verdict   : {c.verdict.kind.value} at {c.assurance.value}   (142 kg <= 150 kg)")
    print()
    miss = obligations(g, SPACE_SCHEMAS)
    for m in miss:
        print(f"[MISSING_OBLIGATION] {m.schema_id} on {m.entity}")
        print(f"  {m.explanation}")
    print()
    print("The claim passes. The programme is still in trouble: 142 kg is today's mass,")
    print("and nobody has claimed anything about growth. Every checker in the fleet")
    print("would have said PASS forever. The schema is what noticed.")
    failures += 0 if miss else 1

    # ---------------------------------------------------------------- 6
    _h(6, "Conservativity: an A0 proof over an A3 constant is A3")
    lib = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam_42.stress <= Beam_42.yield_strength / 1.5"),
        bindings=(
            Binding("Beam_42.stress", "MPa", value=Fraction(120),
                    provenance=Provenance.artifact("b3:" + "f" * 11)),
            Binding("Beam_42.yield_strength", "MPa", value=Fraction(250),
                    provenance=Provenance.library("astm-a36", "2019", "ASTM A36/A36M-19 Table 3")),
        ),
        statement="Beam 42 meets a 1.5 factor of safety against yield.",
        label="fos:beam42",
    )
    c = engine.certify(lib)
    print(f"verdict   : {c.verdict.kind.value} at {c.assurance.value}")
    print(f"reading   : {c.reading()}")
    print()
    print("The arithmetic is a theorem — 120 <= 166.67 is not in doubt. But the")
    print("evidence for 250 MPa is a library constant (A3), and the artifact stress is")
    print("A3, so the *judgment* is A3. The proof did not launder the evidence.")
    print()
    print("This is the whole system in one line. It is enforced structurally, at")
    print("certificate construction, and a violation raises rather than degrades.")
    failures += 0 if c.assurance is Assurance.A3 else 1

    # ---------------------------------------------------------------- 7
    _h(7, "Certificate, ledger inclusion, offline verification")
    print(f"certificate id : {c.id}")
    print(f"ledger root    : {engine.ledger.root()}")
    print(f"tree size      : {len(engine.ledger.leaves)}")
    print(f"chain verifies : {engine.ledger.verify_chain()}")
    idx = len(engine.ledger.leaves) - 1
    proof = engine.ledger.inclusion_proof(idx)
    ok = verify_inclusion(
        engine.ledger.leaves[idx], idx, len(engine.ledger.leaves), proof, engine.ledger.root()
    )
    print(f"inclusion proof: {'VERIFIES' if ok else 'FAILS'} ({len(proof)} nodes)")
    print()
    rep = verify_offline(c)
    print(
        f"offline replay : reproduced={rep.reproduced} conservativity_ok={rep.conservativity_ok} "
        f"proof_ok={rep.proof_ok} -> {'VALID' if rep.valid else 'INVALID'}"
    )
    if rep.reason:
        print(f"                 {rep.reason}")
    failures_local = 0 if rep.valid else 1
    print()
    print("The ledger leaf is incapable of carrying customer content — it is a type")
    print("that holds hashes. Publishing the root discloses nothing and lets a customer")
    print("prove to a regulator, years later, that a certificate existed at a time,")
    print("without VERITAS being alive to be asked.")
    failures += (0 if ok else 1) + failures_local

    # ---------------------------------------------------------------- 8
    _h(8, "What this example did not do")
    print(PROFILE_HONESTY)
    print("Also not demonstrated, because it cannot be:")
    print("  - that the formalisation was faithful. Three formalizers agreed. That is")
    print("    evidence, at A3 with attestation, and it is not proof. It is the")
    print("    boundary, it is permanent, and every certificate above says so in the")
    print("    line that reports the trust boundary.")
    print("  - that the theory matches reality. VERITAS proves things about models.")
    print("    Reality is not in the deductive system and never will be.")
    print()

    print(BANNER)
    print(f"selftest: {'PASS' if failures == 0 else f'{failures} CHECK(S) FAILED'}")
    print(BANNER)
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(worked_example())
