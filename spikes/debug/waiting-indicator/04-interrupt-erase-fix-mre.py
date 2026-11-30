"""MRE: erasing the transient line from the interrupting thread.

Wires the real ``InterruptGuard``, the real ``run_interruptible``, the real
``WaitingIndicator`` (with a recording region), and the replica seam. The
defect row must leave the region live at notice time; the fix row must have
erased it before the boundary notice could print; the control row must prove a
completed wait still erases exactly once.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from teddy_executor.adapters.outbound.console_waiting_indicator import (  # noqa: E402
    WaitingIndicator,
)
from teddy_executor.core.utils.interrupt_guard import (  # noqa: E402
    InterruptGuard,
    raise_interrupt,
)
from teddy_executor.core.utils.interruptible_call import run_interruptible  # noqa: E402

from replica_planning_generation_seam import plan_with_wait  # noqa: E402

WORK_SECONDS = 5.0
INTERRUPT_AFTER = 0.3
CONTROL_SECONDS = 0.2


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


class RecordingInteractor:
    """Forwards the two display-only operations to a real indicator."""

    def __init__(self, indicator: WaitingIndicator) -> None:
        self._indicator = indicator

    def begin_waiting(self, message: str) -> None:
        self._indicator.begin(message)

    def end_waiting(self) -> None:
        self._indicator.end()


def _indicator() -> tuple[WaitingIndicator, RecordingLive]:
    region = RecordingLive()
    indicator = WaitingIndicator(
        console=TerminalConsole(),
        live_factory=lambda console, render: region,
        exit_hooks=NullExitHooks(),
    )
    return indicator, region


def plan(
    *,
    erase_on_interrupt: bool,
    seconds: float,
    interrupt_after: float | None,
) -> tuple[str, int, str]:
    indicator, region = _indicator()
    surface = RecordingInteractor(indicator)
    guard = InterruptGuard(monotonic=time.monotonic)
    guard.install()
    timer = (
        threading.Timer(interrupt_after, raise_interrupt)
        if interrupt_after is not None
        else None
    )
    if timer is not None:
        timer.start()
    outcome = "completed"
    try:
        plan_with_wait(
            surface,
            run_interruptible,
            lambda: (time.sleep(seconds), "plan")[1],
            erase_on_interrupt=erase_on_interrupt,
        )
    except KeyboardInterrupt:
        outcome = "KeyboardInterrupt"
    finally:
        if timer is not None:
            timer.cancel()
        guard.restore()
    state = "live" if indicator._live is not None else "erased"
    return outcome, region.stopped, state


def main() -> int:
    defect_outcome, defect_stops, defect_state = plan(
        erase_on_interrupt=False, seconds=WORK_SECONDS, interrupt_after=INTERRUPT_AFTER
    )
    print(
        f"defect: outcome={defect_outcome} stop_calls={defect_stops} "
        f"region={defect_state}"
    )

    fix_outcome, fix_stops, fix_state = plan(
        erase_on_interrupt=True, seconds=WORK_SECONDS, interrupt_after=INTERRUPT_AFTER
    )
    print(
        f"fix:    outcome={fix_outcome} stop_calls={fix_stops} region={fix_state}"
    )

    control_outcome, control_stops, control_state = plan(
        erase_on_interrupt=True, seconds=CONTROL_SECONDS, interrupt_after=None
    )
    print(
        f"control: outcome={control_outcome} stop_calls={control_stops} "
        f"region={control_state}"
    )

    reproduced = defect_outcome == "KeyboardInterrupt" and defect_stops == 0
    proven = (
        fix_outcome == "KeyboardInterrupt"
        and fix_stops == 1
        and fix_state == "erased"
        and control_stops == 1
        and control_state == "erased"
    )
    print(f"reproduced={reproduced} fix_proven={proven}")
    print("VERDICT:", "REPRODUCED" if reproduced and proven else "INCONCLUSIVE")
    return 0 if reproduced and proven else 1


if __name__ == "__main__":
    raise SystemExit(main())
