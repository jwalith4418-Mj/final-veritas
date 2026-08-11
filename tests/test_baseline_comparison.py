"""The comparison that makes the headline number mean something.

`precision 1.00 / recall 1.00` is not evidence on its own. These tests pin what a
*steelmanned* regex detector scores on the identical corpus, so the claim being
made is always the honest one: where the gap is, and where there isn't one.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

from baseline_bench import baseline_findings  # noqa: E402

from veritas.bench.seeded import generate_corpus  # noqa: E402


def _score():
    defective, clean = generate_corpus(seed=1, n_docs=24)
    tp = fn = fp = 0
    per_class: dict = {}
    for doc in defective:
        truth = {d.entity for d in doc.defects}
        got = baseline_findings(doc.text)
        tp += len(truth & got)
        fn += len(truth - got)
        fp += len(got - truth)
        for d in doc.defects:
            s = per_class.setdefault(d.cls, [0, 0])
            s[0] += 1
            s[1] += 1 if d.entity in got else 0
    fp += sum(len(baseline_findings(d.text)) for d in clean)
    return tp / (tp + fn), tp / (tp + fp) if tp + fp else 0.0, per_class


def test_a_regex_cannot_find_a_judgment_that_was_never_written():
    """The whole measured gap, in one assertion.

    A pattern matches text. `missing_obligation` is the absence of text, so the
    baseline scores exactly zero on it and no amount of better regex changes
    that. This is the class the README calls "the failure mode that actually
    loses spacecraft", and it is the one a competitor cannot reach by trying
    harder at the same approach.
    """
    _, _, per_class = _score()
    seeded, found = per_class["missing_obligation"]
    assert seeded > 0, "the corpus must actually seed this class"
    assert found == 0, (
        "the regex baseline found a missing obligation, which would mean either "
        "the corpus or this test is not measuring what it claims"
    )


@pytest.mark.parametrize(
    "cls", ["bound_conflict", "value_violates_bound", "unit_conversion_violation"]
)
def test_the_baseline_ties_on_defects_visible_in_the_text(cls):
    """Stated because it is the unflattering half and must not quietly rot.

    On this corpus a good regex matches VERITAS on every text-visible class,
    unit conversion included. Any future claim that these classes are where the
    value lies has to change this test first, and explain why.
    """
    _, _, per_class = _score()
    seeded, found = per_class[cls]
    assert found == seeded, (
        f"baseline recall on {cls} moved to {found}/{seeded}; if VERITAS now beats "
        f"a regex here, say so with the number rather than by deleting the test"
    )


def test_the_baseline_reports_the_corpus_flatters_it():
    """A benchmark that hides its own weakness is the defect class this repo hunts."""
    out = subprocess.run(
        [sys.executable, str(ROOT / "tools" / "baseline_bench.py")],
        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
    ).stdout.lower()
    assert "template-generated" in out, "the corpus's best-case-for-regex bias must be stated"
    assert "kill-signal 1" in out, "unmeasured wild-document coverage must stay named"
    assert "silently" in out, "the silent-failure finding is the durable argument; keep it"
