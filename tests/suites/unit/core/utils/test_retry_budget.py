"""Unit coverage for the monotonic retry budget.

The budget bounds one retry loop by a window of elapsed monotonic time rather
than by an attempt count, because the damage after a suspend is measured in time
until the network returns. Every branch is driven through the shared scripted
clock, so no test sleeps and none depends on wall-clock time.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.utils.retry_budget import (
    BACKOFF_CAP_SECONDS,
    MINIMUM_USEFUL_DELAY_SECONDS,
    RETRY_WINDOW_SECONDS,
    RetryBudget,
    is_transient_status_code,
)
from tests.harness.setup.fake_clock import FakeClock


class TestTransientStatusCode:
    """The generic HTTP vocabulary a provider failure is classified against."""

    @pytest.mark.parametrize("status_code", [408, 409, 429, 500, 503, 599])
    def test_an_outage_status_is_transient(self, status_code: int) -> None:
        assert is_transient_status_code(status_code)

    @pytest.mark.parametrize("status_code", [301, 400, 401, 403, 404, 422])
    def test_a_verdict_status_is_permanent(self, status_code: int) -> None:
        assert not is_transient_status_code(status_code)


class TestRetryBudgetWindow:
    """The window, its exponential backoff, and the branches that bound it."""

    def test_begin_attempt_counts_from_one(self) -> None:
        # Arrange
        budget = RetryBudget(FakeClock())

        # Act / Assert: the ordinal drives the exponential backoff.
        assert (budget.begin_attempt(), budget.begin_attempt()) == (1, 2)
        assert budget.attempts == 2

    def test_the_first_failure_sleeps_the_minimum_useful_delay(self) -> None:
        # Arrange
        budget = RetryBudget(FakeClock())
        budget.begin_attempt()

        # Assert: 0.5 s * 2 ** 0 is the minimum, so the shortest retry is a
        # request that can still observe the network returning.
        assert budget.delay_before_retry() == MINIMUM_USEFUL_DELAY_SECONDS

    def test_the_backoff_doubles_with_each_attempt(self) -> None:
        # Arrange
        clock = FakeClock()
        budget = RetryBudget(clock)
        delays: list[float] = []

        # Act
        for _ in range(4):
            budget.begin_attempt()
            delay = budget.delay_before_retry()
            assert delay is not None, (
                "a fresh window always schedules a retry; a None here means the "
                "budget stopped before its deadline"
            )
            delays.append(delay)
            clock.advance(0.1)

        # Assert
        assert delays == [0.5, 1.0, 2.0, 4.0]

    def test_the_backoff_never_exceeds_its_cap(self) -> None:
        # Arrange
        budget = RetryBudget(FakeClock())
        for _ in range(5):
            budget.begin_attempt()

        # Assert: 0.5 s * 2 ** 4 would be 8 s, so the cap is what bounds it.
        assert budget.delay_before_retry() == BACKOFF_CAP_SECONDS

    def test_the_delay_is_truncated_to_the_remaining_window(self) -> None:
        # Arrange: attempt 4 would back off 4 s, but only 1.2 s is left.
        clock = FakeClock()
        budget = RetryBudget(clock)
        for _ in range(4):
            budget.begin_attempt()
        clock.advance(RETRY_WINDOW_SECONDS - 1.2)

        # Assert
        assert budget.delay_before_retry() == pytest.approx(1.2)

    def test_a_remainder_below_the_minimum_still_sleeps_the_minimum(self) -> None:
        # Arrange: 0.1 s is left, and a zero-length retry is not worth a bill.
        clock = FakeClock()
        budget = RetryBudget(clock)
        budget.begin_attempt()
        clock.advance(RETRY_WINDOW_SECONDS - 0.1)

        # Assert
        assert budget.delay_before_retry() == MINIMUM_USEFUL_DELAY_SECONDS

    def test_an_exhausted_window_grants_one_grace_retry(self) -> None:
        # Arrange: a monotonic clock that advances while suspended can spend
        # the whole window asleep, so the first failure still reopens a socket.
        clock = FakeClock()
        budget = RetryBudget(clock)
        budget.begin_attempt()
        clock.advance(RETRY_WINDOW_SECONDS + 5.0)

        # Assert
        assert budget.delay_before_retry() == MINIMUM_USEFUL_DELAY_SECONDS

    def test_an_exhausted_window_stops_after_the_grace_retry(self) -> None:
        # Arrange
        clock = FakeClock()
        budget = RetryBudget(clock)
        budget.begin_attempt()
        budget.delay_before_retry()
        budget.begin_attempt()
        clock.advance(RETRY_WINDOW_SECONDS + 5.0)

        # Assert: a later failure has no budget left to spend.
        assert budget.delay_before_retry() is None

    def test_the_window_measures_elapsed_monotonic_time(self) -> None:
        # Arrange: the window starts wherever the injected clock reads.
        clock = FakeClock(start=100.0)
        budget = RetryBudget(clock)
        budget.begin_attempt()
        clock.advance(RETRY_WINDOW_SECONDS)
        budget.begin_attempt()

        # Assert
        assert budget.elapsed() == RETRY_WINDOW_SECONDS
        assert budget.delay_before_retry() is None

    def test_scheduling_a_retry_before_any_attempt_is_a_defect(self) -> None:
        # Arrange
        budget = RetryBudget(FakeClock())

        # Act / Assert: the grace retry is owed to a failure that actually ran.
        with pytest.raises(AssertionError, match="at least one begun attempt"):
            budget.delay_before_retry()
