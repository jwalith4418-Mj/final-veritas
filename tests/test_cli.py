"""
The command line, exercised.

`veritas` is the package's declared console entry point (`[project.scripts]`)
and its twelve subcommands are the surface every user touches first. Before
this file, `src/veritas/cli.py` had ZERO test coverage -- 186 statements, no
test importing the module at all, which additionally meant coverage.py never
counted it and the CI floor was computed on a denominator that silently
excluded it.

The contract these tests pin is deliberately narrow and behavioural:

  * exit codes, because CI consumes them and they are the API;
  * files actually appearing where a flag promised them;
  * malformed input producing a diagnostic and a non-zero exit rather than a
    traceback, because a traceback on bad input is an unhandled case.

They do NOT re-assert verdicts already covered by the engine, theorem and
adapter suites. A CLI test that re-derives a verdict is testing the engine
through three extra layers of indirection.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from veritas.cli import main


# --------------------------------------------------------------------- helpers

REQUIREMENTS = """
The dry mass shall not exceed 1200 kg.
The dry mass shall be at least 1500 kg.
The total impulse shall be at least 400 N*s.
"""


@pytest.fixture()
def req_file(tmp_path: Path) -> str:
    p = tmp_path / "requirements.md"
    p.write_text(REQUIREMENTS.strip() + "\n")
    return str(p)


def _run(argv, capsys):
    """Invoke the CLI and return (exit_code, stdout)."""
    code = main(argv)
    return code, capsys.readouterr().out


# ------------------------------------------------------------------ dispatch


def test_no_subcommand_exits_nonzero_rather_than_crashing(capsys):
    """argparse `required=True` must surface as SystemExit(2), not a TypeError."""
    with pytest.raises(SystemExit) as e:
        main([])
    assert e.value.code == 2


def test_unknown_subcommand_is_rejected():
    with pytest.raises(SystemExit) as e:
        main(["definitely-not-a-command"])
    assert e.value.code == 2


# --------------------------------------------------------------------- check


def test_check_emits_a_certificate_as_json(capsys):
    code, out = _run(["check", "x <= 3[kg]"], capsys)
    assert code in (0, 1), "check must return a verdict-derived exit code"
    doc = json.loads(out)
    assert "id" in doc, "a certificate without an id is not addressable"
    assert "verdict" in doc


def test_check_rejects_unparseable_input_with_exit_2(capsys):
    """A parse error is a *user* error: diagnostic on stderr, exit 2, no traceback."""
    code = main(["check", "this is not ((( CEL-V"])
    err = capsys.readouterr().err
    assert code == 2
    assert "parse error" in err.lower()


def test_check_honours_the_kind_flag(capsys):
    code, out = _run(["check", "x <= 3[kg]", "--kind", "CONSISTENCY"], capsys)
    assert code in (0, 1)
    assert json.loads(out)["id"]


# ------------------------------------------------------------------------ ci


def test_ci_reports_and_returns_a_ci_exit_code(req_file, capsys):
    code, out = _run(["ci", req_file], capsys)
    assert code in (0, 1), "ci exit code is consumed by pull-request gating"
    assert out.strip(), "ci must print a report"


def test_ci_writes_sarif_that_is_valid_json_with_a_runs_array(req_file, tmp_path, capsys):
    sarif = tmp_path / "out.sarif"
    code, _ = _run(["ci", req_file, "--sarif", str(sarif)], capsys)
    assert code in (0, 1)
    assert sarif.exists(), "--sarif promised a file"
    doc = json.loads(sarif.read_text())
    assert isinstance(doc.get("runs"), list) and doc["runs"], "SARIF needs runs[]"


def test_ci_writes_metrics_json(req_file, tmp_path, capsys):
    metrics = tmp_path / "m.json"
    code, _ = _run(["ci", req_file, "--metrics", str(metrics)], capsys)
    assert code in (0, 1)
    assert isinstance(json.loads(metrics.read_text()), dict)


def test_ci_accepts_every_declared_profile(req_file, capsys):
    from veritas.profiles import PROFILES

    for profile in ["core", *sorted(PROFILES)]:
        code, _ = _run(["ci", req_file, "--profile", profile], capsys)
        assert code in (0, 1), f"profile {profile!r} is advertised but not runnable"


def test_ci_rejects_an_undeclared_profile(req_file):
    with pytest.raises(SystemExit) as e:
        main(["ci", req_file, "--profile", "no-such-profile"])
    assert e.value.code == 2


# ----------------------------------------------------------------- consistency


def test_consistency_returns_2_when_nothing_is_checkable(tmp_path, capsys):
    """Prose with no quantitative assertion is an abstention, not a pass."""
    f = tmp_path / "prose.md"
    f.write_text("The system shall be reliable and user friendly.\n")
    code, out = _run(["consistency", str(f)], capsys)
    assert code == 2
    assert "no statement" in out.lower()


def test_consistency_writes_a_certificate_when_asked(req_file, tmp_path, capsys):
    out_json = tmp_path / "cert.json"
    code, _ = _run(["consistency", req_file, "--json", str(out_json)], capsys)
    assert code in (0, 1)
    assert out_json.exists()
    assert "verdict" in json.loads(out_json.read_text())


# --------------------------------------------------------------------- verify


def test_verify_reads_a_certificate_and_states_its_own_limits(tmp_path, capsys):
    """`verify` must state what replay does NOT cover -- that is a correctness
    property of the product, not decoration. Replay verifies the verdict, not
    the faithfulness of the formalisation, the honesty of the evidence, or that
    the theory matches reality."""
    _, out = _run(["check", "x <= 3[kg]"], capsys)
    cert = tmp_path / "c.json"
    cert.write_text(out)

    code, report = _run(["verify", str(cert)], capsys)
    assert code == 0
    assert "formalisation" in report or "formalization" in report
    assert "certificate id" in report


def test_verify_needs_no_optional_dependencies(tmp_path, capsys, monkeypatch):
    """`veritas verify` must work on a bare install, with no `[api]` extra.

    Offline re-checkability is the product's central claim: a third party
    verifies a certificate without trusting -- or installing -- the vendor's
    service stack. An import of `veritas.api.server` in the verify path pulls
    in FastAPI, an optional extra, and turned that claim into a
    ModuleNotFoundError on any default install.

    Rather than trust that the import is gone, this makes every optional
    dependency UNIMPORTABLE for the duration of the test, so a future
    reintroduction fails here instead of in a user's air-gapped environment.
    """
    import builtins

    blocked = {"fastapi", "uvicorn", "pydantic", "starlette"}
    real_import = builtins.__import__

    def guarded(name, *a, **kw):
        root = name.split(".")[0]
        if root in blocked:
            raise ModuleNotFoundError(
                f"{root} is an optional extra and must not be needed here"
            )
        return real_import(name, *a, **kw)

    for mod in list(sys.modules):
        if mod.split(".")[0] in blocked:
            monkeypatch.delitem(sys.modules, mod, raising=False)
    monkeypatch.setattr(builtins, "__import__", guarded)

    _, out = _run(["check", "x <= 3[kg]"], capsys)
    cert = tmp_path / "c.json"
    cert.write_text(out)
    code, report = _run(["verify", str(cert)], capsys)
    assert code == 0
    assert "certificate id" in report


# ---------------------------------------------------------------------- price


def test_price_runs_on_defaults(capsys):
    code, out = _run(["price"], capsys)
    assert code == 0
    assert "PRICING" in out


def test_price_accepts_a_custom_programme(capsys):
    code, out = _run(
        ["price", "--claims", "50", "--parties", "2", "--revisions", "3",
         "--coverage", "0.5", "--detection", "0.5"],
        capsys,
    )
    assert code == 0
    assert "PRICING" in out


# ------------------------------------------------------------------- selftest


def test_selftest_passes(capsys):
    """CI runs this as the binary's own audit; it must return 0."""
    code, out = _run(["selftest"], capsys)
    assert code == 0, "the shipped worked example must pass"
    assert out.strip()


# ---------------------------------------------------------------------- bench


def test_bench_is_deterministic_and_writes_both_report_formats(tmp_path, capsys):
    md, js = tmp_path / "b.md", tmp_path / "b.json"
    code, _ = _run(
        ["bench", "--seed", "1", "--docs", "2", "--md", str(md), "--json", str(js)],
        capsys,
    )
    # Non-zero here means nondeterminism or a replay failure -- the exit code
    # is the benchmark's own honesty check, so asserting 0 is the point.
    assert code == 0
    assert md.exists() and js.exists()
    assert isinstance(json.loads(js.read_text()), dict)


#: Fields that are measurements of THIS machine at THIS moment, not evidence.
#: They are legitimately different between runs; everything else must not be.
BENCH_TIMING_FIELDS = {"elapsed_s", "statements_per_s"}


def test_bench_same_seed_reproduces_every_field_except_wall_clock(tmp_path, capsys):
    """Same seed, same evidence -- byte-identical apart from timing.

    Asserted field-by-field rather than as a whole-file byte compare, because
    the report interleaves reproducible evidence (finding digest, precision,
    recall, replay counts) with wall-clock measurement (`elapsed_s`,
    `statements_per_s`) in one flat document. A byte compare therefore reports
    a difference on every single run and is worthless as a regression signal;
    it also means a consumer diffing two reports cannot see at a glance that
    the evidence was unchanged. The set of timing fields is pinned here so that
    a NEW nondeterministic field cannot be added without this test failing.
    """
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    _run(["bench", "--seed", "7", "--docs", "2", "--json", str(a)], capsys)
    _run(["bench", "--seed", "7", "--docs", "2", "--json", str(b)], capsys)
    da, db = json.loads(a.read_text()), json.loads(b.read_text())

    assert set(da) == set(db), "the report shape itself must be stable"
    differing = {k for k in da if da[k] != db[k]}
    assert differing <= BENCH_TIMING_FIELDS, (
        f"non-timing fields differ between identical seeded runs: "
        f"{sorted(differing - BENCH_TIMING_FIELDS)}"
    )
    assert da["finding_digest"] == db["finding_digest"]
    assert da["deterministic"] is True


# -------------------------------------------------------------------- explain


def test_explain_rejects_a_malformed_certificate_with_exit_2(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"not": "a certificate"}))
    code, out = _run(["explain", str(bad)], capsys)
    assert code == 2, "a malformed certificate must be REJECTED, not explained"
    assert "REJECTED" in out


# ------------------------------------------------------------- failure-matrix


def test_failure_matrix_prints_to_stdout(capsys):
    code, out = _run(["failure-matrix"], capsys)
    assert code == 0
    assert out.strip()


def test_failure_matrix_writes_markdown(tmp_path, capsys):
    md = tmp_path / "fm.md"
    code, _ = _run(["failure-matrix", "--md", str(md)], capsys)
    assert code == 0
    assert md.exists() and md.read_text().strip()


# -------------------------------------------------------------------- distill


def test_distill_consumes_metrics_written_by_ci(req_file, tmp_path, capsys):
    """The distill -> ci contract, end to end: ci writes it, distill reads it."""
    metrics = tmp_path / "run1.json"
    _run(["ci", req_file, "--metrics", str(metrics)], capsys)
    report = tmp_path / "distilled.json"
    code, out = _run(["distill", str(metrics), "--json", str(report)], capsys)
    assert code == 0
    assert report.exists()
    assert isinstance(json.loads(report.read_text()), dict)
    assert out.strip()


# ---------------------------------------------------------------------------
# The error boundary
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "argv,needle",
    [
        (["ci", "definitely-not-here.md"], "no such file"),
        (["model-status", "--provider", "yolo"], "unknown provider"),
        (["evidence-pack", "notastandard", "examples/requirements.md"], "unknown standard"),
    ],
)
def test_a_typo_produces_a_message_not_a_traceback(argv, needle, capsys):
    """Three commands answered an ordinary mistake with a stack trace.

    Each was among the first things a new reader was likely to type. A tool
    asking to be trusted with a merge gate does not get to look unfinished on
    its own error paths.
    """
    from veritas.cli import main

    code = main(argv)
    err = capsys.readouterr().err.lower()
    assert code == 2, f"a usage error must exit 2, not {code}"
    assert needle in err, f"expected {needle!r} in stderr, got: {err[:200]}"
    assert "traceback" not in err


def test_usage_errors_are_distinguishable_from_a_failed_verification():
    """Exit 2 means 'impossible request'; exit 1 means 'the answer is no'.

    Conflating them makes a mistyped path indistinguishable from a real
    contradiction in CI — which is the one place this exit code is load-bearing.
    """
    from veritas.cli import main

    assert main(["ci", "no-such-file.md"]) == 2
    # examples/requirements.md contains a genuine contradiction.
    assert main(["ci", "examples/requirements.md"]) == 1


def test_the_boundary_never_launders_a_self_reported_unsoundness():
    """The one thing this error handler must not do.

    `ConservativityViolation` and `SoundnessIncident` mean VERITAS has just
    reported *itself* unsound. Turning either into a tidy message and an exit
    code is precisely the defect class this project exists to prevent, so both
    must reach the operator as a crash.
    """
    import argparse

    from veritas.checkers.l2_smt import SoundnessIncident
    from veritas.cli import _dispatch
    from veritas.lattice import ConservativityViolation

    for exc in (ConservativityViolation, SoundnessIncident):
        def raiser(_args, e=exc):
            raise e("simulated self-report of unsoundness")

        with pytest.raises(exc):
            _dispatch(argparse.Namespace(fn=raiser))

    def bug(_args):
        raise ZeroDivisionError("an ordinary defect")

    with pytest.raises(ZeroDivisionError):
        _dispatch(argparse.Namespace(fn=bug))
