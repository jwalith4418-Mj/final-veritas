"""The graph, the ledger, and the certificate: composition and memory."""

from fractions import Fraction

import pytest

from veritas.celv import parse_prop
from veritas.engine import Engine
from veritas.graph.obligations import obligations
from veritas.graph.vkg import Cycle, EdgeType, VKG
from veritas.judgment.certificate import verify_offline
from veritas.judgment.ledger import Ledger, verify_inclusion
from veritas.judgment.model import Binding, Judgment, Kind, Provenance
from veritas.lattice import Assurance, Support, VerdictKind
from veritas.profiles import SPACE_SCHEMAS


def _j(prop, label, **kw):
    return Judgment(kind=Kind.SATISFACTION, proposition=parse_prop(prop), label=label, **kw)


def _bound(sym, unit, val, doc="d"):
    return Binding(sym, unit, value=Fraction(val), provenance=Provenance.doc(doc, "L1"))


# --------------------------------------------------------------------- VKG


def test_topological_order_respects_dependencies():
    g = VKG()
    a, b, c = _j("x <= 1", "a"), _j("y <= 2", "b"), _j("z <= 3", "c")
    for j in (a, b, c):
        g.add(j)
    g.link(EdgeType.DEPENDS_ON, b.id, a.id)
    g.link(EdgeType.DEPENDS_ON, c.id, b.id)
    order = g.topo_order()
    assert order.index(a.id) < order.index(b.id) < order.index(c.id)


def test_cycles_are_refused_rather_than_broken_arbitrarily():
    g = VKG()
    a, b = _j("x <= 1", "a"), _j("y <= 2", "b")
    g.add(a)
    g.add(b)
    g.link(EdgeType.DEPENDS_ON, b.id, a.id)
    g.link(EdgeType.DEPENDS_ON, a.id, b.id)
    with pytest.raises(Cycle):
        g.topo_order()


def test_a_failed_premise_renders_downstream_pass_unsupported():
    """The §7.2 rendering that makes the graph worth having: locally valid,
    globally unusable. The calculation is right; its premise is dead."""
    g = VKG()
    prem, dep = _j("x <= 1", "premise"), _j("y <= 2", "dependent")
    g.add(prem)
    g.add(dep)
    g.link(EdgeType.DEPENDS_ON, dep.id, prem.id)
    from veritas.judgment.model import Verdict

    g.record(prem.id, Verdict(VerdictKind.FAIL, Assurance.A0))
    g.record(dep.id, Verdict(VerdictKind.PASS, Assurance.A0))
    eff = g.propagate()[dep.id]
    assert eff.support is Support.UNSUPPORTED
    assert eff.local is VerdictKind.PASS
    assert not eff.usable
    assert eff.display == "PASS/UNSUPPORTED"


def test_an_unknown_premise_merely_undermines():
    g = VKG()
    prem, dep = _j("x <= 1", "premise"), _j("y <= 2", "dependent")
    g.add(prem)
    g.add(dep)
    g.link(EdgeType.DEPENDS_ON, dep.id, prem.id)
    from veritas.judgment.model import Verdict

    g.record(prem.id, Verdict(VerdictKind.UNVERIFIABLE, Assurance.UNTRUSTED))
    g.record(dep.id, Verdict(VerdictKind.PASS, Assurance.A0))
    assert g.propagate()[dep.id].support is Support.UNDERMINED


def test_dirty_set_is_forward_reachability_not_the_whole_graph():
    """§11.2. Re-certifying everything on every change is correct and useless: a
    30-second CI budget is the actual constraint."""
    g = VKG()
    a, b, c, unrelated = (_j("x <= 1", "a"), _j("y <= 2", "b"),
                          _j("z <= 3", "c"), _j("w <= 4", "unrelated"))
    for j in (a, b, c, unrelated):
        g.add(j)
    g.link(EdgeType.DEPENDS_ON, b.id, a.id)
    g.link(EdgeType.DEPENDS_ON, c.id, b.id)
    dirty = set(g.dirty_set({a.id}))
    assert dirty == {a.id, b.id, c.id}
    assert unrelated.id not in dirty


def test_supersession_marks_the_old_judgment_not_deletes_it():
    """An append-only substrate: history is the product. Deleting the superseded
    claim would destroy the answer to "what did we believe in March?"."""
    g = VKG()
    old, new = _j("x <= 1", "old"), _j("x <= 2", "new")
    g.add(old)
    g.add(new)
    g.supersede(old.id, new.id, "revised in ECR-114")
    assert old.id in g.judgments
    assert g.validity[old.id].startswith("superseded:")


def test_supersession_stales_dependents_but_marks_the_original_superseded():
    """Different facts, different words: the replaced claim is done; its dependents
    need a re-check."""
    g = VKG()
    old, new, dep = _j("x <= 1", "old"), _j("x <= 2", "new"), _j("y <= 9", "dep")
    for j in (old, new, dep):
        g.add(j)
    g.link(EdgeType.DEPENDS_ON, dep.id, old.id)
    affected = g.supersede(old.id, new.id, "ECR-114")
    assert set(affected) == {old.id, dep.id}
    assert g.validity[old.id] == "superseded:ECR-114"
    assert g.validity[dep.id] == "stale:ECR-114"


def test_ontology_is_induced_from_bindings_not_authored():
    """The answer to "ontology maintenance becomes painful at scale": nobody
    maintains it. It is a projection of the bindings that were actually used."""
    g = VKG()
    g.add(_j("Bus_1.mass <= 150[kg]", "m", bindings=(_bound("Bus_1.mass", "kg", 142),)))
    ont = g.ontology
    assert "Bus_1" in ont.entities()
    e = ont.property_of("Bus_1", "mass")
    assert e is not None and e.entity == "Bus_1" and e.prop == "mass"
    assert e.unit == "kg"


def test_fan_out_identifies_where_attestation_buys_the_most():
    g = VKG()
    hub = _j("x <= 1", "hub")
    g.add(hub)
    for i in range(5):
        d = _j(f"y{i} <= 2", f"d{i}")
        g.add(d)
        g.link(EdgeType.DEPENDS_ON, d.id, hub.id)
    assert g.fan_out()[hub.id] == 5


# -------------------------------------------------------------- obligations


def test_missing_obligation_is_distinct_from_unverifiable():
    """UNVERIFIABLE: you asked and I could not answer. MISSING_OBLIGATION: you
    never asked, and a competent reviewer would have."""
    g = VKG()
    g.add(
        _j(
            "Bus_1.mass <= Bus_1.mass_limit",
            "mass",
            bindings=(_bound("Bus_1.mass", "kg", 142), _bound("Bus_1.mass_limit", "kg", 150)),
        )
    )
    miss = obligations(g, SPACE_SCHEMAS)
    assert any(m.schema_id == "space.mass.closure" for m in miss)
    assert all(m.explanation and m.entity for m in miss)


def test_obligations_are_discharged_by_the_right_judgment():
    g = VKG()
    g.add(
        _j(
            "Bus_1.mass <= Bus_1.mass_limit",
            "mass",
            bindings=(_bound("Bus_1.mass", "kg", 142), _bound("Bus_1.mass_limit", "kg", 150)),
        )
    )
    assert any(m.schema_id == "space.mass.closure" for m in obligations(g, SPACE_SCHEMAS))
    mga = _j(
        "Bus_1.mass_growth_allowance >= 0.2",
        "mga",
        bindings=(_bound("Bus_1.mass_growth_allowance", "1", Fraction(3, 10)),),
    )
    g.add(mga)
    # Merely *writing* the claim discharges nothing. Only a passing verdict does.
    assert any(m.schema_id == "space.mass.closure" for m in obligations(g, SPACE_SCHEMAS))
    g.record(mga.id, Engine().certify(mga).verdict)
    assert not any(m.schema_id == "space.mass.closure" for m in obligations(g, SPACE_SCHEMAS))


def test_obligations_are_deterministic():
    g = VKG()
    g.add(
        _j(
            "Bus_1.mass <= Bus_1.mass_limit",
            "mass",
            bindings=(_bound("Bus_1.mass", "kg", 142), _bound("Bus_1.mass_limit", "kg", 150)),
        )
    )
    a = [m.as_dict() for m in obligations(g, SPACE_SCHEMAS)]
    b = [m.as_dict() for m in obligations(g, SPACE_SCHEMAS)]
    assert a == b


def test_schemas_trigger_on_properties_not_prose():
    """A schema that fires on the word "mass" is a grep with a compliance budget."""
    g = VKG()
    g.add(_j("x <= 1", "talks about mass and budget but binds nothing relevant"))
    assert not obligations(g, SPACE_SCHEMAS)


# ------------------------------------------------------------------ ledger


def test_chain_verifies_and_detects_tampering():
    L = Ledger()
    for i in range(6):
        L.record_certificate(f"b3:{i:064x}", "e0")
    assert L.verify_chain()
    # A Leaf is frozen, so tampering means substituting one — which is exactly what
    # an attacker with database access would do, and exactly what the chain exists
    # to detect.
    import dataclasses

    L.leaves[2] = dataclasses.replace(L.leaves[2], subject_hash="b3:" + "9" * 64)
    assert not L.verify_chain()


def test_inclusion_proofs_verify_for_every_leaf_of_every_tree_size():
    for n in range(1, 18):
        L = Ledger()
        for i in range(n):
            L.record_certificate(f"b3:{i:064x}", "e0")
        root = L.root()
        for i in range(n):
            p = L.inclusion_proof(i)
            assert verify_inclusion(L.leaves[i], i, n, p, root), f"n={n} i={i}"


def test_a_tampered_inclusion_proof_is_rejected():
    L = Ledger()
    for i in range(8):
        L.record_certificate(f"b3:{i:064x}", "e0")
    root = L.root()
    p = L.inclusion_proof(3)
    bad = list(p)
    bad[0] = "0" * 64
    assert not verify_inclusion(L.leaves[3], 3, 8, bad, root)
    assert not verify_inclusion(L.leaves[3], 3, 8, p, "b3:" + "1" * 64)


def test_a_leaf_is_incapable_of_carrying_customer_content():
    """Structural privacy: the ledger holds hashes because a Leaf is a type that
    holds hashes. Publishing the root discloses nothing."""
    import dataclasses

    from veritas.judgment.ledger import Leaf

    fields = {f.name for f in dataclasses.fields(Leaf)}
    assert fields <= {"event", "subject_hash", "epoch", "seq", "prev_chain", "code"}


def test_ledger_round_trips_through_disk(tmp_path):
    L = Ledger()
    for i in range(5):
        L.record_certificate(f"b3:{i:064x}", "e0")
    p = tmp_path / "ledger.json"
    L.dump(p)
    L2 = Ledger.load(p)
    assert L2.root() == L.root()
    assert L2.verify_chain()


def test_anchoring_records_an_external_checkpoint():
    L = Ledger()
    for i in range(3):
        L.record_certificate(f"b3:{i:064x}", "e0")
    a = L.anchor("e0", "https://example.invalid/anchor/1")
    assert a.root == L.root()
    assert L.anchored_prefix == 3


# ------------------------------------------------------------ certificates


def test_certificate_replays_offline():
    e = Engine()
    c = e.certify(
        Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 150 and x >= 180"))
    )
    r = verify_offline(c)
    assert r.valid and r.reproduced and r.conservativity_ok and r.proof_ok


def test_certificate_id_is_content_addressed():
    e = Engine()
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1"))
    a = e.certify(j, record=False)
    b = Engine().certify(j, record=False)
    assert a.id == b.id, "same judgment, same policy, same library -> same certificate"


def test_certificate_reading_states_its_own_boundary():
    e = Engine()
    c = e.certify(
        Judgment(
            kind=Kind.SATISFACTION,
            proposition=parse_prop("Beam.stress <= 200[MPa]"),
            bindings=(_bound("Beam.stress", "MPa", 120),),
        )
    )
    r = c.reading()
    assert "A3" in r or "A0" in r
    assert "epoch" in r


def test_engine_cache_is_a_pure_content_addressed_function():
    e = Engine()
    j = Judgment(kind=Kind.CONSISTENCY, proposition=parse_prop("x <= 5 and x >= 1"))
    e.certify(j, record=False)
    hits_before = e.stats.hits
    e.certify(j, record=False)
    assert e.stats.hits > hits_before
