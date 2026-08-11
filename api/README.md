# `api/` — the Vercel surface

Nine three-line shims. Every one of them looks itself up in
`veritas.api.serverless.ROUTES`, which is the single routing table shared with
`dev_server.py`, the FastAPI app and the Cloud Run handler.
`tests/test_web_data_is_honest.py` fails the build if they disagree.

Two deployment facts are load-bearing in each shim, and both are invisible
from the code alone. They are written once, here, rather than nine times.

## 1. `handler` must be a **class**

Vercel's Python analyser (`@vercel/python-analysis.findAppOrHandler`) resolves
the entrypoint by looking for a top-level `app`, `application` or `handler`
**class or function definition**. It parses the module; it does not import it.

```python
handler = make_handler(*route("/api/check"))   # analyser returns None
class handler(make_handler(*route("/api/check"))): ...   # analyser returns "handler"
```

The first form is what shipped. It reads correctly, it is correct Python, and
`make_handler` genuinely returns a `BaseHTTPRequestHandler` subclass — but the
platform never gets far enough to run it. Measured directly against Vercel's
own analyser, all nine shims resolved to `None`.

`tests/test_vercel_deployment.py` now runs that same rule over `api/*.py`.

## 2. Nothing guarantees the package is installed

`pyproject.toml` declares `dependencies = []`, and that is deliberate: the
deterministic plane has no third-party dependencies, which is what makes
air-gapped deployment cheap. But it also means a dependency install has nothing
to do, and the `veritas` package itself is not a dependency of anything.
`requirements.txt` contains `.` to force `pip install .`, and Vercel prefers
`pyproject.toml` when both are present.

So each shim puts `src/` on `sys.path` before importing. The source tree ships
with the deployment either way, so this is an unconditional guarantee replacing
an assumption about install behaviour we do not control. If the package *is*
installed, the inserted path resolves to the same code.

## Python version

`.python-version` pins 3.12. `vercel.json` cannot: its `functions.runtime` key
takes "the npm package name of a Runtime, including its version" — a value like
`"python3.12"` is rejected at build time with `invalid_function_runtime`, and
the deployment fails before a single function is built.
