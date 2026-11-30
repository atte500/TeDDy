"""Monotonic retry budget for transient completion failures.

An attempt-counted retry loop measures the wrong thing: after an idle suspend the
socket is dead and every attempt fails in milliseconds, so the budget burns out
while the interface is still reassociating. This budget is bounded by a window of
elapsed monotonic time instead, and it owns the generic HTTP status vocabulary a
provider failure is classified against.

Monotonic time is the right clock because it does not advance while the machine
suspends, so a run that wakes from sleep keeps its whole budget instead of
spending it asleep.

The constants are code constants per the documented product decision that a retry
window is calendar arithmetic rather than a tunable setting. The budget reads and
derives no completion parameter, so it can never alter what reaches a provider.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Optional

RETRY_WINDOW_SECONDS = 30.0
BACKOFF_CAP_SECONDS = 5.0
MINIMUM_USEFUL_DELAY_SECONDS = 0.5

TRANSIENT_STATUS_CODES = frozenset({408, 409, 429})
SERVER_ERROR_MIN_STATUS_CODE = 500


def is_transient_status_code(status_code: int) -> bool:
    """Report whether an HTTP status names an outage rather than a verdict.

    A 408, 409 or 429, or any 5xx, can succeed on another attempt; every other
    code is the provider's final answer, so retrying it repeats a request that
    cannot work and pays for it again. Provider libraries leave their connection
    classes status-less, so this classifies only the failures that carry a code.
    """
    return (
        status_code in TRANSIENT_STATUS_CODES
        or status_code >= SERVER_ERROR_MIN_STATUS_CODE
    )


class RetryBudget:
    """Bounds one retry loop by a window of elapsed monotonic time."""

    def __init__(self, monotonic: Callable[[], float]) -> None:
        self._monotonic = monotonic
        self._started_at = monotonic()
        self._attempts = 0

    @property
    def attempts(self) -> int:
        """How many attempts the loop has started."""
        return self._attempts

    def begin_attempt(self) -> int:
        """Counts an attempt and returns its 1-based ordinal."""
        self._attempts += 1
        return self._attempts

    def elapsed(self) -> float:
        """Seconds of monotonic time spent inside the window so far."""
        return self._monotonic() - self._started_at

    def delay_before_retry(self) -> Optional[float]:
        """Return the sleep before another attempt, or ``None`` to stop.

        The delay grows exponentially but never past ``BACKOFF_CAP_SECONDS`` and
        never past the remaining window, so a retry cannot idle beyond its own
        deadline. A remainder shorter than the minimum useful delay still sleeps
        that minimum, because a zero-length retry fires a request that cannot
        observe the network returning and each one is a potential double bill.
        """
        assert self._attempts >= 1, (
            "delay_before_retry() requires at least one begun attempt; the "
            "budget cannot schedule a retry before anything ran."
        )
        remaining = RETRY_WINDOW_SECONDS - self.elapsed()
        if remaining <= 0:
            # A platform whose monotonic clock advances while the machine
            # suspends can spend the whole window asleep. One grace retry still
            # reopens a fresh connection, so the first failure gets it.
            return MINIMUM_USEFUL_DELAY_SECONDS if self._attempts == 1 else None
        backoff = min(
            MINIMUM_USEFUL_DELAY_SECONDS * (2 ** (self._attempts - 1)),
            BACKOFF_CAP_SECONDS,
        )
        return max(MINIMUM_USEFUL_DELAY_SECONDS, min(backoff, remaining))
