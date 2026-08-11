"""Every number this project states *about itself* must be one it measured.

`test_web_data_is_honest.py` guards the machine-generated payload (`data.json`
-> `data.js`) and it works. It has a hole the width of the product: it does not
look at the **prose**, and the prose is where humans read. Three stale
self-claims were sitting in the shop window when this file was written, all of
them found by grep in under a minute:

  * `web/index.html` <meta description> said "720 tests"; the suite collected 927.
  * `docs/JUDGES.md` — the *judge-facing* document — said "682 passed, 38
    skipped"; the suite passes 927 and skips none.
  * the version string was simultaneously "1.0.0" (`__init__.py`), "5.0.0"
    (`pyproject.toml`), "V5" (`data.js`) and "V6" (the changelog and the
    release artifact).

None of these was a wrong verdict. All three were the system describing itself
slightly more favourably, or just more carelessly, than it had checked — which
is the failure this repository exists to make impossible, committed by the
repository, in the one place a stranger looks first.

So the rule is now: a number about VERITAS may appear in human-readable text
only if it equals a number VERITAS measured. Enforced here.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

#: Every human-facing surface that makes claims about the repository.
SURFACES = (
    "README.md",
    "MODELS.md",
    "docs/JUDGES.md",
    "docs/DEMO_SCRIPT.md",
    "web/index.html",
)


def _measured() -> dict:
    return json.loads((ROOT / "web" / "data.json").read_text())["meta"]


def _collected_now() -> int:
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only"],
        cwd=ROOT, capture_output=True, text=True, timeout=600, check=False,
    )
    m = re.search(r"(\d+)\s+tests?\s+collected", r.stdout)
    if m:
        return int(m.group(1))
    return sum(int(x) for x in re.findall(r"^\S+\.py:\s*(\d+)$", r.stdout, re.M))


def test_the_exported_test_count_is_still_true():
    """data.json is measured at export time and then frozen. Code keeps moving."""
    assert _measured()["collected_tests"] == _collected_now(), (
        "web/data.json's test count is stale — rerun `python tools/export_web_data.py`"
    )


def test_no_surface_quotes_a_test_count_it_did_not_measure():
    """`N tests`, `N passed`, `N skipped` anywhere in prose must be the real N."""
    truth = _measured()["collected_tests"]
    bad = []
    for rel in SURFACES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for m in re.finditer(r"(\d[\d,]*)\s+(?:tests?|passed)\b", text):
            n = int(m.group(1).replace(",", ""))
            if n != truth:
                bad.append(f"{rel}: claims {n}, measured {truth} ({m.group(0)!r})")
        for m in re.finditer(r"(\d[\d,]*)\s+skipped\b", text):
            if int(m.group(1).replace(",", "")) != 0:
                bad.append(f"{rel}: claims {m.group(0)!r}; the dev extra exists so nothing skips")
    assert not bad, "stale self-description:\n  " + "\n  ".join(bad)


def test_no_surface_quotes_a_theorem_count_it_did_not_measure():
    truth = _measured()["theorems"]
    bad = []
    for rel in SURFACES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for m in re.finditer(r"(\d+)\s+(?:machine-checked\s+)?theorems?\b", text):
            if int(m.group(1)) != truth:
                bad.append(f"{rel}: claims {m.group(0)!r}, documented {truth}")
    assert not bad, "stale theorem count:\n  " + "\n  ".join(bad)


def test_the_version_string_is_one_string():
    """Four files, one identity. A project that cannot say which version it is
    has no business issuing content-addressed certificates."""
    from veritas import __version__

    pyproject = (ROOT / "pyproject.toml").read_text()
    declared = re.search(r'^version\s*=\s*"([^"]+)"', pyproject, re.M).group(1)
    exported = json.loads((ROOT / "web" / "data.json").read_text(encoding="utf-8"))["meta"]["version"]

    assert declared == __version__, (
        f"pyproject declares {declared!r}; veritas.__version__ is {__version__!r}"
    )
    assert exported == __version__, (
        f"web/data.json publishes {exported!r}; veritas.__version__ is {__version__!r}"
    )


def test_the_changelog_documents_the_version_being_shipped():
    from veritas import __version__

    major = __version__.split(".")[0]
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert re.search(rf"^##\s*V?{re.escape(major)}\b", changelog, re.M), (
        f"CHANGELOG.md has no entry for the shipped major version V{major}"
    )


def test_ci_workflows_reference_only_files_that_exist():
    """A workflow naming a renamed test file is a build that is already red.

    `model-plane.yml` ran `pytest tests/test_gemini_plane.py` for the whole life
    of a rename — the job could only fail, and nothing in the repository noticed,
    because a broken workflow is invisible until someone reads the Actions tab.
    """
    import re

    wf = ROOT / ".github" / "workflows"
    referenced: set = set()
    for f in wf.glob("*.yml"):
        text = f.read_text(encoding="utf-8")
        referenced |= {(f.name, m) for m in re.findall(r"(tests/test_[a-z0-9_]+\.py)", text)}
        referenced |= {(f.name, m) for m in re.findall(r"(tools/[a-z0-9_]+\.py)", text)}

    missing = sorted(f"{wf_name}: {path}" for wf_name, path in referenced if not (ROOT / path).exists())
    assert not missing, f"CI workflows reference files that do not exist: {missing}"


def test_ci_workflows_invoke_only_real_cli_commands():
    """Same failure shape, one layer up: a renamed subcommand in a workflow."""
    import re

    cli_src = (ROOT / "src" / "veritas" / "cli.py").read_text(encoding="utf-8")
    real = set(re.findall(r"add_parser\(\s*[\"']([a-z-]+)", cli_src))
    real |= set(re.findall(r"for _name in \(([^)]*)\)", cli_src)[0].replace('"', "").split(", ")) \
        if "for _name in (" in cli_src else set()
    assert real

    bad = []
    for f in (ROOT / ".github" / "workflows").glob("*.yml"):
        for m in re.findall(r"^\s*(?:run:\s*)?veritas\s+([a-z-]+)", f.read_text(encoding="utf-8"), re.M):
            if m not in real:
                bad.append(f"{f.name}: veritas {m}")
    assert not bad, f"CI workflows invoke non-existent subcommands: {bad}"
