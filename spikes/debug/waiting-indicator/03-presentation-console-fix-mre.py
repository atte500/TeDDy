"""MRE: the fixed indicator animates the terminal without touching the log.

Drives an interactor-shaped console (``Console(theme=..., stderr=True)``, built
*before* the tee so its file resolves late, exactly as production does) under a
real ``Tee``, and draws one wait through the production indicator and through
the replica.

Defect row: production draws on the shared console, so frames reach the log.
Fix row: the replica draws on the terminal behind the mirror, so the log keeps
only durable output.
"""

from __future__ import annotations

import io
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from rich.console import Console  # noqa: E402

from teddy_executor.adapters.outbound import (  # noqa: E402
    console_waiting_indicator as production,
)
from teddy_executor.core.utils.io import Tee  # noqa: E402
from teddy_executor.core.utils.message_renderer import inline_code_theme  # noqa: E402

import replica_console_waiting_indicator as replica  # noqa: E402

LABEL = "Awaiting response..."
DURABLE = "probe-model-line"
DRAW_SECONDS = 0.4
WIDTH = 80
HEIGHT = 24


class FakeTty(io.StringIO):
    """A stream a formatter treats as a live terminal."""

    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        raise io.UnsupportedOperation("fileno")


def carries_frame(text: str) -> bool:
    return any(glyph in text for glyph in production.SPINNER_FRAMES)


def run(fixed: bool) -> tuple[str, str]:
    """Draw one wait and return (terminal bytes, log bytes)."""
    terminal = FakeTty()
    log = io.StringIO()
    saved_stderr = sys.stderr
    sys.stderr = terminal
    try:
        # Built before the tee, exactly like the container's interactor: the
        # file resolves at write time, not at construction.
        console = Console(
            theme=inline_code_theme(),
            stderr=True,
            width=WIDTH,
            height=HEIGHT,
        )
        with Tee(log):
            # Durable output must keep reaching the audit log either way.
            console.print(f"[blue]• Model:[/blue] {DURABLE}")
            module = replica if fixed else production
            indicator = module.create_indicator(console)
            indicator.begin(LABEL)
            time.sleep(DRAW_SECONDS)
            indicator.end()
            terminal_bytes = terminal.getvalue()
            log_bytes = log.getvalue()
    finally:
        sys.stderr = saved_stderr
    return terminal_bytes, log_bytes


def main() -> int:
    defect_terminal, defect_log = run(fixed=False)
    print(
        f"defect: terminal_frames={carries_frame(defect_terminal)} "
        f"log_frames={carries_frame(defect_log)}"
    )
    print(f"  log excerpt={defect_log[:90]!r}")

    fixed_terminal, fixed_log = run(fixed=True)
    print(
        f"fix:    terminal_frames={carries_frame(fixed_terminal)} "
        f"log_frames={carries_frame(fixed_log)}"
    )
    print(f"  durable line captured={DURABLE in fixed_log}")

    reproduced = carries_frame(defect_log)
    proven = (
        carries_frame(fixed_terminal)
        and not carries_frame(fixed_log)
        and DURABLE in fixed_log
    )
    print(f"reproduced={reproduced} fix_proven={proven}")
    print("VERDICT:", "REPRODUCED" if reproduced and proven else "INCONCLUSIVE")
    return 0 if reproduced and proven else 1


if __name__ == "__main__":
    raise SystemExit(main())
