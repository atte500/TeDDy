"""Unit tests: the waiting indicator protocol's operation surface.

``IWaitingIndicator`` is the one seam the console adapter delegates its wait
rendering to. A durable write during an open wait needs two operations the
original surface lacked: ``suspend`` erases the region so the write owns a clean
line, and ``resume`` redraws it from the anchor it already had. This pins the
surface so a narrower implementer cannot silently drop one half of the bracket.
"""

import inspect

from teddy_executor.adapters.outbound.console_waiting_indicator import (
    IWaitingIndicator,
)


def test_the_protocol_exposes_the_full_wait_surface() -> None:
    # Assert: begin/end open and close a wait; suspend/resume bracket a write.
    for operation in ("begin", "end", "suspend", "resume"):
        assert callable(getattr(IWaitingIndicator, operation, None)), (
            f"IWaitingIndicator must expose {operation}"
        )


def test_suspend_takes_no_argument() -> None:
    # Assert: the bracket claims the open region; it carries no label of its own.
    # A class-level function keeps its implicit receiver, so ``self`` is expected.
    assert list(inspect.signature(IWaitingIndicator.suspend).parameters) == ["self"]


def test_resume_takes_no_argument() -> None:
    # Assert: resume redraws from the stored label and the original anchor, so a
    # caller cannot substitute either one through the bracket.
    assert list(inspect.signature(IWaitingIndicator.resume).parameters) == ["self"]
