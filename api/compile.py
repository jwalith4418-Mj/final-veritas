"""POST /api/compile {"statement": "..."} — N-version compile; candidates are UNTRUSTED."""
# `handler` must be a class and `src/` must be on the path before the import:
# see api/README.md. Both are platform facts, neither is visible from the code.
import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if _SRC.is_dir() and str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from veritas.api.serverless import make_handler, route


class handler(make_handler(*route("/api/compile"))):
    """`/api/compile`, as Vercel's Python runtime expects to find it."""
