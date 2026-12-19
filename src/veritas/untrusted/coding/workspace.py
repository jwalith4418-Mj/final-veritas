"""Recorded source snapshots and strict bounds on untrusted candidate edits."""
from __future__ import annotations

import difflib
import ast
import hashlib
import io
import json
import re
import subprocess
import tarfile
import textwrap
from pathlib import Path, PurePosixPath


def relative_path(value):
    if (not isinstance(value, str) or not value or value == "." or "\\" in value
            or ":" in value or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("Paths must be relative POSIX paths")
    path = PurePosixPath(value)
    if path.is_absolute() or str(path) != value or any(
        part.lower() in {".", "..", ".git"} or part.endswith((" ", ".")) for part in path.parts
    ):
        raise ValueError("Unsafe or non-canonical path: " + value)
    if any(re.match(r"(?i)^(con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\.|$)", p) for p in path.parts):
        raise ValueError("Reserved path: " + value)
    return value


def task_spec(raw):
    if not isinstance(raw, dict):
        raise ValueError("Task must be a JSON object")
    instruction = raw.get("instruction")
    if not isinstance(instruction, str) or not instruction.strip() or len(instruction) > 12000:
        raise ValueError("instruction must contain 1 to 12000 characters")
    result = {"instruction": instruction}
    for key in ("context_files", "editable_files"):
        values = raw.get(key)
        if not isinstance(values, list) or not values or len(values) > 30:
            raise ValueError(key + " must list 1 to 30 explicit files")
        result[key] = list(dict.fromkeys(relative_path(p) for p in values))
        for name in result[key]:
            if any(p.startswith(".") for p in PurePosixPath(name).parts) or name.endswith((".pem", ".key")):
                raise ValueError("Hidden files and key material cannot be sent to the model")
    if not set(result["editable_files"]) <= set(result["context_files"]):
        raise ValueError("Every editable file must also be a context file")
    for name in result["editable_files"]:
        parts = PurePosixPath(name).parts
        if any(p.lower() in {"tests", "test", "__tests__"} for p in parts) or re.search(
            r"(^test_|_test\.|\.test\.|\.spec\.)", parts[-1], re.I
        ):
            raise ValueError("Verification files cannot be editable")
        if PurePosixPath(name).suffix not in {".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".c", ".h", ".cpp", ".java"}:
            raise ValueError("Only explicit source-code files can be edited")
    checks = raw.get("checks")
    if not isinstance(checks, list) or not checks or len(checks) > 10:
        raise ValueError("At least one caller-defined check is required (maximum 10)")
    result["checks"] = []
    names = set()
    for check in checks:
        if not isinstance(check, dict):
            raise ValueError("Each check must be an object")
        name, argv = check.get("name"), check.get("argv")
        timeout = check.get("timeout_seconds", 60)
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Check names must be nonempty and unique")
        if not isinstance(argv, list) or not argv or any(not isinstance(a, str) or not a or "\0" in a for a in argv):
            raise ValueError("Checks require a nonempty argv array, not a shell string")
        if type(timeout) is not int or not 1 <= timeout <= 300:
            raise ValueError("Check timeout must be 1 to 300 seconds")
        names.add(name)
        normalized = {"name": name, "argv": argv, "timeout_seconds": timeout}
        if "expected_json" in check:
            try:
                encoded = json.dumps(check["expected_json"], allow_nan=False, sort_keys=True)
            except (TypeError, ValueError):
                raise ValueError("expected_json must contain finite JSON values") from None
            if len(encoded.encode("utf-8")) > 30000:
                raise ValueError("expected_json must fit within the 30 KB output limit")
            normalized["expected_json"] = json.loads(encoded)
        result["checks"].append(normalized)
    attempts = raw.get("max_attempts", 3)
    if type(attempts) is not int or not 1 <= attempts <= 5:
        raise ValueError("max_attempts must be 1 to 5")
    result["max_attempts"] = attempts
    return result


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args], stderr=subprocess.PIPE)


def snapshot(repo, target):
    repo = Path(repo).resolve()
    if Path(git(repo, "rev-parse", "--show-toplevel").decode().strip()).resolve() != repo:
        raise ValueError("--repo must name the repository root")
    if git(repo, "status", "--porcelain"):
        raise ValueError("Repository must be clean; commit changes or use a separate checkout")
    commit = git(repo, "rev-parse", "HEAD").decode().strip()
    # Submodules cannot be silently omitted from a reproducible source snapshot.
    if any(line.startswith(b"160000 ") for line in git(repo, "ls-tree", "-r", "HEAD").splitlines()):
        raise ValueError("Submodules are not supported in coding snapshots")
    archive = git(repo, "archive", "--format=tar", "HEAD")
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            name = relative_path(member.name.rstrip("/"))
            if member.isdir():
                continue
            if not member.isfile():
                raise ValueError("Snapshots cannot contain links or special files: " + name)
            path = target / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(tar.extractfile(member).read())
            path.chmod(member.mode & 0o777)
    return commit


def file_hashes(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file() and "__pycache__" not in p.parts}


def context(root, spec):
    files = {p: (root / p).read_text(encoding="utf-8") for p in spec["context_files"]}
    if sum(len(v.encode("utf-8")) for v in files.values()) > 120000:
        raise ValueError("Selected context exceeds 120 KB; choose smaller files")
    return files


def python_symbols(source):
    result = []
    def visit(parent, prefix=""):
        for item in parent.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + item.name
                result.append(name)
                visit(item, name + ".")
    try:
        visit(ast.parse(source))
    except SyntaxError:
        return []
    return result[:1000]


def symbol_replacement(before, symbol, lines):
    if (not isinstance(symbol, str) or len(symbol) > 200
            or not all(part.isidentifier() for part in symbol.split("."))):
        raise ValueError("Symbol must be a qualified Python declaration name")
    if (not isinstance(lines, list) or not lines or len(lines) > 3000
            or any(not isinstance(line, str) or "\n" in line or "\r" in line for line in lines)):
        raise ValueError("Symbol replacement requires one source line per array item")
    try:
        parent = ast.parse(before)
        for part in symbol.split("."):
            matches = [item for item in parent.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                       and item.name == part]
            if len(matches) != 1:
                raise ValueError("Symbol must resolve to exactly one declaration: " + symbol)
            parent = matches[0]
        replacement = textwrap.dedent("\n".join(lines)).strip("\n")
        parsed = ast.parse(replacement)
        if (len(parsed.body) != 1 or type(parsed.body[0]) is not type(parent)
                or parsed.body[0].name != parent.name or parsed.body[0].decorator_list):
            raise ValueError("Replacement must define only the same symbol; omit decorators, which are preserved")
    except SyntaxError:
        raise ValueError("Symbol source and replacement must be valid Python syntax") from None
    source = before.splitlines(keepends=True)
    start = sum(len(line) for line in source[:parent.lineno - 1])
    end = sum(len(line) for line in source[:parent.end_lineno])
    indent = source[parent.lineno - 1][:parent.col_offset]
    new = textwrap.indent(replacement, indent) + "\n"
    return start, end, new


def apply_candidate(root, spec, candidate, *, allow_multiple=True, allow_symbols=True):
    if not isinstance(candidate, dict) or set(candidate) != {"summary", "edits"}:
        raise ValueError("Candidate requires exactly summary and edits")
    if not isinstance(candidate["summary"], str) or not 1 <= len(candidate["summary"]) <= 4000:
        raise ValueError("Candidate summary must contain 1 to 4000 characters")
    edits = candidate["edits"]
    if not allow_multiple and (not isinstance(edits, list) or not 1 <= len(edits) <= len(spec["editable_files"])):
        raise ValueError("Candidate must edit at least one allowed file")
    if not isinstance(edits, list) or not 1 <= len(edits) <= 30:
        raise ValueError("Candidate must contain 1 to 30 source edits")
    original, replacements, whole_files = {}, {}, set()
    staged, diffs = [], []
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) not in (
            {"path", "content"}, {"path", "old_text", "new_text"}, {"path", "old_lines", "new_lines"},
            {"path", "symbol", "new_lines"}
        ):
            raise ValueError("Each edit requires path plus old_lines/new_lines, old_text/new_text, symbol/new_lines or content")
        name = relative_path(edit["path"])
        if name not in spec["editable_files"] or (not allow_multiple and name in original):
            raise ValueError("Candidate attempted an unauthorized or duplicate edit: " + name)
        if name not in original:
            original[name] = (root / name).read_text(encoding="utf-8")
        before = original[name]
        if "content" in edit:
            if name in replacements:
                raise ValueError("Whole-file content cannot be combined with another edit: " + name)
            new = edit["content"]
            start, end = 0, len(before)
            whole_files.add(name)
        else:
            if name in whole_files:
                raise ValueError("Whole-file content cannot be combined with another edit: " + name)
            if "symbol" in edit:
                if not allow_symbols or not name.endswith(".py"):
                    raise ValueError("Symbol edits require the Python symbol-edit policy")
                start, end, new = symbol_replacement(before, edit["symbol"], edit["new_lines"])
                old = before[start:end]
            elif "old_lines" in edit:
                for key in ("old_lines", "new_lines"):
                    lines = edit[key]
                    if (not isinstance(lines, list) or len(lines) > 3000
                            or any(not isinstance(line, str) or "\n" in line or "\r" in line for line in lines)):
                        raise ValueError("Line replacements require bounded arrays of strings without newline terminators")
                old, new = "\n".join(edit["old_lines"]), "\n".join(edit["new_lines"])
            else:
                old, new = edit["old_text"], edit["new_text"]
            if (not isinstance(old, str) or not old or not isinstance(new, str)
                    or len(old.encode("utf-8")) > 120000 or len(new.encode("utf-8")) > 120000):
                raise ValueError("Text replacements require nonempty old_text and bounded text values")
            if "symbol" not in edit and before.count(old) != 1:
                raise ValueError("old_text must match exactly once in the original file: " + name)
            if "symbol" not in edit:
                start = before.index(old)
                end = start + len(old)
        if not isinstance(new, str) or len(new.encode("utf-8")) > 120000 or "\0" in new:
            raise ValueError("Candidate content must be UTF-8 text under 120 KB")
        changes = replacements.setdefault(name, [])
        if any(start < previous_end and previous_start < end for previous_start, previous_end, _ in changes):
            raise ValueError("Source replacements cannot overlap: " + name)
        changes.append((start, end, new))
    for name, changes in replacements.items():
        before = original[name]
        content = before
        # All coordinates refer to the original snapshot; earlier length changes
        # cannot shift a later match. Nothing is written until all files validate.
        for start, end, new in sorted(changes, reverse=True):
            content = content[:start] + new + content[end:]
        if len(content.encode("utf-8")) > 120000:
            raise ValueError("Combined candidate content exceeds 120 KB: " + name)
        if content and not content.endswith("\n"):
            content += "\n"
        if before == content:
            continue
        diffs.extend(difflib.unified_diff(before.splitlines(keepends=True),
                                         content.splitlines(keepends=True),
                                         fromfile="a/" + name, tofile="b/" + name))
        staged.append((root / name, content))
    if not staged:
        raise ValueError("Candidate did not change any source files")
    for path, content in staged:
        path.write_text(content, encoding="utf-8", newline="\n")
    # Git requires an explicit marker when an original final line has no newline.
    return "".join(line if line.endswith("\n") else line + "\n\\ No newline at end of file\n"
                   for line in diffs)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
