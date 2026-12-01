"""MRE: is a typed session name rejected before the opening prompt?

Drives the real ``handle_new_session`` with a TTY-opted, interactor-mocked test
harness container. ``production`` mode exercises the shipped handler; ``replica``
mode exercises the generated replica that validates the typed name first.

Usage:
    uv run python spikes/debug/late-session-name-validation/01-late-session-name-validation-mre.py production
    uv run python spikes/debug/late-session-name-validation/01-late-session-name-validation-mre.py replica
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
from pathlib import Path
from types import ModuleType

import pytest
import typer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

PRODUCTION = ROOT / "src/teddy_executor/adapters/inbound/session_cli_handlers.py"
REPLICA = HERE / "replica_session_cli_handlers.py"
OPENING_PROMPT = "What are we working on?"
HOSTILE_NAME = "nibber/test"


def _load_module(module_path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("mre_handler", module_path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load module from {module_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run_once(mode: str) -> dict[str, object]:
    from tests.harness.setup.test_environment import TestEnvironment

    monkeypatch = pytest.MonkeyPatch()
    env = TestEnvironment(monkeypatch).setup().with_tty(True)
    interactor = env.get_mock_user_interactor()
    interactor.ask_question.return_value = "any answer the operator types"

    handler = _load_module(PRODUCTION if mode == "production" else REPLICA)
    # Strip the incidental background update check; it owns no part of the order.
    monkeypatch.setattr(handler, "_start_background_update_check", lambda container: None)

    stderr = io.StringIO()
    exit_code: int | None = None
    with contextlib.redirect_stderr(stderr):
        try:
            handler.handle_new_session(
                container=env.container,
                name=HOSTILE_NAME,
                agent="pathfinder",
            )
        except typer.Exit as exc:
            exit_code = exc.exit_code

    prompt_calls = [
        call.args[0] for call in interactor.ask_question.call_args_list if call.args
    ]
    env.teardown()
    monkeypatch.undo()
    return {
        "prompt_asked": OPENING_PROMPT in prompt_calls,
        "prompt_calls": prompt_calls,
        "error": f"Invalid session name '{HOSTILE_NAME}'" in stderr.getvalue(),
        "exit_code": exit_code,
        "stderr": stderr.getvalue(),
    }


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "production"
    facts = _run_once(mode)

    print(f"=== {mode} ===")
    print(f"opening prompt fired: {facts['prompt_asked']}")
    print(f"prompt calls: {facts['prompt_calls']}")
    print(f"name rejected: {facts['error']}")
    print(f"exit code: {facts['exit_code']}")

    if not facts["error"]:
        print("stderr:")
        print(facts["stderr"])
        print("verdict: INCONCLUSIVE (the name was never rejected)")
        return 2

    if mode == "production":
        ok = bool(facts["prompt_asked"])
        print(
            "verdict: BUG REPRODUCED (prompt fired before the name was rejected)"
            if ok
            else "verdict: NOT REPRODUCED (the prompt never fired)"
        )
    else:
        ok = not facts["prompt_asked"]
        print(
            "verdict: FIX PROVEN (name rejected without prompting)"
            if ok
            else "verdict: FIX NOT PROVEN (the prompt still fired)"
        )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
