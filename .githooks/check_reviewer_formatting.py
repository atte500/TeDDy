#!/usr/bin/env python3
"""Pre-commit hook: no reviewer formatting drift in the tree or the panels.

Two shapes kept reappearing in the TUI plan reviewer, each a one-line slip a
review comment never caught twice:

1. **A label formatter embedding its own gutter.** ``format_*_label`` builds a
   tree row's text, and the tree guide already owns the left gutter, so a
   two-space prefix stacked on it: at equal depth a context row read
   ``├──   src/…`` against ``├── Summary``. Detection is AST-based over each
   return value's leading literal, so a literal split across lines is still
   caught.

   **Partial reach:** only functions named ``format_*_label`` are inspected, so
   a formatter renamed ``_render_turn_row`` passes unreported.

2. **A child widget redeclaring the pane padding.** ``_TUI_CSS_TEMPLATE``
   declares the panel inset on ``#left-pane`` and ``#right-pane``; CSS padding
   stacks, so a second non-zero declaration on any other selector puts that
   widget back on a different gutter. A zero reset stays legal and expected,
   because Textual's ``Markdown`` ships two cells the inset cannot reach.

Both clauses are advisory by construction: the hook runs in the ``manual``
stage and CI runs the quality job with ``continue-on-error: true``, so it
reports rather than blocks a merge.

Exits with 1 if any violation is found.
"""

import ast
import re
import sys
from collections.abc import Iterator

PACKAGE_PATH_FRAGMENT = "src/teddy_executor/"

# The one module-level stylesheet the reviewer builds its CSS from.
TEMPLATE_NAME = "_TUI_CSS_TEMPLATE"

# The selectors allowed to carry the panel inset; every other selector must
# reset its padding to zero.
PANE_SELECTORS = frozenset({"#left-pane", "#right-pane"})

_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _literal_head(value: ast.expr | None) -> str | None:
    """Return the literal text a returned expression starts with, if any."""
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return value.value
    if isinstance(value, ast.JoinedStr) and value.values:
        first = value.values[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            return first.value
    return None


def _iter_label_returns(tree: ast.AST) -> Iterator[tuple[str, ast.Return, str]]:
    """Yield each ``format_*_label`` return whose literal opens with a space.

    The enclosing function's name travels with the return, because a report
    naming only a file and a line leaves the reader to infer which formatter
    drifted.
    """
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not (node.name.startswith("format_") and node.name.endswith("_label")):
            continue
        for statement in ast.walk(node):
            if not isinstance(statement, ast.Return):
                continue
            head = _literal_head(statement.value)
            if head is not None and head.startswith(" "):
                yield node.name, statement, head


def _declaration(body: str, property_name: str) -> str | None:
    """Return one declared value from a CSS block body, or None if absent."""
    for declaration in body.split(";"):
        name, separator, value = declaration.partition(":")
        if separator and name.strip() == property_name:
            return value.strip()
    return None


def _is_zero_padding(value: str) -> bool:
    """Whether every side of a ``padding`` value is zero."""
    sides = value.split()
    return bool(sides) and all(side == "0" for side in sides)


def _iter_template_blocks(tree: ast.AST) -> Iterator[tuple[int, str]]:
    """Yield ``(lineno, source)`` for every ``_TUI_CSS_TEMPLATE`` assignment."""
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        if isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        else:
            continue
        named = any(
            isinstance(target, ast.Name) and target.id == TEMPLATE_NAME
            for target in targets
        )
        if not named:
            continue
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            yield node.lineno, value.value


def _label_violations(tree: ast.AST, filepath: str, lines: list[str]) -> list[str]:
    """Return one message per label return that opens with a space."""
    violations: list[str] = []
    for function_name, node, head in _iter_label_returns(tree):
        excerpt = lines[node.lineno - 1].strip() if node.lineno <= len(lines) else ""
        violations.append(
            f"Reviewer Formatting Violation: label gutter in "
            f"{filepath}:{node.lineno} ({function_name})\n"
            f"  {excerpt}\n"
            f"  {head[:20]!r} starts with a space, stacking on the tree guide.\n"
            "  Drop the prefix: the guide already owns the left gutter."
        )
    return violations


def _css_violations(tree: ast.AST, filepath: str) -> list[str]:
    """Return one message per non-zero padding outside the pane selectors."""
    violations: list[str] = []
    for lineno, source in _iter_template_blocks(tree):
        for block in _BLOCK.finditer(_COMMENT.sub("", source)):
            padding = _declaration(block.group(2), "padding")
            if padding is None or _is_zero_padding(padding):
                continue
            for selector in block.group(1).split(","):
                name = selector.strip()
                if not name or name in PANE_SELECTORS:
                    continue
                violations.append(
                    f"Reviewer Formatting Violation: child padding in "
                    f"{filepath}:{lineno}\n"
                    f"  {name} {{ padding: {padding}; }}\n"
                    "  The pane containers own the one gutter, and padding\n"
                    "  stacks, so declare `padding: 0` on this selector instead."
                )
    return violations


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
    return _label_violations(tree, filepath, lines) + _css_violations(tree, filepath)


def main() -> int:
    """Scan the supplied production modules for reviewer formatting drift."""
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
