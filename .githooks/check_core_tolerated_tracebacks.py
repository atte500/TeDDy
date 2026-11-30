#!/usr/bin/env python3
"""Pre-commit hook: no tolerated-failure tracebacks inside the core layer.

The core layer decides which failures are tolerated: it catches an expected
error, reports it, and maps it to a degraded value. Because the process root
handler renders records as a bare ``%(message)s`` at ``INFO``, attaching
``exc_info`` there prints a full stack trace for a failure the run continues
past, which reads like a crash.

The tolerance decision belongs to the core, so the trace does too. This check
fails on a logging call at ``WARNING`` or below inside
``src/teddy_executor/core/`` that attaches ``exc_info``. A genuine defect signal
stays legal: ``logger.exception(...)``, ``logger.error(..., exc_info=True)``,
and any propagating path are untouched.

Detection is AST-based, so a call split across lines is still caught.

Exits with 1 if any violation is found.
"""

import ast
import sys
from collections.abc import Iterator

CORE_PATH_FRAGMENT = "src/teddy_executor/core/"

# Method names whose record level is at or below WARNING. ``log`` resolves its
# level from the first argument and is handled separately.
_TOLERATED_LEVEL_METHODS = frozenset({"debug", "info", "warn", "warning"})

_LOG_METHOD = "log"
_EXC_INFO_KEYWORD = "exc_info"

# A constant falsy ``exc_info`` attaches no traceback, so it is an explicit
# opt-out rather than a violation.
_FALSY_EXC_INFO_VALUES = (False, None, 0)

# Standard level values, so ``logger.log(logging.WARNING, ...)`` stays decidable
# without importing the logging module.
_LEVEL_BY_NAME = {
    "CRITICAL": 50,
    "ERROR": 40,
    "WARNING": 30,
    "WARN": 30,
    "INFO": 20,
    "DEBUG": 10,
    "NOTSET": 0,
}
_WARNING_LEVEL = 30


def _looks_like_logger(node: ast.AST) -> bool:
    """Whether the receiver of a method call names a logger."""
    if isinstance(node, ast.Name):
        return "log" in node.id.lower()
    if isinstance(node, ast.Attribute):
        return "log" in node.attr.lower()
    return False


def _resolved_level(node: ast.AST) -> int | None:
    """Resolve a constant log level, or None when it is not decidable."""
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    if isinstance(node, ast.Attribute) and node.attr in _LEVEL_BY_NAME:
        return _LEVEL_BY_NAME[node.attr]
    if isinstance(node, ast.Name) and node.id in _LEVEL_BY_NAME:
        return _LEVEL_BY_NAME[node.id]
    return None


def _is_tolerated_level_call(node: ast.Call, method: str) -> bool:
    """Whether the call's record level is at or below WARNING."""
    if method in _TOLERATED_LEVEL_METHODS:
        return True
    if not node.args:
        return False
    level = _resolved_level(node.args[0])
    return level is not None and level <= _WARNING_LEVEL


def _attaches_traceback(keyword: ast.keyword) -> bool:
    """Whether an ``exc_info`` keyword asks for a stack trace."""
    value = keyword.value
    if isinstance(value, ast.Constant) and value.value in _FALSY_EXC_INFO_VALUES:
        return False
    return True


def _iter_offending_calls(tree: ast.AST) -> Iterator[ast.Call]:
    """Yield logging calls that attach a traceback at WARNING or below."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not isinstance(func, ast.Attribute):
            continue
        if not _looks_like_logger(func.value):
            continue
        if func.attr not in _TOLERATED_LEVEL_METHODS and func.attr != _LOG_METHOD:
            continue
        if not _is_tolerated_level_call(node, func.attr):
            continue
        if any(
            keyword.arg == _EXC_INFO_KEYWORD and _attaches_traceback(keyword)
            for keyword in node.keywords
        ):
            yield node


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
    for node in _iter_offending_calls(tree):
        excerpt = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
        violations.append(
            f"Tolerated-Failure Traceback: {filepath}:{node.lineno}\n"
            f"  {excerpt}\n"
            "  A core record at WARNING or below attaches exc_info, so the "
            "console prints a\n"
            "  full stack trace for a failure the core deliberately tolerates.\n"
            "  Carry the exception summary in the message instead; keep "
            "exc_info for ERROR level\n"
            "  or an error that is re-raised."
        )
    return violations


def main() -> int:
    files = sys.argv[1:]
    if not files:
        return 0

    exit_code = 0
    for filepath in files:
        normalized = filepath.replace("\\", "/")
        if CORE_PATH_FRAGMENT not in normalized or not normalized.endswith(".py"):
            continue
        for message in check_file(filepath):
            print(message)
            exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
