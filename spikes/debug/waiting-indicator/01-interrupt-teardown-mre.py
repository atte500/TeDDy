"""MRE: the waiting region is opened on the interruptible worker thread.

``run_interruptible`` runs the model call on a daemon worker while the main
thread polls a future. ``raise_interrupt`` delivers SIGINT to the *main*
thread, so the ``KeyboardInterrupt`` unwinds the waiter, not the worker whose
``finally`` calls ``end_waiting``. The prediction is that the region records no
``stop()`` when the boundary prints its interrupt notice.

Control row: the same call completed without an interrupt must erase the region.
"""

import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "src"))

from teddy_executor.adapters.outbound.console_waiting_indicator import (  # noqa: E402
    WaitingIndicator,
)
from teddy_executor.core.utils.interrupt_guard import (  # noqa: E402
    InterruptGuard,
    raise_interrupt,
)
from teddy_executor.core.utils.interruptible_call import run_interruptible  # noqa: E402

LABEL = "Awaiting response..."


class RecordingLive:
    """A live region that records its own lifecycle instead of drawing."""

    def __init__(self) -> None:
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1


class TerminalConsole:
    """The only console surface the indicator reads."""

    is_terminal = True


class NullExitHooks:
    """Keeps the interpreter's real atexit registry out of the probe."""

    def register(self, hook) -> None:
        pass

    def unregister(self, hook) -> None:
        pass


def build_indicator() -> tuple[WaitingIndicator, RecordingLive]:
    region = RecordingLive()
    indicator = WaitingIndicator(
        console=TerminalConsole(),
        live_factory=lambda console, render: region,
        exit_hooks=NullExitHooks(),
    )
    return indicator, region


def generation(indicator: WaitingIndicator, seconds: float):
    def _call() -> str:
        indicator.begin(LABEL)
        try:
            time.sleep(seconds)
            return "plan"
        finally:
            indicator.end()

    return _call


def run_completed() -> tuple[int, str]:
    indicator, region = build_indicator()
    result = run_interruptible(generation(indicator, 0.2))
    return region.stopped, result


def run_interrupted() -> tuple[int, int, str, str]:
    indicator, region = build_indicator()
    guard = InterruptGuard(monotonic=time.monotonic)
    guard.install()
    threading.Timer(0.3, raise_interrupt).start()
    outcome = "completed"
    try:
        run_interruptible(generation(indicator, 5.0))
    except KeyboardInterrupt:
        outcome = "KeyboardInterrupt"
    finally:
        guard.restore()
    stops_at_notice = region.stopped
    worker = [t.name for t in threading.enumerate() if t.name == "interruptible-call"]
    region_live = "live" if indicator._live is not None else "erased"
    return stops_at_notice, region.started, outcome, region_live + " " + str(worker)


def main() -> int:
    control_stops, control_result = run_completed()
    print(f"control: result={control_result!r} stop_calls={control_stops}")

    stops, starts, outcome, state = run_interrupted()
    print(f"interrupt: outcome={outcome} start_calls={starts} stop_calls={stops}")
    print(f"at notice time: region={state}")

    reproduced = outcome == "KeyboardInterrupt" and stops == 0
    print("VERDICT:", "REPRODUCED" if reproduced else "NOT REPRODUCED")
    return 0 if reproduced else 1


if __name__ == "__main__":
    raise SystemExit(main())
