"""Shared scripted monotonic clock for time-windowed components.

Components that measure a time window — the interrupt guard's grace period and
the completion retry budget — take the reading as an injected
``Callable[[], float]``, so a test observes the window by advancing this clock
instead of sleeping. The reading never decreases, exactly as ``time.monotonic``
never does.
"""

from __future__ import annotations

from collections.abc import Callable


class FakeClock:
    """A monotonic clock a test advances by hand."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = start

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        assert seconds >= 0, (
            f"FakeClock never moves backwards; cannot advance by {seconds}s."
        )
        self._now += seconds


def sleep_advancing_clock(
    clock: FakeClock, recorded: list[float]
) -> Callable[[float], None]:
    """Build a ``sleep`` that records its delay and advances the clock by it.

    A component that retries sleeps through an injected time service, so a test
    scripting a recurring transient failure must advance the window clock on
    every sleep. Without that the component never reaches its own deadline and
    the test hangs instead of failing.
    """

    def _sleep(duration: float) -> None:
        recorded.append(duration)
        clock.advance(duration)

    return _sleep
