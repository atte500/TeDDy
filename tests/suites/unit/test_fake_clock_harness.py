"""Unit tests for the shared scripted monotonic clock.

Production code takes the monotonic reading as an injected
``Callable[[], float]`` so a test can observe a time window without sleeping.
``FakeClock`` is that one double for the whole suite: the ``InterruptGuard``
grace window and the completion retry budget both advance it by hand, so no test
waits on wall-clock time.
"""

from collections.abc import Callable

import pytest

from tests.harness.setup.fake_clock import FakeClock, sleep_advancing_clock


class TestFakeClock:
    """The clock's reading, its scripting surface, and its injection shape."""

    def test_starts_at_zero_by_default(self) -> None:
        # Assert: a fresh clock reads the origin, so elapsed-time arithmetic
        # starts from a known baseline.
        assert FakeClock()() == 0.0

    def test_accepts_an_explicit_start(self) -> None:
        # Assert: a test may begin mid-window instead of always at the origin.
        assert FakeClock(start=12.5)() == 12.5

    def test_advance_moves_the_reading_forward(self) -> None:
        # Arrange
        clock = FakeClock()

        # Act
        clock.advance(2.5)
        clock.advance(1.0)

        # Assert: advances accumulate, exactly as monotonic seconds do.
        assert clock() == 3.5

    def test_is_a_zero_argument_callable_for_injection(self) -> None:
        # Arrange: the injected seam is Callable[[], float], so the instance is
        # passed bare rather than wrapped.
        clock = FakeClock()
        reader: Callable[[], float] = clock

        # Act / Assert
        assert reader() == 0.0

    def test_advance_refuses_a_backwards_step(self) -> None:
        # Arrange
        clock = FakeClock()
        clock.advance(5.0)

        # Act / Assert: a monotonic reading never decreases, so a backwards
        # advance is a test defect rather than a legitimate script.
        with pytest.raises(AssertionError, match="never moves backwards"):
            clock.advance(-1.0)
        assert clock() == 5.0


class TestSleepAdvancingClock:
    """The shared sleep keeps a time-windowed component's clock moving."""

    def test_records_each_delay_and_advances_the_clock(self) -> None:
        # Arrange
        clock = FakeClock()
        recorded: list[float] = []
        sleep = sleep_advancing_clock(clock, recorded)

        # Act
        sleep(0.5)
        sleep(1.0)

        # Assert: the recorded delays are the values the component passed, and
        # the clock moved by their sum.
        assert recorded == [0.5, 1.0]
        assert clock() == 1.5
