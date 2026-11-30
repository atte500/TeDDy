#!/usr/bin/env python3
"""Pre-commit hook: no bracketed status prefixes in production console output.

``ActionDispatcher`` is the single canonical narrator of a dispatched action: it
logs ``"{TYPE} - {description}"`` and then the uppercase status on its own line.
Fusing a status into a bracketed one-liner (``"[SKIPPED] EXECUTE: reason"``) is
how one event acquired a second, contradictory narration shape, so this check
fails on a bracketed status token inside a string literal under ``src/``.

Detection is AST-based over non-docstring string constants, so a literal split
across lines is still caught while prose that legitimately names the retired
shape — a docstring or a comment — stays legal.

The vocabulary mirrors the ``ActionStatus`` and ``RunStatus`` members plus the
retired ``ABORTED`` spelling, without importing the package, so the gate stays a
standalone script.

Exits with 1 if any violation is found.
"""

import ast
import re
import sys
from collections.abc import Iterator

PACKAGE_PATH_FRAGMENT = "src/teddy_executor/"

# Longest-first, so ``ABORTED`` cannot be shadowed by ``ABORT``. Mirrors the
# enums in core/domain/models/execution_report.py, plus the retired spelling a
# revert would reintroduce.
_STATUS_TOKENS = (
    "VALIDATION_FAILED",
    "INTERRUPTED",
    "ABORTED",
    "SUCCESS",
    "FAILURE",
    "SKIPPED",
    "PENDING",
    "ABORT",
)

_BRACKETED_STATUS = re.compile(r"\[(?:" + "|".join(_STATUS_TOKENS) + r")\]")

# Nodes whose first body statement is a docstring, which is prose rather than
# console output.
_DOCSTRING_OWNERS = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def _docstring_constant_ids(tree: ast.AST) -> set[int]:
    """Return the ``id()`` of every docstring constant in the module."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, _DOCSTRING_OWNERS):
            continue
        body = node.body
        if not body:
            continue
        first = body[0]
        if (
            isinstance(first, ast.Expr)
            and isinstance(first.value, ast.Constant)
            and isinstance(first.value.value, str)
        ):
            ids.add(id(first.value))
    return ids


def _iter_offending_constants(
    tree: ast.AST,
) -> Iterator[tuple[ast.Constant, str]]:
    """Yield the non-docstring string constants carrying a bracketed status."""
    docstrings = _docstring_constant_ids(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Constant):
            continue
        if not isinstance(node.value, str) or id(node) in docstrings:
            continue
        match = _BRACKETED_STATUS.search(node.value)
        if match:
            yield node, match.group(0)


def check_file(filepath: str) -> list[str]:
    """Return a list of violation messages for the given Python file."""
    try:
        with open(filepath, encoding="utf-8") as handle:
            source = handle.read()
    except OSError as error:
        return [f"Error reading {filepath}: {error}"]

    try:
        tree = ast.parse(source, filename=filepath)
    except SyntaxError as error:
        return [f"Error parsing {filepath}: {error}"]

    lines = source.splitlines()
    violations: list[str] = []
    for node, token in _iter_offending_constants(tree):
        excerpt = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
        violations.append(
            f"Bracketed Status Prefix: {filepath}:{node.lineno}\n"
            f"  {excerpt}\n"
            f"  {token} puts a status where the description belongs, creating a\n"
            "  second narration shape for one event.\n"
            '  Log "{TYPE} - {description}" and then the bare status on its own\n'
            "  line, exactly as ActionDispatcher does."
        )
    return violations


def main() -> int:
    """Scan the supplied production modules for bracketed status prefixes."""
    files = sys.argv[1:]
    if not files:
        return 0

    exit_code = 0
    for filepath in files:
        normalized = filepath.replace("\\", "/")
        if PACKAGE_PATH_FRAGMENT not in normalized or not normalized.endswith(".py"):
            continue
        for message in check_file(filepath):
            print(message)
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
