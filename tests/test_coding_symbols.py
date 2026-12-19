"""AST-located declaration edits must be exact, bounded and namespace-aware."""
import ast

import pytest

from veritas.untrusted.coding.workspace import apply_candidate, python_symbols


SOURCE = '''class A:
    @staticmethod
    def same():
        return 0

class B:
    @staticmethod
    def same():
        return 0
'''


def setup(tmp_path):
    file = tmp_path / "module.py"
    file.write_text(SOURCE)
    return file, {"editable_files": ["module.py"]}


def test_qualified_symbol_disambiguates_identical_text_and_preserves_decorators(tmp_path):
    file, spec = setup(tmp_path)
    patch = apply_candidate(tmp_path, spec, {"summary": "Update A only", "edits": [
        {"path": "module.py", "symbol": "A.same", "new_lines": ["def same():", "    return 123"]}]})
    parsed = ast.parse(file.read_text())
    assert parsed.body[0].body[0].body[0].value.value == 123
    assert parsed.body[1].body[0].body[0].value.value == 0
    assert file.read_text().count("@staticmethod") == 2
    assert "+        return 123" in patch
    assert python_symbols(SOURCE) == ["A", "A.same", "B", "B.same"]


@pytest.mark.parametrize("symbol,lines", [
    ("A.missing", ["def missing():", "    return 1"]),
    ("A.same", ["def renamed():", "    return 1"]),
    ("A.same", ["def same():", "    return 1", "raise RuntimeError()"]),
    ("A.same", ["@staticmethod", "def same():", "    return 1"]),
    ("A.same", ["def same(:"]),
    ("A.same", ["def same():\n    return 1"]),
    ("A..same", ["def same():", "    return 1"]),
])
def test_invalid_symbol_edits_leave_all_source_unchanged(tmp_path, symbol, lines):
    file, spec = setup(tmp_path)
    with pytest.raises(ValueError):
        apply_candidate(tmp_path, spec, {"summary": "Invalid", "edits": [
            {"path": "module.py", "symbol": symbol, "new_lines": lines}]})
    assert file.read_text() == SOURCE


def test_overlapping_class_and_method_edits_are_atomic(tmp_path):
    file, spec = setup(tmp_path)
    with pytest.raises(ValueError, match="overlap"):
        apply_candidate(tmp_path, spec, {"summary": "Overlap", "edits": [
            {"path": "module.py", "symbol": "A", "new_lines": ["class A:", "    pass"]},
            {"path": "module.py", "symbol": "A.same", "new_lines": ["def same():", "    return 1"]}]})
    assert file.read_text() == SOURCE


def test_legacy_policy_cannot_silently_accept_symbol_edits(tmp_path):
    file, spec = setup(tmp_path)
    with pytest.raises(ValueError, match="symbol-edit policy"):
        apply_candidate(tmp_path, spec, {"summary": "Legacy rejection", "edits": [
            {"path": "module.py", "symbol": "A.same", "new_lines": ["def same():", "    return 1"]}]}, allow_symbols=False)
    assert file.read_text() == SOURCE
