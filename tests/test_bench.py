"""
ClaimBench's own tests — the benchmark is part of the evidence chain, so it is
held to the same standard as everything it measures: deterministic, honest
about what it cannot claim, and pinned against the defect that motivated it.
"""

from __future__ import annotations

from veritas.adapters import ci as ci_mod
from veritas.bench import generate_corpus, generate_doc, run_bench
from veritas.compile import NVersionCompiler, default_fleet
from veritas.engine import Engine


def test_corpus_is_deterministic_across_calls():
    a1, c1 = generate_corpus(7, 4)
    a2, c2 = generate_corpus(7, 4)
    assert [d.text for d in a1] == [d.text for d in a2]
    assert [d.text for d in c1] == [d.text for d in c2]
    assert [d.defects for d in a1] == [d.defects for d in a2]


def test_different_seeds_differ():
    a1, _ = generate_corpus(7, 3)
    a2, _ = generate_corpus(8, 3)
    assert [d.text for d in a1] != [d.text for d in a2]


def test_every_class_appears_and_owns_its_entity():
    docs, _ = generate_corpus(3, 8)
    seen = set()
    for d in docs:
        ents = [x.entity for x in d.defects]
        assert len(ents) == len(set(ents)), "defects must not share an entity"
        seen |= {x.cls for x in d.defects}
    assert seen == {"bound_conflict", "value_violates_bound",
                    "unit_conversion_violation", "missing_obligation"}


def test_prose_is_not_billed_as_ambiguity():
    """Pin for defect #12 (§24.12): a sentence no formalizer can read is a
    VERITAS coverage gap (`unformalisable`), never an AMBIGUOUS finding against
    the engineer. AMBIGUOUS requires two or more distinct readings to exist."""
    doc = generate_doc(1, 0, [])
    run = ci_mod.run(doc.text, Engine(), NVersionCompiler(default_fleet()))
    assert doc.n_noise > 0
    assert len(run.ambiguities) == 0
    assert len(run.unformalisable) >= doc.n_noise


def test_bench_small_run_meets_the_published_floor():
    """The shipped fleet must clear the numbers BENCHMARKS.md publishes: full
    precision and recall on the seeded corpus, zero clean-document findings,
    every certificate replaying, two runs identical. If a change degrades any
    of these, this test is the tripwire — lower the published number, never
    hide the regression."""
    r = run_bench(seed=1, n_docs=4, replay_all=True)
    assert r.deterministic is True
    assert r.false_positives == 0
    assert r.clean_docs_with_findings == 0
    assert r.recall == 1.0
    assert r.replay_ok == r.replayed
    assert r.coverage_readable == 1.0


def test_bench_result_serialises():
    r = run_bench(seed=2, n_docs=2, replay_all=False)
    d = r.as_dict()
    assert set(d["per_class_recall"]) == {
        "bound_conflict", "value_violates_bound",
        "unit_conversion_violation", "missing_obligation",
    }
    assert d["finding_digest"].startswith("b3:")
