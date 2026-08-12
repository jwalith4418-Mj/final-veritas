"""
The theorem layer, machine-checked (docs/THEOREMS.md is the prose statement;
this file is the proof artifact).

The assurance lattice has five elements and the support lattice three, so the
algebraic theorems are proved *by exhaustive enumeration* — which is a real
proof, not a test that samples. The graph and ledger theorems are checked over
deterministically generated instance families (hash-seeded, no RNG), so the
same instances are checked on every machine forever.

Each test names the theorem it discharges. If one of these fails, the invariant
is broken and nothing else in the repository matters.
"""

from __future__ import annotations

import hashlib
import itertools
from fractions import Fraction

import pytest

from veritas.engine import Engine
from veritas.graph.vkg import VKG, EdgeType
from veritas.judgment.certificate import verify_offline
from veritas.judgment.ledger import Leaf, Ledger, verify_inclusion
from veritas.judgment.model import Binding, Judgment, Kind, Provenance
from veritas.celv import parse_prop
from veritas.lattice import (
    Assurance,
    ConservativityViolation,
    DerivationStep,
    Support,
    check_conservativity,
    meet_assurance,
    meet_support,
)

A = list(Assurance)
S = list(Support)


# ------------------------------------------------------------------ Theorem 1


def test_T1_meet_is_a_semilattice_exhaustively():
    """T1. (Assurance, meet) is a meet-semilattice: idempotent, commutative,
    associative. Proof: enumeration over all 5, 25, and 125 cases."""
    for x in A:
        assert x.meet(x) is x
    for x, y in itertools.product(A, A):
        assert x.meet(y) is y.meet(x)
    for x, y, z in itertools.product(A, A, A):
        assert x.meet(y).meet(z) is x.meet(y.meet(z))


def test_T1_support_is_a_semilattice_exhaustively():
    for x in S:
        assert x.meet(x) is x
    for x, y in itertools.product(S, S):
        assert x.meet(y) is y.meet(x)
    for x, y, z in itertools.product(S, S, S):
        assert x.meet(y).meet(z) is x.meet(y.meet(z))


# ------------------------------------------------------------------ Theorem 2


def test_T2_untrusted_is_absorbing_and_empty_meet_fails_closed():
    """T2. UNTRUSTED is the bottom element (absorbing), and the empty meet is
    UNTRUSTED. Consequence: one untrusted input poisons any composition, and
    'no evidence' can never be stronger than 'untrusted evidence'."""
    for x in A:
        assert x.meet(Assurance.UNTRUSTED) is Assurance.UNTRUSTED
    assert meet_assurance([]) is Assurance.UNTRUSTED
    for xs in itertools.product(A, repeat=3):
        if Assurance.UNTRUSTED in xs:
            assert meet_assurance(xs) is Assurance.UNTRUSTED


def test_T2_meet_is_monotone_in_additional_inputs():
    """Adding an input can never raise a meet: ⨅(X ∪ {a}) ≤ ⨅X. Exhaustive over
    all multisets of size ≤ 3 and all added elements."""
    for n in (1, 2, 3):
        for xs in itertools.product(A, repeat=n):
            base = meet_assurance(xs)
            for a in A:
                assert meet_assurance(list(xs) + [a]).rank >= base.rank
    for n in (1, 2, 3):
        for xs in itertools.product(S, repeat=n):
            base = meet_support(xs)
            for s in S:
                assert meet_support(list(xs) + [s]).rank >= base.rank


# ------------------------------------------------------------------ Theorem 3


def test_T3_trust_amplification_is_rejected_exhaustively():
    """T3. `check_conservativity(declared, D)` raises exactly when
    declared > ⨅D. Proof: enumeration over every derivation of length ≤ 3 over
    the full lattice, against every declarable assurance — 775 cases, all of
    them, every run."""
    for n in (1, 2, 3):
        for steps_a in itertools.product(A, repeat=n):
            deriv = [DerivationStep(f"s{i}", "", a) for i, a in enumerate(steps_a)]
            true_meet = meet_assurance(steps_a)
            for declared in A:
                if declared.rank < true_meet.rank:  # stronger than earned
                    with pytest.raises(ConservativityViolation):
                        check_conservativity(declared, deriv)
                else:
                    assert check_conservativity(declared, deriv) is true_meet


def test_T3_lossy_steps_cannot_pass_silently():
    deriv = [DerivationStep("t", "", Assurance.A0, preservation="lossy")]
    with pytest.raises(ConservativityViolation):
        check_conservativity(Assurance.A0, deriv)


def test_T3_lossy_is_rejected_regardless_of_assurance_or_position():
    """The lossy rule is 'reject regardless of assurance' -- exhaustively.

    The theorem (docs/THEOREMS.md) states a lossy step is rejected *regardless
    of assurance*. An earlier diagnostic said 'without lowering assurance',
    implying that lowering assurance would make a lossy step legal. It never
    does. This pins the real rule: for every derivation of length <= 2, over
    every assurance combination, with a lossy step in every position, and with
    `declared` set to the true meet (so the amplification check passes and the
    lossy check is the *only* thing that can reject) -- it always rejects.

    Before this test the lossy path was exercised by exactly one depth-1 case,
    so the interaction of lossy with a multi-step meet was unverified.
    """
    A = [Assurance.UNTRUSTED, Assurance.A3, Assurance.A2, Assurance.A1, Assurance.A0]
    for n in (1, 2):
        for combo in itertools.product(A, repeat=n):
            true_meet = meet_assurance(combo)
            for lossy_idx in range(n):
                deriv = [
                    DerivationStep(
                        f"s{i}", "", a,
                        preservation=("lossy" if i == lossy_idx else "exact"),
                    )
                    for i, a in enumerate(combo)
                ]
                # declared == true meet: the amplification branch cannot fire,
                # so any rejection is due to the lossy rule alone.
                with pytest.raises(ConservativityViolation):
                    check_conservativity(true_meet, deriv)


def test_T3_exact_steps_at_true_meet_always_pass():
    """Dual of the above: with no lossy step and declared == meet, never raises."""
    A = [Assurance.UNTRUSTED, Assurance.A3, Assurance.A2, Assurance.A1, Assurance.A0]
    for n in (1, 2, 3):
        for combo in itertools.product(A, repeat=n):
            deriv = [
                DerivationStep(f"s{i}", "", a, preservation="exact")
                for i, a in enumerate(combo)
            ]
            true_meet = meet_assurance(combo)
            assert check_conservativity(true_meet, deriv) is true_meet


# ------------------------------------------------------------------ Theorem 4


def _seeded_dag(seed: int, n: int) -> VKG:
    """A deterministic DAG of PASS judgments: edges only from later to earlier
    ids, derived from a hash — the same graph on every machine."""
    vkg = VKG()
    ids = []
    for i in range(n):
        j = Judgment(
            kind=Kind.SATISFACTION,
            proposition=parse_prop(f"E{i}.x <= {i + 2}[kg]"),
            bindings=(
                Binding(
                    f"E{i}.x", "kg", value=Fraction(1),
                    provenance=Provenance.artifact(f"b3:{i:04d}"),
                ),
            ),
            assumptions=tuple(
                ids[k]
                for k in range(i)
                if hashlib.blake2b(f"{seed}:{i}:{k}".encode(), digest_size=2).digest()[0] % 3 == 0
            ),
            label=f"n{i}",
        )
        ids.append(vkg.add(j))
    e = Engine()
    for jid in ids:
        vkg.record(jid, e.certify(vkg.judgments[jid]).verdict)
    return vkg


@pytest.mark.parametrize("seed", [1, 2, 3, 5, 8])
def test_T4_adding_a_dependency_never_raises_effective_support(seed):
    """T4. Propagation is monotone: for any graph G and any legal added edge
    u -> v (u depends on v), no node's effective support improves. Checked over
    every legal edge addition on five seeded 8-node DAGs — 100+ graph pairs."""
    base = _seeded_dag(seed, 8)
    order = base.topo_order()
    pos = {j: i for i, j in enumerate(order)}
    eff0 = base.propagate()
    for u in order:
        for v in order:
            if u == v or pos[v] >= pos[u]:
                continue  # keep it a DAG: only depend on earlier nodes
            g = _seeded_dag(seed, 8)
            g.link(EdgeType.DEPENDS_ON, u, v)
            eff1 = g.propagate()
            for j in order:
                assert eff1[j].support.rank >= eff0[j].support.rank, (
                    f"edge {u}->{v} improved support of {j}"
                )


def test_T4_undermining_reaches_the_whole_forward_cone():
    """Corollary: staling any node undermines exactly its forward cone."""
    g = _seeded_dag(4, 8)
    order = g.topo_order()
    victim = order[0]
    cone = set(g.dirty_set([victim]))
    g.validity[victim] = "stale:test"
    eff = g.propagate()
    for j in order:
        if j in cone:
            assert eff[j].support is not Support.SUPPORTED
        else:
            assert eff[j].support is Support.SUPPORTED


# ------------------------------------------------------------------ Theorem 5


def test_T5_certification_is_a_pure_function_of_the_judgment():
    """T5. Two independent engines produce normatively identical certificates
    for the same judgment, and each replays offline. This is the portability
    theorem: the certificate's meaning does not depend on who ran it."""
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam.stress <= Beam.yield_strength / 1.5"),
        bindings=(
            Binding("Beam.stress", "MPa", value=Fraction(120),
                    provenance=Provenance.artifact("b3:fea")),
            Binding("Beam.yield_strength", "MPa", value=Fraction(250),
                    provenance=Provenance.library("astm-a36", "2019", "Table 3")),
        ),
    )
    c1 = Engine().certify(j)
    c2 = Engine().certify(j)
    assert c1.id == c2.id
    assert c1.verdict.kind is c2.verdict.kind
    assert c1.assurance is c2.assurance
    assert verify_offline(c1).valid and verify_offline(c2).valid


# ------------------------------------------------------------------ Theorem 6


def _ledger(n: int = 9) -> Ledger:
    led = Ledger()
    for i in range(n):
        led.append("certificate", f"b3:{i:064d}", epoch=f"e{i % 3}")
    return led


def test_T6_any_single_field_tamper_is_detected():
    """T6. The ledger is tamper-evident: mutating any field of any leaf breaks
    the hash chain. Exhaustive over every leaf × every mutable field."""
    n = 9
    mutations = {
        "event": "revocation",
        "subject_hash": "b3:" + "f" * 64,
        "epoch": "e9",
        "code": "INJECTED",
        "seq": 99,
        "prev_chain": "b3:" + "e" * 64,
    }
    for i in range(n):
        for fld, bad in mutations.items():
            led = _ledger(n)
            old = led.leaves[i]
            kw = dict(
                event=old.event, subject_hash=old.subject_hash, epoch=old.epoch,
                seq=old.seq, prev_chain=old.prev_chain, code=old.code,
            )
            if kw[fld] == bad:
                continue
            kw[fld] = bad
            led.leaves[i] = Leaf(**kw)
            assert not led.verify_chain(), f"tamper of leaf {i}.{fld} undetected"


def test_T6_inclusion_proofs_bind_leaf_to_root():
    led = _ledger(9)
    root = led.root()
    for i, leaf in enumerate(led.leaves):
        path = led.inclusion_proof(i)
        assert verify_inclusion(leaf, i, len(led.leaves), path, root)
        # the same proof against a different root must fail
        assert not verify_inclusion(leaf, i, len(led.leaves), path, "b3:" + "a" * 64)


def test_T6_inclusion_proof_forgery_is_rejected():
    """Adversarial: every way of lying about membership must be rejected.

    Tamper-evidence is a security claim, so it is tested as an attacker would
    probe it, not just on the happy path. Each case is a distinct forgery a
    malicious party could attempt with a genuine tree in hand: substituting a
    leaf that was never appended, claiming a real leaf sits at a different
    index, understating the tree size, presenting a tampered root, or pairing a
    leaf with another leaf's audit path. All six must return False (or, for the
    control, True).
    """
    led = _ledger(7)
    root = led.root()
    n = len(led.leaves)

    # Control: a legitimate leaf with its own proof verifies.
    assert verify_inclusion(led.leaves[3], 3, n, led.inclusion_proof(3), root)

    # 1. A forged leaf never appended to the tree, presented with a real proof.
    forged = Leaf(
        event="certificate",
        subject_hash="FORGED-never-appended",
        epoch="e0",
        seq=3,
        prev_chain=led.leaves[3].prev_chain,
        code="",
    )
    assert not verify_inclusion(forged, 3, n, led.inclusion_proof(3), root)

    # 2. A real leaf claimed at the wrong position.
    assert not verify_inclusion(led.leaves[3], 5, n, led.inclusion_proof(3), root)

    # 3. An understated tree size (truncation attack).
    assert not verify_inclusion(led.leaves[3], 3, 4, led.inclusion_proof(3), root)

    # 4. A tampered root.
    assert not verify_inclusion(
        led.leaves[3], 3, n, led.inclusion_proof(3), "b3:" + "0" * 64
    )

    # 5. A real leaf paired with a DIFFERENT leaf's audit path.
    assert not verify_inclusion(led.leaves[3], 3, n, led.inclusion_proof(5), root)


def test_T6_odd_tree_sizes_round_trip():
    """Merkle promotion (`i+1 < len(level)`, `_merkle_root`) is exercised on
    every leaf of every odd tree size 1..17 — the branch a numeral-off-by-one
    or a flipped promotion comparison silently breaks on power-of-two-only
    tests. Pinned after mutation testing (tools/mutate.py) showed the promotion
    comparison surviving without odd sizes."""
    from veritas.judgment.ledger import Ledger

    for n in range(1, 18):
        led = Ledger()
        for i in range(n):
            led.record_certificate(f"b3:{i:064x}", "e0")
        root = led.root()
        for i in range(n):
            assert verify_inclusion(led.leaves[i], i, n, led.inclusion_proof(i), root), (
                f"n={n} i={i}"
            )


def test_T6_chain_clauses_are_independently_checked():
    """`verify_chain` rejects a seq mismatch AND a prev_chain mismatch
    independently — so the guard is a genuine `or`, not a single clause masking
    the other. Pinned after mutation testing showed `or`->`and` surviving.

    The seq clause is only *independently* exercisable by a forger who rebuilds
    a self-consistent chain over wrong seq numbers (a leaf-level seq edit
    cascades into the chain and would be caught by the prev_chain clause
    instead). So we build exactly that: a chain that is internally consistent
    but numbered 0,1,3,3 — which only the seq clause can catch."""
    from veritas.judgment.ledger import Ledger, Leaf, hash_bytes

    # a well-formed reference chain
    good = Ledger()
    for i in range(4):
        good.record_certificate(f"b3:{i:064x}", "e0")
    assert good.verify_chain()

    # forge a fresh, internally-consistent chain but with a wrong seq at index 2
    forged = Ledger()
    chain = "b3:" + ("0" * 64)
    seqs = [0, 1, 3, 3]  # index 2 should be 2
    for i in range(4):
        leaf = Leaf("certificate", f"b3:{i:064x}", "e0", seqs[i], chain)
        forged.leaves.append(leaf)
        chain = hash_bytes(chain.encode() + leaf.encode())
    # prev_chain is internally consistent everywhere; ONLY seq is wrong, so only
    # the seq clause of the guard can reject it. With `or`->`and`, it passes.
    assert not forged.verify_chain()

    # and the prev_chain clause independently: correct seqs, one broken link
    forged2 = Ledger()
    chain = "b3:" + ("0" * 64)
    for i in range(4):
        pc = chain if i != 2 else "b3:" + ("d" * 64)  # break link 2 only
        leaf = Leaf("certificate", f"b3:{i:064x}", "e0", i, pc)
        forged2.leaves.append(leaf)
        chain = hash_bytes(chain.encode() + leaf.encode())
    assert not forged2.verify_chain()


def test_T6_anchored_prefix_is_the_largest_anchor():
    """`anchored_prefix` returns the largest anchored tree size — it bounds the
    forgeable window (§12), so `max`->`min` is a real weakening. Pinned after
    mutation testing surfaced it."""
    from veritas.judgment.ledger import Ledger

    led = Ledger()
    for i in range(3):
        led.record_certificate(f"b3:{i:064x}", "e0")
    assert led.anchored_prefix == 0  # no anchors yet
    led.anchor("e0")  # snapshots tree_size 3
    for i in range(3, 6):
        led.record_certificate(f"b3:{i:064x}", "e0")
    led.anchor("e1")  # snapshots tree_size 6
    # max picks the largest anchored prefix (6), min would wrongly pick 3
    assert led.anchored_prefix == 6


def test_T6_dump_seal_only_anchors_when_needed(tmp_path):
    """`dump(seal=...)` anchors iff sealing is requested and unanchored history
    exists. This kills `seal and ...` -> `seal or ...` and the `<` flips in that
    guard."""
    from veritas.judgment.ledger import Ledger

    # seal=False must not append a local anchor even with unanchored leaves.
    u = Ledger()
    for i in range(2):
        u.record_certificate(f"b3:{i:064x}", "e0")
    up = tmp_path / "unsealed.json"
    u.dump(up, seal=False)
    assert len(Ledger.load(up).anchors) == 0

    # seal=True must append exactly one anchor, then stay idempotent.
    s = Ledger()
    for i in range(2):
        s.record_certificate(f"b3:{i:064x}", "e0")
    sp = tmp_path / "sealed.json"
    s.dump(sp, seal=True)
    s1 = Ledger.load(sp)
    assert len(s1.anchors) == 1
    s1.dump(sp, seal=True)
    assert len(Ledger.load(sp).anchors) == 1


# ------------------------------------------------------------------ Theorem 7


def test_T7_provenance_ceiling_caps_emitted_assurance():
    """T7. A verdict over evidence never exceeds the class of its weakest
    source: an exact proof over a handbook constant is A3, not A0. This is
    Conservativity observed end-to-end through the production engine, not just
    at the lattice."""
    j = Judgment(
        kind=Kind.SATISFACTION,
        proposition=parse_prop("Beam.stress <= Beam.yield_strength / 1.5"),
        bindings=(
            Binding("Beam.stress", "MPa", value=Fraction(120),
                    provenance=Provenance.artifact("b3:fea")),
            Binding("Beam.yield_strength", "MPa", value=Fraction(250),
                    provenance=Provenance.library("astm-a36", "2019", "Table 3")),
        ),
    )
    c = Engine().certify(j)
    assert c.verdict.kind.value == "PASS"
    assert c.assurance is Assurance.A3  # the arithmetic is exact; the evidence is not
    assert meet_assurance([s.assurance for s in c.derivation]) is c.assurance


# ---------------------------------------------- lattice-level property closure
# These pin behaviour that the exhaustive semilattice tests leave implicit, and
# were added after mutation testing (tools/mutate.py) surfaced them as gaps or
# as equivalent mutants worth documenting. Each names what a flipped operator
# in lattice.py would break.


def test_meet_is_well_defined_on_equal_rank():
    """`meet` breaks ties by returning `self`; since equal-rank assurances are
    the same enum member, the choice is observationally irrelevant. This pins
    that fact so the `>=`-vs-`>` tie-break in `.meet` is a documented
    equivalent, not an untested guess."""
    for x in A:
        assert x.meet(x) is x
    for x in S:
        assert x.meet(x) is x


def test_lt_orders_weaker_as_less():
    """`Assurance.__lt__` defines 'weaker is less': UNTRUSTED < A3 < ... < A0.
    Kills the `is`/`is not` mutants in the type guard and the rank comparison."""
    ordered = [Assurance.UNTRUSTED, Assurance.A3, Assurance.A2, Assurance.A1, Assurance.A0]
    for i in range(len(ordered) - 1):
        assert ordered[i] < ordered[i + 1]
        assert not (ordered[i + 1] < ordered[i])
    for x in ordered:
        assert not (x < x)  # noqa: PLR0124 - irreflexivity is the property under test
    assert (Assurance.A0 < "not-an-assurance") is NotImplemented or \
        Assurance.A0.__lt__("x") is NotImplemented


def test_trust_boundary_finds_the_first_drop():
    """`trust_boundary` returns the index of the first assurance drop, or None.
    Kills the `>`-comparison mutants on line 178 that the message-only error
    path does not exercise."""
    from veritas.lattice import DerivationStep as DS, trust_boundary

    assert trust_boundary([DS("a", "", Assurance.A0), DS("b", "", Assurance.A0)]) is None
    assert trust_boundary([DS("a", "", Assurance.A0), DS("b", "", Assurance.A3)]) == 1
    assert trust_boundary([DS("a", "", Assurance.A3), DS("b", "", Assurance.A0)]) == 0
    assert trust_boundary([]) is None
    # monotone non-increase after a drop: a later equal step is not a new drop
    assert trust_boundary(
        [DS("a", "", Assurance.A0), DS("b", "", Assurance.A2), DS("c", "", Assurance.A2)]
    ) == 1
