"""Probe: what a piped run would receive if the terminal gate were removed.

Rich cannot erase a line without a terminal, so a live region degrades to one
printed line per refresh. ``_TeeWriter`` strips ANSI escapes but not carriage
returns, so an un-gated region would write frame after frame into the audit log
and into a CI transcript.

The probe bypasses ``WaitingIndicator.begin`` (whose gate is the fix) and drives
the production live factory directly on a non-terminal console resolved late
through a real ``Tee``, then counts what actually arrives in both streams.

The report is written beside this file as ``05-nonterminal-live-output.txt`` and
mirrored through ``sys.__stdout__``, because the area under test replaces the
process streams with mirroring writers and the first attempt's report vanished
with them.
"""

from __future__ import annotations

import io
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))

from rich.live import Live  # noqa: E402
from rich.text import Text  # noqa: E402
from rich.console import Console  # noqa: E402

from teddy_executor.adapters.outbound.console_waiting_indicator import (  # noqa: E402
    SPINNER_FRAMES,
    create_live,
)
from teddy_executor.core.utils.io import Tee  # noqa: E402

LABEL = "Waiting for pathfinder to respond..."
DRAW_SECONDS = 0.5


def draw_ungated(console: Console) -> int:
    """Run the real region for one draw and return the render count."""
    renders = 0

    def render() -> Text:
        nonlocal renders
        renders += 1
        glyph = SPINNER_FRAMES[renders % len(SPINNER_FRAMES)]
        return Text(f"{glyph} {LABEL}")

    region = create_live(console, render, Live)
    region.start()
    time.sleep(DRAW_SECONDS)
    region.stop()
    return renders


def spinner_lines(text: str) -> int:
    return sum(
        1 for line in text.splitlines() if any(glyph in line for glyph in SPINNER_FRAMES)
    )


def main() -> int:
    report_path = HERE / "05-nonterminal-live-output.txt"
    notes: list[str] = []

    def note(text: str) -> None:
        notes.append(text)

    note(f"stdout_is_real={sys.stdout is sys.__stdout__}")
    note(f"stderr_is_real={sys.stderr is sys.__stderr__}")

    redirected = io.StringIO()
    log = io.StringIO()
    original_stdout, original_stderr = sys.stdout, sys.stderr
    stream_text = ""
    log_text = ""
    error = ""
    renders = -1
    sys.stderr = redirected
    try:
        # Built before the tee, exactly like the container's interactor, so the
        # stream resolves late into the mirroring writer.
        console = Console(stderr=True, force_terminal=False, width=80)
        note(f"console.is_terminal={console.is_terminal}")
        with Tee(log):
            try:
                renders = draw_ungated(console)
            except Exception as exc:
                # A region failure is part of the answer, not a crash to hide.
                error = f"{type(exc).__name__}: {exc}"
            stream_text = redirected.getvalue()
            log_text = log.getvalue()
        note(f"after_tee_stdout_is_original={sys.stdout is original_stdout}")
        note(f"after_tee_stderr_is_capture={sys.stderr is redirected}")
    finally:
        sys.stdout, sys.stderr = original_stdout, original_stderr

    note(f"draw_error={error!r}")
    note(f"render_calls={renders}")
    note(f"redirected_lines={len(stream_text.splitlines())}")
    note(f"log_lines={len(log_text.splitlines())}")
    note(f"log_spinner_lines={spinner_lines(log_text)}")
    note(f"carriage_return_in_log={chr(13) in log_text}")
    note(f"log_excerpt={log_text[:160]!r}")
    note(f"ungated_region_floods_log={spinner_lines(log_text) > 1}")

    payload = "\n".join(notes) + "\n"
    report_path.write_text(payload, encoding="utf-8")
    # The area under test swaps the process streams, so the report is mirrored
    # through the interpreter's own handle rather than whatever sys.stdout is.
    if sys.__stdout__ is not None:
        sys.__stdout__.write(payload)
        sys.__stdout__.flush()
    return 0


# The first two versions of this probe defined ``main`` without ever calling it,
# so the process imported the module, drew nothing, and exited 0 in silence.
if __name__ == "__main__":
    raise SystemExit(main())
