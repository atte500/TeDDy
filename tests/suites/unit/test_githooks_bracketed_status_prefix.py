"""Unit tests for the bracketed-status-prefix poka-yoke hook.

Verifies ``.githooks/check_bracketed_status_prefix.py`` rejects a status token
wrapped in square brackets inside a string literal under ``src/`` — the retired
``[SKIPPED] <TYPE>: <reason>`` one-liner that fused the reason into the place
where the canonical ``<TYPE> - <description>`` plus bare-status pair belongs.

The rule is literal-shaped and exempts no module, so it must also accept the
canonical narration, a bracket that names no status (Rich markup, a log tag),
and prose in a docstring or comment, which is where the retired shape is
legitimately named.
"""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

_HOOK_PATH = (
    Path(__file__).resolve().parents[3]
    / ".githooks"
    / "check_bracketed_status_prefix.py"
)

# The retired shape: a status token fused with its reason into one bracketed line.
_BRACKETED_PREFIX = """import typer


def announce(kind, reason):
    typer.secho(f"[SKIPPED] {kind}: {reason}", err=True)
"""


def _load_hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_bracketed_status_prefix", _HOOK_PATH
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def hook() -> Any:
    return _load_hook()


def _write(tmp_path: Path, body: str) -> str:
    path = tmp_path / "sample.py"
    path.write_text(body, encoding="utf-8")
    return str(path)


def _write_at(root: Path, relative: str, body: str) -> str:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_flags_a_bracketed_prefix_in_an_fstring(hook: Any, tmp_path: Path) -> None:
    violations = hook.check_file(_write(tmp_path, _BRACKETED_PREFIX))

    assert violations
    assert "Bracketed Status Prefix" in violations[0]
    assert "SKIPPED" in violations[0]


def test_flags_a_bracketed_prefix_in_a_plain_string(hook: Any, tmp_path: Path) -> None:
    source = 'def halt():\n    print("[FAILURE] halted")\n'

    violations = hook.check_file(_write(tmp_path, source))

    assert violations
    assert "FAILURE" in violations[0]


def test_flags_a_bracket_carrying_a_retired_run_status(
    hook: Any, tmp_path: Path
) -> None:
    # ABORTED was retired in favour of INTERRUPTED, so a bracketed survivor is
    # a revert signal as much as a narration defect.
    source = 'def halt():\n    print("[ABORTED] halted")\n'

    assert hook.check_file(_write(tmp_path, source))


def test_flags_a_bracket_emitted_as_its_own_literal(hook: Any, tmp_path: Path) -> None:
    source = 'def announce(reason):\n    print("[INTERRUPTED]", reason)\n'

    assert hook.check_file(_write(tmp_path, source))


def test_flags_a_bracketed_prefix_split_across_lines(hook: Any, tmp_path: Path) -> None:
    # A line-oriented scan would miss the original defect, which spanned lines.
    source = (
        "def announce(kind, reason):\n"
        "    typer.secho(\n"
        '        f"[SKIPPED] {kind}: {reason}",\n'
        "        err=True,\n"
        "    )\n"
    )

    assert hook.check_file(_write(tmp_path, source))


def test_allows_the_canonical_unbracketed_narration(hook: Any, tmp_path: Path) -> None:
    source = (
        "def announce(kind, description, status):\n"
        '    logger.info("%s - %s", kind, description)\n'
        '    logger.info("%s", status)\n'
    )

    assert hook.check_file(_write(tmp_path, source)) == []


def test_allows_a_bracket_that_names_no_status(hook: Any, tmp_path: Path) -> None:
    # Rich markup brackets words too, so only the status vocabulary is banned.
    source = 'def render():\n    print("[bold]done[/bold]")\n'

    assert hook.check_file(_write(tmp_path, source)) == []


def test_allows_a_bracketed_status_inside_a_docstring(
    hook: Any, tmp_path: Path
) -> None:
    source = (
        '"""Retired shape: `[SKIPPED] EXECUTE: ...`."""\n'
        "\n"
        "\n"
        "def announce():\n"
        '    """Formerly emitted `[SKIPPED] EXECUTE: ...`."""\n'
        "    return None\n"
    )

    assert hook.check_file(_write(tmp_path, source)) == []


def test_allows_a_bracketed_status_inside_a_comment(hook: Any, tmp_path: Path) -> None:
    source = "def announce():\n    # [SKIPPED] is retired.\n    return None\n"

    assert hook.check_file(_write(tmp_path, source)) == []


def test_gate_fails_inside_the_package(
    hook: Any, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    target = _write_at(
        tmp_path, "src/teddy_executor/adapters/demo.py", _BRACKETED_PREFIX
    )
    monkeypatch.setattr(sys, "argv", ["hook", target])

    assert hook.main() == 1
    assert "Bracketed Status Prefix" in capsys.readouterr().out


def test_gate_ignores_files_outside_the_package(
    hook: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    target = _write_at(tmp_path, "tests/suites/unit/demo.py", _BRACKETED_PREFIX)
    monkeypatch.setattr(sys, "argv", ["hook", target])

    assert hook.main() == 0
