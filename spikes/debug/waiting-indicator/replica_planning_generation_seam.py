"""Replica of the proposed ``generate_plan`` seam.

Production shape: ``_perform_generation_with_retry`` opens the wait on the
``interruptible-call`` worker and a ``finally`` closes it there. A quit raises
``KeyboardInterrupt`` on the *waiting* thread, so that ``finally`` is
unreachable and the transient line survives into the boundary notice.

The fix erases on the thread that receives the interrupt, immediately around
``run_interruptible`` and before the boundary prints anything. ``end()`` is a
no-op once the worker's own ``finally`` has run, so the erase cannot double-stop
a region.

``erase_on_interrupt`` reproduces the defect when false and the fix when true,
so one MRE can carry both rows.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol, TypeVar

T = TypeVar("T")

# The transient line's own wording: neutral, because the durable banner one
# line above already names the persona.
INDICATOR_LABEL = "Awaiting response..."


class IWaitSurface(Protocol):
    """The two display-only operations the seam needs from the interactor."""

    def begin_waiting(self, message: str) -> None: ...

    def end_waiting(self) -> None: ...


def plan_with_wait(
    interactor: IWaitSurface,
    run: Callable[[Callable[[], T]], T],
    work: Callable[[], T],
    *,
    erase_on_interrupt: bool,
) -> T:
    """Mirror of ``generate_plan`` around the worker-bracketed model call."""

    def worker_side() -> T:
        interactor.begin_waiting(INDICATOR_LABEL)
        try:
            return work()
        finally:
            interactor.end_waiting()

    try:
        return run(worker_side)
    except KeyboardInterrupt:
        # The wait lives on the worker, so this thread owns the erase: the
        # boundary notice prints next and must not land on the spinner line.
        if erase_on_interrupt:
            interactor.end_waiting()
        raise
