"""The deploy configuration, held to the same standard as the engine.

`vercel.json` and `api/*.py` were the last unguarded surface in this repository:
1186 tests, and not one of them read the file that decides whether any of it is
reachable. Two defects were living there, and both have the shape this project
keeps finding in itself — code that reads correctly, describes itself
accurately, and is never executed by the thing it claims to configure.

1. `functions."api/*.py".runtime` was `"python3.12"`. Vercel's schema defines
   that key as "the npm package name of a Runtime, including its version";
   `detectBuilders` rejects anything else with `invalid_function_runtime` and
   returns **no builders at all**. The whole deployment failed at build, before
   a function was compiled. The Python version belongs in `.python-version`.

2. Every shim bound `handler` by assignment. Vercel's analyser *parses* the
   module looking for a top-level `app` / `application` / `handler`
   **definition** — it does not import it, so a name bound to a class object at
   runtime is not a name it can see. All nine resolved to `None`.

Neither is detectable by running the code, which is why these are static
checks. They encode the platform's rules, not ours; the citations are in
`api/README.md`.
"""

from __future__ import annotations

import ast
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.request import urlopen

import pytest

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "api"
SHIMS = sorted(API_DIR.glob("*.py"))

#: Vercel resolves an entrypoint by looking for one of these bound by a `class`
#: or `def` statement. Assignment does not count.
ENTRYPOINT_NAMES = ("app", "application", "handler")

#: `functions.runtime`, when set at all, is an npm package specifier: a name
#: optionally scoped, then `@`, then a version. `"python3.12"` is not one.
RUNTIME_RE = re.compile(r"^(@[^/@]+/)?[^/@]+@.+$")


@pytest.fixture(scope="module")
def vercel_config() -> dict:
    return json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))


def _entrypoint_of(source: str) -> str | None:
    """Vercel's resolution rule, reimplemented over the AST.

    Mirrors `@vercel/python-analysis.findAppOrHandler`: only a top-level
    `class X` or `def X` counts, which is exactly the distinction the shims
    used to fall on the wrong side of.
    """
    for node in ast.parse(source).body:
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in ENTRYPOINT_NAMES:
                return node.name
    return None


def test_there_are_shims_to_check() -> None:
    """A rename that empties `api/` must not silently pass every test below."""
    assert len(SHIMS) >= 9, f"expected the full API surface in api/, found {SHIMS}"


@pytest.mark.parametrize("shim", SHIMS, ids=lambda p: p.name)
def test_shim_defines_a_handler_vercel_can_resolve(shim: Path) -> None:
    """`handler = f(...)` is invisible to the platform. `class handler(...)` is not."""
    found = _entrypoint_of(shim.read_text(encoding="utf-8"))
    assert found == "handler", (
        f"{shim.relative_to(ROOT)} does not define a top-level `handler` class or "
        f"function (resolved: {found!r}). Vercel parses this file without importing "
        f"it, so binding `handler` by assignment deploys a function the platform "
        f"cannot find. See api/README.md."
    )


@pytest.mark.parametrize("shim", SHIMS, ids=lambda p: p.name)
def test_shim_puts_the_source_tree_on_the_path(shim: Path) -> None:
    """`dependencies = []` is deliberate, so nothing installs the package for us.

    The bundle always carries `src/`; the shim must use it rather than assume an
    install step that this project gives the platform no reason to perform.
    """
    src = shim.read_text(encoding="utf-8")
    assert 'parents[1] / "src"' in src and "sys.path.insert" in src, (
        f"{shim.relative_to(ROOT)} imports `veritas` without guaranteeing it is "
        f"importable. See api/README.md."
    )
    # The guarantee is worthless if it lands after the import it protects.
    assert src.index("sys.path.insert") < src.index("from veritas"), (
        f"{shim.relative_to(ROOT)} adjusts sys.path after importing veritas"
    )


@pytest.mark.parametrize("shim", SHIMS, ids=lambda p: p.name)
def test_shim_handler_is_a_real_request_handler(shim: Path) -> None:
    """Static shape is necessary, not sufficient — the class must also work."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"_shim_{shim.stem}", shim)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    handler = getattr(module, "handler", None)
    assert isinstance(handler, type) and issubclass(handler, BaseHTTPRequestHandler), (
        f"{shim.relative_to(ROOT)} exports {handler!r}, which Vercel cannot serve"
    )


def test_function_runtime_is_never_a_bare_python_version(vercel_config: dict) -> None:
    """The defect that failed the build, as a rule rather than a memory."""
    for pattern, cfg in vercel_config.get("functions", {}).items():
        runtime = cfg.get("runtime")
        if runtime is None:
            continue  # correct: Vercel infers @vercel/python from the extension
        assert RUNTIME_RE.match(runtime), (
            f"functions[{pattern!r}].runtime = {runtime!r} is not an npm package "
            f"specifier. Vercel rejects it with `invalid_function_runtime` and "
            f"builds nothing. Pin the interpreter in .python-version instead."
        )


def test_memory_is_not_pinned_in_vercel_json(vercel_config: dict) -> None:
    """`functions.memory` is refused outright when Fluid compute is on.

    Fluid is the default for new projects, so a `memory` key that is merely
    unnecessary on one project is a hard build failure on another. The defaults
    exceed what these functions need in either mode.
    """
    for pattern, cfg in vercel_config.get("functions", {}).items():
        assert "memory" not in cfg, (
            f"functions[{pattern!r}] sets memory; that key cannot be used with "
            f"Fluid compute enabled. Set it in the project dashboard if it is "
            f"ever actually needed."
        )


def test_python_version_is_pinned_and_supported() -> None:
    """Carried over from the `runtime` key that could not legally express it."""
    pin = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert pin in {"3.12", "3.13", "3.14"}, (
        f".python-version pins {pin!r}, which Vercel does not offer; it would "
        f"silently fall back to the default interpreter"
    )
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    floor = re.search(r'requires-python\s*=\s*">=(\d+\.\d+)"', pyproject)
    assert floor, "pyproject.toml no longer declares a requires-python floor"
    assert tuple(map(int, pin.split("."))) >= tuple(map(int, floor.group(1).split("."))), (
        f".python-version ({pin}) is below the package's requires-python floor "
        f"({floor.group(1)}); the deployed interpreter could not install it"
    )


def test_every_asset_the_page_loads_is_served(vercel_config: dict) -> None:
    """The page is rewritten out of `web/`; a missing rewrite is a blank demo."""
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    relative = {
        m for m in re.findall(r'(?:src|href)="([^"#:]+)"', html) if not m.startswith("/")
    }
    for asset in relative:
        assert (ROOT / "web" / asset).is_file(), (
            f"web/index.html loads {asset!r}, which does not exist in web/"
        )

    rewrites = vercel_config.get("rewrites", [])
    assert any(r["source"] == "/" and r["destination"].startswith("/web/") for r in rewrites), (
        "no rewrite maps / to the page; the deployment would serve a directory listing"
    )
    assert any("api/" in r["source"] for r in rewrites), (
        "the catch-all rewrite must exclude /api/, or every endpoint resolves to a "
        "static file that does not exist"
    )


def test_csp_admits_every_origin_the_page_actually_uses(vercel_config: dict) -> None:
    """A CSP that blocks the demo's own fonts is a self-inflicted broken page."""
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    origins = {
        re.match(r"https://[^/]+", u).group(0)
        for u in re.findall(r'https://[^"\'\s)]+', html)
    }
    csp = next(
        h["value"]
        for entry in vercel_config["headers"]
        for h in entry["headers"]
        if h["key"] == "Content-Security-Policy"
    )
    for origin in origins:
        assert origin in csp, (
            f"web/index.html loads from {origin} but the CSP in vercel.json does "
            f"not list it; the browser will refuse the request"
        )


def test_a_shim_answers_a_real_request() -> None:
    """End to end over a socket, through the shim Vercel will actually import.

    `test_serverless_api.py` proves `make_handler` speaks HTTP. This proves the
    deployed file does — the two were only ever assumed to be the same object.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("_shim_health", API_DIR / "health.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    server = HTTPServer(("127.0.0.1", 0), module.handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    try:
        with urlopen(f"http://127.0.0.1:{server.server_address[1]}/api/health") as r:
            assert r.status == 200
            payload = json.loads(r.read())
    finally:
        server.server_close()

    assert payload["ok"] is True
    assert payload["verdict_from_model"] is False, (
        "the deployed health endpoint must keep asserting the invariant"
    )
