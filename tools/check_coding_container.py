"""Offline smoke test of the coding Docker backend; no model inference claim."""
import json
import tempfile
from pathlib import Path

from veritas.untrusted.coding.runner import CheckRunner


def main():
    runner = CheckRunner()
    runner.preflight()
    with tempfile.TemporaryDirectory(prefix="veritas-container-") as temp:
        root = Path(temp)
        root.chmod(0o755)
        (root / "source.py").write_text("original\n")
        script = """import os,pathlib,socket
assert os.getuid() != 0
assert 'NEBIUS_API_KEY' not in os.environ
assert pathlib.Path('source.py').read_text() == 'original\\n'
try:
    pathlib.Path('source.py').write_text('tampered')
except OSError:
    pass
else:
    raise AssertionError('source mount is writable')
assert not any(name != 'lo' for _,name in socket.if_nameindex())
pathlib.Path('/tmp/check.txt').write_text('temporary write allowed')
print('unprivileged, read-only source, no key, no network, writable temporary storage')
"""
        results = runner.run(root, [{"name": "container isolation", "argv": ["python", "-B", "-c", script], "timeout_seconds": 30}])
    print(json.dumps({"execution": runner.describe(), "checks": results}, indent=2))
    return 0 if results[0]["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
