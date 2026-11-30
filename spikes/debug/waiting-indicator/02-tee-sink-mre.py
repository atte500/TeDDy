"""MRE: the transient live region's frames are mirrored into the audit log.

The console the interactor owns resolves its ``file`` late to ``sys.stderr``,
and ``Tee`` replaces ``sys.stderr`` with a mirroring writer for the whole turn.
Every refresh of the waiting region therefore reaches ``history.log`` with its
ANSI stripped and its spinner glyphs intact.

Reproduction: a fake TTY wrapped by the real ``Tee``; the region draws through
a console built exactly like the interactor's, and the log must hold a frame.

Fix candidate: drawing through the terminal *behind* the mirror
(``presentation_stream``) leaves the log free of frames while the terminal keeps
receiving them.
"""

from __future__ import annotations

import io
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from rich.console import Console  # noqa: E402

from teddy_executor.adapters.outbound.console_waiting_indicator import (  # noqa: E402
    SPINNER_FRAMES,
    create_indicator,
)
from teddy_executor.core.utils.io import Tee, _TeeWriter  # noqa: E402

LABEL = "Awaiting response..."
DRAW_SECONDS = 0.4


class FakeTty(io.StringIO):
    """A stream a formatter treats as a live terminal."""

    def isatty(self) -> bool:
        return True

    def fileno(self) -> int:
        # rich probes the descriptor for a window size; a fake has none.
        raise io.UnsupportedOperation("fileno")


def presentation_stream(stream: Any) -> Any:
    """Return the terminal behind a mirroring writer (the proposed helper)."""
    inner = getattr(stream, "_original", None)
    if isinstance(stream, _TeeWriter) and inner is not None:
        return inner
    return stream


def draw(indicator: Any) -> None:
    """Open the region long enough for the refresh thread to paint frames."""
    indicator.begin(LABEL)
    time.sleep(DRAW_SECONDS)
    indicator.end()


def run(defect: bool) -> tuple[str, str]:
    """Draw one wait and return (terminal bytes, log bytes).

    ``Tee.__exit__`` closes the log file it was handed, so both snapshots are
    taken while the mirror is still open.
    """
    terminal = FakeTty()
    log = io.StringIO()
    saved_stderr = sys.stderr
    sys.stderr = terminal
    try:
        # Built before the tee is installed, exactly like the container's
        # interactor: the file resolves at write time, not at construction.
        early_console = Console(stderr=True, width=80, height=24)
        with Tee(log):
            surface = (
                early_console
                if defect
                else Console(
                    file=presentation_stream(sys.stderr), width=80, height=24
                )
            )
            draw(create_indicator(surface))
            terminal_bytes = terminal.getvalue()
            log_bytes = log.getvalue()
    finally:
        sys.stderr = saved_stderr
    return terminal_bytes, log_bytes


def carries_frame(text: str) -> bool:
    return any(glyph in text for glyph in SPINNER_FRAMES)


def main() -> int:
    terminal, log = run(defect=True)
    print(
        f"defect: terminal_frames={carries_frame(terminal)} "
        f"log_frames={carries_frame(log)}"
    )
    print(f"  log excerpt={log[:90]!r}")
    reproduced = carries_frame(log)

    fixed_terminal, fixed_log = run(defect=False)
    print(
        f"fix:    terminal_frames={carries_frame(fixed_terminal)} "
        f"log_frames={carries_frame(fixed_log)}"
    )
    proven = carries_frame(fixed_terminal) and not carries_frame(fixed_log)

    print(f"reproduced={reproduced} fix_proven={proven}")
    print("VERDICT:", "REPRODUCED" if reproduced and proven else "INCONCLUSIVE")
    return 0 if reproduced and proven else 1


if __name__ == "__main__":
    raise SystemExit(main())
