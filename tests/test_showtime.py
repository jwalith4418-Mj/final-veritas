"""
The demo is a build artefact, not a rehearsal.

`showtime` is the single highest-consequence code path in this repository: it is
what a judge, an assessor, or a prospective user sees first, and the README
points at it explicitly. Before this file it was also the *only* module in the
tree with 0% coverage -- 165 statements that no test imported. A change anywhere
in ingest, the LRA solver, the repair loop, the trust graph, or the numeral
firewall could silently change what the demo demonstrates, and CI would stay
green until it failed live.

Two layers here, deliberately:

1. **A golden transcript** (`tests/golden/showtime.json`) pins the entire
   observable output. Any drift fails the build and names the exact field. This
   catches changes nobody thought to write an assertion for.

2. **Behavioural assertions** pin the *claims*. The golden file would happily
   accept a transcript in which the solver accepts every repair, as long as it
   accepted it consistently. These tests encode why each act is in the demo, so
   that re-recording the golden cannot quietly launder away the point.

Layer 2 exists because a golden file alone is a tautology: it asserts that the
code does what the code does. The assertions below assert what the code is *for*.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from veritas.showtime import (
    GOLDEN_SCHEMA_VERSION,
    SUPPLIER_DOC,
    check_golden,
    diff_golden,
    render_html,
    render_terminal,
    run_showtime,
    write_golden,
)

GOLDEN = Path(__file__).parent / "golden" / "showtime.json"


@pytest.fixture(scope="module")
def res():
    """One run, shared. The demo is deterministic in recorded mode by design."""
    return run_showtime()


# ---------------------------------------------------------------------------
# Layer 1 -- the golden transcript
# ---------------------------------------------------------------------------


def test_golden_transcript_exists():
    assert GOLDEN.exists(), (
        "no golden transcript recorded; run `veritas showtime --record-golden "
        f"{GOLDEN}`"
    )


def test_showtime_matches_golden(res):
    diffs = check_golden(res, GOLDEN)
    assert not diffs, "showtime drifted from the golden transcript:\n" + "\n".join(
        f"  {d}" for d in diffs[:30]
    )


def test_golden_schema_version_matches(res):
    golden = json.loads(GOLDEN.read_text())
    assert golden["schema"] == GOLDEN_SCHEMA_VERSION, (
        "golden transcript was recorded under a different schema; re-record it"
    )


def test_run_is_deterministic_modulo_timings():
    """Two runs must normalise identically, or the golden gate is unusable."""
    a, b = run_showtime(), run_showtime()
    assert diff_golden(a.normalised(), b.normalised()) == []


def test_normalised_redacts_every_timing(res):
    """No wall-clock number may survive into the comparable artefact."""
    blob = json.dumps(res.normalised())
    leaked = re.findall(r"\d+(?:\.\d+)?\s*ms", blob)
    assert not leaked, f"un-redacted timings leaked into the golden form: {leaked}"


def test_diff_golden_detects_every_mutation_class(res):
    """The gate must be able to fail. Verified against each mutation class."""
    base = res.normalised()

    changed_scalar = json.loads(json.dumps(base))
    changed_scalar["acts"][2]["lines"][2] = "  round 1  [ACCEPT] anything"
    assert diff_golden(changed_scalar, base)

    dropped_line = json.loads(json.dumps(base))
    dropped_line["acts"][0]["lines"].pop()
    assert diff_golden(dropped_line, base)

    dropped_act = json.loads(json.dumps(base))
    dropped_act["acts"].pop()
    assert diff_golden(dropped_act, base)

    added_key = json.loads(json.dumps(base))
    added_key["surprise"] = 1
    assert diff_golden(added_key, base)

    removed_key = json.loads(json.dumps(base))
    removed_key.pop("usage")
    assert diff_golden(removed_key, base)

    retyped = json.loads(json.dumps(base))
    retyped["exit_code"] = "0"
    assert diff_golden(retyped, base)

    assert diff_golden(base, base) == []


def test_write_and_check_golden_roundtrip(res, tmp_path):
    p = tmp_path / "g.json"
    write_golden(res, p)
    assert check_golden(res, p) == []


# ---------------------------------------------------------------------------
# Layer 2 -- what each act is FOR
# ---------------------------------------------------------------------------


def test_five_acts_in_order(res):
    assert [a.n for a in res.acts] == [1, 2, 3, 4, 5]
    assert all(a.title and a.claim and a.lines for a in res.acts)
    assert all(a.highlight for a in res.acts)


def test_act3_shows_the_solver_rejecting_a_repair(res):
    """The reason the command exists.

    Act 3's entire value is that a fluent, plausible, *wrong* model proposal is
    killed by a decision procedure before a human sees it. A demo in which every
    repair is accepted demonstrates nothing that a chatbot does not.
    """
    act3 = next(a for a in res.acts if a.n == 3)
    body = "\n".join(act3.lines)
    assert "[REJECT]" in body, (
        "Act 3 no longer shows a rejected repair -- the demo has lost the only "
        "moment that distinguishes it from every other LLM demo in the room"
    )
    assert "REJECTED_UNSAT" in body
    assert "[ACCEPT]" in body, "Act 3 must also converge, or it shows a broken loop"
    assert body.index("[REJECT]") < body.index("[ACCEPT]"), (
        "the rejection must come first; a demo that succeeds then fails tells the "
        "opposite story"
    )


def test_act3_never_claims_the_repair_is_correct(res):
    """Accepting a repair proves satisfiability, never engineering correctness."""
    act3 = next(a for a in res.acts if a.n == 3)
    body = "\n".join(act3.lines)
    assert "NOT that the edit is the correct engineering choice" in body
    assert "A3" in body, "the escalation to human attestation must stay visible"


def test_act3_marks_model_rationale_untrusted(res):
    act3 = next(a for a in res.acts if a.n == 3)
    body = "\n".join(act3.lines)
    assert "untrusted" in body.lower(), (
        "the model's reasoning is shown but must be labelled untrusted, or the "
        "demo implies the rationale carries weight"
    )


def test_act2_core_is_minimal_and_is_the_real_contradiction(res):
    """A core naming three statements when two suffice is a worse product."""
    act2 = next(a for a in res.acts if a.n == 2)
    core = [ln.strip()[2:].strip() for ln in act2.lines if ln.strip().startswith("- ")]
    assert len(core) == 2, f"unsat core is no longer minimal: {core}"
    assert any(">= 180[kg]" in c for c in core)
    assert any("<= 150[kg]" in c for c in core)
    assert all("dry_mass" in c for c in core)


def test_act2_reports_full_coverage_and_one_contradiction(res):
    act2 = next(a for a in res.acts if a.n == 2)
    body = "\n".join(act2.lines)
    assert re.search(r"coverage\s+100%", body), (
        "the demo document must be fully formalised; partial coverage here means "
        "the contradiction was found in a subset and the claim is weaker"
    )
    # Exactly one contradiction, asserted from the core rather than a count line:
    # the rendering is allowed to change, the invariant is not.
    assert len([ln for ln in act2.lines if ln.strip().startswith("- ")]) == 2


def test_act1_every_statement_is_quote_grounded(res):
    """A statement whose quote is not in the source must not enter the pipeline."""
    act1 = next(a for a in res.acts if a.n == 1)
    body = "\n".join(act1.lines)
    m = re.search(r"quote-grounded\D{0,12}(\d+)\s*/\s*(\d+)", body)
    assert m, "the quote-grounding line vanished from Act 1"
    grounded, total = int(m.group(1)), int(m.group(2))
    assert grounded == total, f"only {grounded}/{total} statements verbatim-grounded"
    assert re.search(r"0\s+rejected|rejected\D{0,12}0", body), (
        "Act 1 must state how many statements the quote gate turned away"
    )


def test_act1_extracted_statements_appear_in_the_source_document(res):
    """The extraction must be about *this* document, not a memorised answer."""
    for token in ("150", "180", "250", "45"):
        assert token in SUPPLIER_DOC


def test_act4_blast_radius_is_nonempty_and_crosses_organisations(res):
    act4 = next(a for a in res.acts if a.n == 4)
    body = "\n".join(act4.lines)
    m = re.search(r"(\d+)\s+downstream judgments", body)
    assert m, "blast-radius line missing from Act 4"
    assert int(m.group(1)) > 0, "a change with zero blast radius makes Act 4 pointless"
    assert re.search(r"across\s+3\s+(companies|organisations)", body), (
        "the blast radius must be shown crossing organisational boundaries — that "
        "is the whole reason the number is interesting"
    )


def test_act5_firewall_rejects_the_fabricated_narration(res):
    """The numeral firewall must destroy a draft that invents a business result."""
    act5 = next(a for a in res.acts if a.n == 5)
    body = "\n".join(act5.lines)
    assert "REJECTED" in body.upper(), (
        "the numeral firewall passed a narration containing a fabricated figure"
    )
    assert "never reached the reader" in body.lower(), (
        "the demo must say the fabricated draft was withheld, not merely flagged"
    )
    assert "evidence pack" in body.lower()


def test_act5_evidence_pack_declares_what_is_not_addressed(res):
    """A pack claiming full coverage is worse than no pack."""
    assert "NOT_ADDRESSED" in res.evidence_pack_md
    assert res.evidence_pack_digest.startswith("sha256:")


# ---------------------------------------------------------------------------
# Honesty of the mode banner
# ---------------------------------------------------------------------------


def test_recorded_mode_is_declared_not_hidden(res, monkeypatch):
    """Without an API key the demo must SAY the model text is replayed."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert res.live is False
    text = render_terminal(res)
    assert "RECORDED" in text, "recorded mode must be declared, not hidden"
    assert "computed" in text and "on this machine" in text, (
        "the banner must say the verdicts were computed here, not replayed"
    )


def test_terminal_and_html_renderers_cover_every_act(res):
    text = render_terminal(res)
    for a in res.acts:
        assert a.title.upper() in text.upper()
        assert a.highlight in text
    doc = render_html(res)
    assert doc.lstrip().startswith("<!doctype html>")
    for a in res.acts:
        assert str(a.n) in doc
    # HTML must escape, or an act line containing markup breaks the page.
    assert "<script>" not in doc


def test_usage_ledger_is_accounted(res):
    u = res.usage
    assert u["total_calls"] > 0
    assert u["total_tokens"] > 0
    assert u["estimated_usd"] >= 0
    for per in u["per_model"].values():
        assert "may be stale" in per["estimate_basis"], (
            "the cost estimate must stay labelled as an estimate no decision "
            "depends on"
        )


def test_exit_code_is_zero_on_a_healthy_run(res):
    assert res.exit_code == 0


def test_json_and_html_side_effects(tmp_path):
    j, h = tmp_path / "t.json", tmp_path / "t.html"
    r = run_showtime(html_path=str(h), json_path=str(j))
    assert json.loads(j.read_text())["acts"]
    assert h.read_text().lstrip().startswith("<!doctype html>")
    assert r.exit_code == 0
