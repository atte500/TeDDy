"""Screen-level reproduction of the retry notice fusing with the waiting line.

The reported transcript is

    ⠧ (6s) Waiting for Pathfinder to respond...Empty response received (Attempt 1/3). Retrying...
    ⠸ (1m0s) Waiting for Pathfinder to respond..

so a durable write landed while the transient region still owned the row, and
the fused text survived in scrollback.

This probe drives the real ``WaitingIndicator``, the real rich ``Live``, and a
real ``Tee`` over one recording terminal, steps the frames deterministically,
and reads the physical screen through a minimal ANSI emulator. Arms:

    notice-only   the durable write with no region open        (emulator control)
    erase-only    the region opened, refreshed, and erased     (emulator control)
    production    begin -> frame -> notice -> frame -> end     (the reported bug)
    suspend       same, but the notice is bracketed by the
                  replica's suspend/resume                     (the proposed fix)

Run:

    uv run python spikes/debug/retry-notice-fuses-with-waiting-line/screen_mre.py
"""

from __future__ import annotations

from typing import Callable

from rich.console import Console
from rich.live import Live
from rich.text import Text

from replica_suspending_waiting_indicator import SuspendingWaitingIndicator
from teddy_executor.adapters.outbound.console_waiting_indicator import (
    SPINNER_REFRESH_PER_SECOND,
    AtexitExitHooks,
    WaitingIndicator,
)
from teddy_executor.core.utils.io import Tee

LABEL = "Waiting for Pathfinder to respond..."
NOTICE = "[yellow]Empty response received (Attempt 1/3). Retrying...[/yellow]"
NOTICE_TEXT = "Empty response received"
RESUMED_ELAPSED = "(12s)"
WIDTHS = (80, 200)
ARMS = ("notice-only", "erase-only", "production", "suspend")


class Screen:
    """A minimal ANSI terminal that records the rows a reader would see.

    It models exactly what this reproduction depends on: printable text with
    pending-wrap at the last column, carriage return, line feed, cursor up, and
    erase-in-line/display. Height is not modelled, because stranded scrollback
    is the evidence and the real terminal keeps it.
    """

    def __init__(self, width: int) -> None:
        self.width = width
        self._rows: list[list[str]] = [[]]
        self._row = 0
        self._col = 0
        self._pending_wrap = False

    def write(self, text: str) -> None:
        index = 0
        while index < len(text):
            character = text[index]
            if character == "\x1b":
                index = self._escape(text, index)
                continue
            self._put(character)
            index += 1

    def rows(self) -> list[str]:
        rendered = ["".join(row).rstrip() for row in self._rows]
        while rendered and not rendered[-1]:
            rendered.pop()
        return rendered

    def _reserve(self, row: int) -> None:
        while len(self._rows) <= row:
            self._rows.append([])

    def _put(self, character: str) -> None:
        if character == "\r":
            self._col = 0
            self._pending_wrap = False
            return
        if character == "\n":
            self._row += 1
            self._col = 0
            self._pending_wrap = False
            self._reserve(self._row)
            return
        if self._pending_wrap:
            self._pending_wrap = False
            self._row += 1
            self._col = 0
            self._reserve(self._row)
        row = self._rows[self._row]
        while len(row) < self._col:
            row.append(" ")
        if self._col < len(row):
            row[self._col] = character
        else:
            row.append(character)
        self._col += 1
        if self._col >= self.width:
            self._col = self.width - 1
            self._pending_wrap = True

    def _escape(self, text: str, index: int) -> int:
        if index + 1 >= len(text):
            return len(text)
        if text[index + 1] != "[":
            return index + 2
        end = index + 2
        while end < len(text) and not ("@" <= text[end] <= "~"):
            end += 1
        if end >= len(text):
            return len(text)
        self._apply(text[index + 2 : end], text[end])
        return end + 1

    def _apply(self, parameter: str, final: str) -> None:
        if parameter.startswith("?"):
            return
        numbers = [int(part) for part in parameter.split(";") if part.isdigit()]
        count = numbers[0] if numbers else 1
        self._pending_wrap = False
        if final == "A":
            self._row = max(0, self._row - count)
        elif final == "B":
            self._row += count
            self._reserve(self._row)
        elif final == "C":
            self._col = min(self.width - 1, self._col + count)
        elif final == "D":
            self._col = max(0, self._col - count)
        elif final == "G":
            self._col = min(self.width - 1, max(count, 1) - 1)
        elif final == "K":
            self._erase_line(numbers[0] if numbers else 0)
        elif final == "J":
            mode = numbers[0] if numbers else 0
            if mode == 2:
                self._rows = [[]]
                self._row = 0
                self._col = 0
            elif mode == 0:
                self._erase_line(0)
                del self._rows[self._row + 1 :]

    def _erase_line(self, mode: int) -> None:
        row = self._rows[self._row]
        if mode == 2:
            row.clear()
        elif mode == 0:
            del row[self._col :]
        else:
            for index in range(min(self._col + 1, len(row))):
                row[index] = " "


class RecordingTerminal:
    """A text sink that claims to be an attached terminal and keeps every byte."""

    encoding = "utf-8"
    errors = "strict"

    def __init__(self, screen: Screen) -> None:
        self._screen = screen
        self.raw = ""

    def isatty(self) -> bool:
        return True

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self.raw += text
        self._screen.write(text)
        return len(text)

    def flush(self) -> None:
        return None


class Clock:
    """A stepped monotonic clock so frames and elapsed text are deterministic."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now


class SteppedLive:
    """A real rich ``Live`` region advanced one refresh at a time.

    ``create_live`` builds the production region with the same flags; the only
    difference here is ``auto_refresh=False``, so the probe -- not a background
    thread -- decides when a frame is drawn.
    """

    def __init__(self, console: Console, get_renderable: Callable[[], Text]) -> None:
        self._live = Live(
            console=console,
            get_renderable=get_renderable,
            transient=True,
            redirect_stdout=False,
            redirect_stderr=False,
            auto_refresh=False,
            refresh_per_second=SPINNER_REFRESH_PER_SECOND,
        )

    def start(self) -> None:
        self._live.start(refresh=True)

    def refresh(self) -> None:
        self._live.refresh()

    def stop(self) -> None:
        self._live.stop()


def run_arm(arm: str, width: int) -> tuple[list[str], list[str], str, str]:
    """Drive one arm and return the screen while open, after end, log, and raw."""
    screen = Screen(width)
    log = __import__("io").StringIO()
    clock = Clock()
    regions: list[SteppedLive] = []

    def factory(console: Console, get_renderable: Callable[[], Text]) -> SteppedLive:
        region = SteppedLive(console, get_renderable)
        regions.append(region)
        return region

    terminal = RecordingTerminal(screen)
    original_stderr = __import__("sys").stderr
    __import__("sys").stderr = terminal
    during: list[str] = []
    final: list[str] = []
    captured = ""
    try:
        with Tee(log):
            console = Console(stderr=True, width=width, height=24)
            indicator_class = (
                SuspendingWaitingIndicator if arm == "suspend" else WaitingIndicator
            )
            indicator = indicator_class(
                console=console,
                live_factory=factory,
                exit_hooks=AtexitExitHooks(),
                monotonic=clock.monotonic,
            )
            if arm == "notice-only":
                console.print(NOTICE)
                during = screen.rows()
                final = screen.rows()
            else:
                indicator.begin(LABEL)
                if not regions:
                    raise RuntimeError(
                        "the indicator drew nothing: the injected console did not "
                        "report is_terminal, so the probe cannot observe a region"
                    )
                clock.now = 6.0
                regions[-1].refresh()
                clock.now = 9.0
                if arm != "erase-only":
                    if arm == "suspend":
                        indicator.suspend()
                        try:
                            console.print(NOTICE)
                        finally:
                            indicator.resume()
                    else:
                        console.print(NOTICE)
                clock.now = 12.0
                regions[-1].refresh()
                during = screen.rows()
                indicator.end()
                final = screen.rows()
            captured = log.getvalue()
    finally:
        __import__("sys").stderr = original_stderr
    return during, final, captured, terminal.raw


def _show(title: str, rows: list[str]) -> None:
    print(f"   {title}:")
    if not rows:
        print("     <screen empty>")
        return
    for index, row in enumerate(rows):
        marker = "  <-- FUSED" if LABEL in row and NOTICE_TEXT in row else ""
        print(f"     [{index}] {row!r}{marker}")


def main() -> None:
    observed: dict[tuple[str, int], tuple[list[str], list[str], str, str]] = {}

    for width in WIDTHS:
        print(f"\n=== terminal width {width} ===")
        for arm in ARMS:
            during, final, captured, raw = run_arm(arm, width)
            observed[(arm, width)] = (during, final, captured, raw)
            print(f"\n -- {arm} --")
            _show("screen while the wait was open", during)
            _show("screen after end", final)
            print(f"   history.log holds the notice: {NOTICE_TEXT in captured}")
            print(f"   history.log holds spinner frames: {LABEL in captured}")

    failures: list[str] = []

    def check(condition: bool, message: str) -> None:
        if not condition:
            failures.append(message)

    for width in WIDTHS:
        final = observed[("erase-only", width)][1]
        check(not final, f"erase-only at {width} left rows behind: {final!r}")
        final = observed[("notice-only", width)][1]
        check(
            any(NOTICE_TEXT in row for row in final),
            f"notice-only at {width} lost the notice: {final!r}",
        )
        check(
            not any(LABEL in row for row in final),
            f"notice-only at {width} drew spinner text: {final!r}",
        )
        during, final = observed[("production", width)][:2]
        if width == 80:
            check(
                any(LABEL in row and NOTICE_TEXT in row for row in during + final),
                f"production at {width} did not fuse the notice with the region: "
                f"{during!r} / {final!r}",
            )
        during, final = observed[("suspend", width)][:2]
        check(
            not any(LABEL in row for row in final),
            f"suspend at {width} left spinner text in scrollback: {final!r}",
        )
        check(
            any(NOTICE_TEXT in row for row in final),
            f"suspend at {width} lost the notice: {final!r}",
        )
        check(
            any(RESUMED_ELAPSED in row for row in during),
            f"suspend at {width} reset the elapsed anchor: {during!r}",
        )

    for width in WIDTHS:
        for arm in ARMS:
            captured = observed[(arm, width)][2]
            check(
                LABEL not in captured,
                f"{arm} at {width} wrote spinner frames into history.log",
            )
            if arm != "erase-only":
                check(
                    NOTICE_TEXT in captured,
                    f"{arm} at {width} dropped the notice from history.log",
                )

    print("\n=== verdict ===")
    if failures:
        print("FAIL")
        for failure in failures:
            print(f" - {failure}")
        for width in WIDTHS:
            raw = observed[("production", width)][3]
            print(f"\nproduction raw stream at width {width}: {raw[:600]!r}")
        raise SystemExit(1)

    print("PASS: the emulator controls hold, production fuses the notice into the")
    print("region's row, and the suspend/resume bracket keeps the notice clean")
    print("while the elapsed anchor survives.")


if __name__ == "__main__":
    main()
