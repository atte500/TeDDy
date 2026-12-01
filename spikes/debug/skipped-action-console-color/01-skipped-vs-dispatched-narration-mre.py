"""MRE: a skipped action narrates in yellow, a dispatched one in the default colour.

Drives both narrators directly out of src/ and compares the raw bytes each
writes to stderr:

- the skip funnel:
  cli_formatter.echo_skipped_action -> typer.secho(..., fg=YELLOW, err=True)
- the canonical narrator:
  ActionDispatcher.dispatch_and_execute -> logger.info, rendered by the process
  root handler as %(message)s

Both narrators build the header line from the same ``{TYPE} - {description}``
text; only the status word differs, by definition. Everything else about the two
outputs is styling.

The capture deliberately binds ``sys.stderr`` to a stream that claims to be a
terminal, because ``click.echo`` strips ANSI whenever the target is not a tty --
a ``StringIO`` capture would report no styling for either narrator and prove
nothing.

Exit code 0 means the symptom reproduced: the identical header and both skip
status lines carry an ANSI colour escape while neither dispatched line does.
Exit code 2 means the probe could not measure styling.

Run:
  uv run python spikes/debug/skipped-action-console-color/01-skipped-vs-dispatched-narration-mre.py
"""

from __future__ import annotations

import contextlib
import io
import logging
import re
import sys

from teddy_executor.adapters.inbound.cli_formatter import echo_skipped_action
from teddy_executor.core.domain.models.plan import ActionData
from teddy_executor.core.services.action_dispatcher import ActionDispatcher

ANSI_ESCAPE = "\x1b["
SGR_PATTERN = re.compile(r"\x1b\[[0-9;]*m")


class _SuccessfulAction:
    """The simplest handler the dispatcher can run to completion."""

    def execute(self, **_kwargs) -> dict:
        return {"return_code": 0, "stdout": "", "stderr": ""}


class _StubActionFactory:
    """Hands the dispatcher one always-succeeding handler."""

    def create_action(self, action_type, params=None, session_root=None):
        return _SuccessfulAction()


class _TerminalStream(io.StringIO):
    """A capture that claims to be a terminal, so Click keeps its ANSI codes.

    ``click.echo`` strips ANSI whenever the target stream is not a tty, which is
    why a bare ``StringIO`` capture reports no styling for any narrator. A real
    console is a tty, so a probe that wants to observe styling must present one.
    """

    @property
    def encoding(self) -> str:
        return "utf-8"

    def isatty(self) -> bool:
        return True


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
    action = ActionData(
        type="execute",
        params={"command": "true"},
        description="The action that never ran",
    )

    skip_text = _capture(
        lambda: echo_skipped_action(action, "A test skip reason"),
        install_log_handler=False,
    )
    dispatched_text = _capture(
        lambda: ActionDispatcher(_StubActionFactory()).dispatch_and_execute(action),
        install_log_handler=True,
    )

    print("=== skip funnel (cli_formatter.echo_skipped_action) ===")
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
        return 2

    def plain(line: str) -> str:
        return SGR_PATTERN.sub("", line)

    same_header = plain(skip_lines[0]) == plain(dispatched_lines[0])
    skip_styled = [ANSI_ESCAPE in line for line in skip_lines]
    dispatched_styled = [ANSI_ESCAPE in line for line in dispatched_lines]

    print(f"\nstripped header lines identical: {same_header}")
    print(f"skip funnel styled per line:       {skip_styled}")
    print(f"dispatched action styled per line: {dispatched_styled}")

    if not any(skip_styled):
        print(
            "\nINCONCLUSIVE: the skip funnel emitted no ANSI escape even on a "
            "terminal-claiming stream, so this probe cannot measure its styling."
        )
        return 2

    if same_header and skip_styled == [True, True] and dispatched_styled == [False, False]:
        print(
            "\nSYMPTOM REPRODUCED: the identical header and the same canonical "
            "two-line shape render yellow when skipped and default-coloured when "
            "dispatched."
        )
        return 0

    print("\nSYMPTOM ABSENT or the two narrators differ in more than styling.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
