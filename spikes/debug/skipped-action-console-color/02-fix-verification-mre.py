"""MRE: the replica narrates a skip with no styling, matching a dispatched action.

Imports ``echo_skipped_action`` from ``replica_cli_formatter.py`` -- the
production module with its two ``fg=typer.colors.YELLOW`` arguments dropped --
and compares it against ``ActionDispatcher.dispatch_and_execute`` imported from
``src/`` unchanged.

The stream still claims to be a terminal, so the probe stays falsifiable: any
styling that survived the fix would show up as an SGR escape and fail the run.

Exit code 0 means the fix is proven: neither narrator styles its lines, the
stripped headers are byte-identical, and the skip still renders the canonical
two-line shape. Exit code 1 means the replica still diverges.

Run:
  uv run python spikes/debug/skipped-action-console-color/02-fix-verification-mre.py
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import logging
import re
import sys
from pathlib import Path

from teddy_executor.core.domain.models.plan import ActionData
from teddy_executor.core.services.action_dispatcher import ActionDispatcher

ANSI_ESCAPE = "\x1b["
SGR_PATTERN = re.compile(r"\x1b\[[0-9;]*m")
REPLICA_PATH = Path(__file__).with_name("replica_cli_formatter.py")


class _SuccessfulAction:
    """The simplest handler the dispatcher can run to completion."""

    def execute(self, **_kwargs) -> dict:
        return {"return_code": 0, "stdout": "", "stderr": ""}


class _StubActionFactory:
    """Hands the dispatcher one always-succeeding handler."""

    def create_action(self, action_type, params=None, session_root=None):
        return _SuccessfulAction()


class _TerminalStream(io.StringIO):
    """A capture that claims to be a terminal, so Click keeps any ANSI codes."""

    @property
    def encoding(self) -> str:
        return "utf-8"

    def isatty(self) -> bool:
        return True


def _load_replica():
    """Load the sandbox replica by path, independent of the working directory."""
    spec = importlib.util.spec_from_file_location("replica_cli_formatter", REPLICA_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load replica at {REPLICA_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _capture(narrate, *, install_log_handler: bool) -> str:
    """Run ``narrate`` with sys.stderr bound to a terminal-claiming stream."""
    captured = _TerminalStream()
    root = logging.getLogger()
    saved_handlers: list[logging.Handler] = []
    saved_level = root.level
    installed: logging.Handler | None = None

    with contextlib.redirect_stderr(captured):
        if install_log_handler:
            saved_handlers = list(root.handlers)
            for handler in saved_handlers:
                root.removeHandler(handler)
            installed = logging.StreamHandler(sys.stderr)
            installed.setFormatter(logging.Formatter("%(message)s"))
            root.addHandler(installed)
            root.setLevel(logging.INFO)
        try:
            narrate()
        finally:
            if installed is not None:
                root.removeHandler(installed)
                for handler in saved_handlers:
                    root.addHandler(handler)
                root.setLevel(saved_level)

    return captured.getvalue()


def main() -> int:
    replica = _load_replica()
    action = ActionData(
        type="execute",
        params={"command": "true"},
        description="The action that never ran",
    )

    skip_text = _capture(
        lambda: replica.echo_skipped_action(action, "A test skip reason"),
        install_log_handler=False,
    )
    dispatched_text = _capture(
        lambda: ActionDispatcher(_StubActionFactory()).dispatch_and_execute(action),
        install_log_handler=True,
    )

    print("=== replica skip funnel (replica_cli_formatter.echo_skipped_action) ===")
    print(repr(skip_text))
    print("=== dispatched action (ActionDispatcher.dispatch_and_execute) ===")
    print(repr(dispatched_text))

    skip_lines = skip_text.splitlines()
    dispatched_lines = dispatched_text.splitlines()
    if len(skip_lines) != 2 or len(dispatched_lines) != 2:
        print(
            f"\nUNEXPECTED SHAPE: skip={skip_lines!r} "
            f"dispatched={dispatched_lines!r}"
        )
        return 1

    def plain(line: str) -> str:
        return SGR_PATTERN.sub("", line)

    same_header = plain(skip_lines[0]) == plain(dispatched_lines[0])
    skip_styled = [ANSI_ESCAPE in line for line in skip_lines]
    dispatched_styled = [ANSI_ESCAPE in line for line in dispatched_lines]
    status_words = [plain(skip_lines[1]), plain(dispatched_lines[1])]

    print(f"\nstripped header lines identical: {same_header}")
    print(f"replica skip styled per line:       {skip_styled}")
    print(f"dispatched action styled per line:  {dispatched_styled}")
    print(f"status words:                       {status_words}")

    if (
        same_header
        and skip_styled == [False, False]
        and dispatched_styled == [False, False]
        and status_words == ["SKIPPED", "SUCCESS"]
    ):
        print(
            "\nFIX PROVEN: the skip narrates the canonical two-line shape with no "
            "styling, so it renders exactly like a dispatched action."
        )
        return 0

    print("\nFIX NOT PROVEN: the replica still diverges from the dispatcher.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
