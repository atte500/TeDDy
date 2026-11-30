"""Unit tests for the core tolerated-failure traceback poka-yoke hook.

Verifies ``.githooks/check_core_tolerated_tracebacks.py`` flags a logging call
inside ``src/teddy_executor/core/`` that attaches ``exc_info`` at ``WARNING`` or
below, and accepts the legitimate shapes: a defect-level trace, a
``logger.exception`` call, an explicit falsy ``exc_info``, and a non-logging
receiver.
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
    / "check_core_tolerated_tracebacks.py"
)

# A core module whose warning attaches a traceback: the shape this hook bans.
_WARNING_TRACE = """import logging

logger = logging.getLogger(__name__)


def fetch(url):
    try:
        return load(url)
    except OSError:
        logger.warning("Fetching %s failed", url, exc_info=True)
        return None
"""


def _load_hook() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_core_tolerated_tracebacks", _HOOK_PATH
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


def test_flags_a_warning_that_attaches_a_traceback(hook: Any, tmp_path: Path) -> None:
    violations = hook.check_file(_write(tmp_path, _WARNING_TRACE))

    assert violations
    assert "Tolerated-Failure Traceback" in violations[0]
    assert "exc_info" in violations[0]


def test_flags_a_multi_line_call_that_attaches_a_traceback(
    hook: Any, tmp_path: Path
) -> None:
    # The original defect spanned three lines, so line-oriented matching
    # would have missed it.
    source = (
        "import sys\n"
        "\n"
        "\n"
        "def prewarm():\n"
        "    try:\n"
        "        load()\n"
        "    except OSError:\n"
        "        logger.debug(\n"
        '            "Prewarm failed: %s",\n'
        "            sys.exc_info(),\n"
        "            exc_info=sys.exc_info(),\n"
        "        )\n"
    )

    violations = hook.check_file(_write(tmp_path, source))

    assert violations
    assert "Tolerated-Failure Traceback" in violations[0]


def test_allows_an_error_level_traceback(hook: Any, tmp_path: Path) -> None:
    source = (
        "def explode():\n"
        "    try:\n"
        "        load()\n"
        "    except OSError:\n"
        '        logger.error("Boom", exc_info=True)\n'
        "        raise\n"
    )

    assert hook.check_file(_write(tmp_path, source)) == []


def test_allows_logger_exception(hook: Any, tmp_path: Path) -> None:
    source = (
        "def explode():\n"
        "    try:\n"
        "        load()\n"
        "    except OSError:\n"
        '        logger.exception("Boom")\n'
        "        raise\n"
    )

    assert hook.check_file(_write(tmp_path, source)) == []


def test_allows_explicit_falsy_exc_info(hook: Any, tmp_path: Path) -> None:
    source = (
        "def fetch(url):\n"
        "    try:\n"
        "        load(url)\n"
        "    except OSError as error:\n"
        '        logger.warning("Degraded: %s", error, exc_info=False)\n'
        "        return None\n"
    )

    assert hook.check_file(_write(tmp_path, source)) == []


def test_allows_a_non_logging_receiver(hook: Any, tmp_path: Path) -> None:
    source = (
        "class Policy:\n"
        "    def warning(self, message):\n"
        "        return message\n"
        "\n"
        "\n"
        "policy = Policy()\n"
        'policy.warning("degraded", exc_info=True)\n'
    )

    assert hook.check_file(_write(tmp_path, source)) == []


def test_gate_fails_inside_the_core_layer(
    hook: Any, tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    target = _write_at(tmp_path, "src/teddy_executor/core/demo.py", _WARNING_TRACE)
    monkeypatch.setattr(sys, "argv", ["hook", target])

    assert hook.main() == 1
    assert "Tolerated-Failure Traceback" in capsys.readouterr().out


def test_gate_ignores_files_outside_the_core_layer(
    hook: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    target = _write_at(tmp_path, "src/teddy_executor/adapters/demo.py", _WARNING_TRACE)
    monkeypatch.setattr(sys, "argv", ["hook", target])

    assert hook.main() == 0
