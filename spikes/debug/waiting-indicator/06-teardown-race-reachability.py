"""Probe: is the pre-lock check-then-clear reachable from two erasing threads?

Deliverable 6 assumes the ``_live`` read-and-clear can interleave across the
worker's late ``finally`` and the thread that received a quit, so a locked claim
would be observable. The unit suite's race case passed *before* any lock
existed, which leaves two possibilities: the window is merely rare, or CPython's
GIL makes it effectively unreachable. This probe replays the pre-lock teardown
against the locked claim at the same shrunken switch interval the suite uses and
counts how often the unlocked replica stops one region twice.

Both replicas mirror the production attribute access exactly — a ``self._live``
read, a compare, and a store — because the gap between that read and that store
is the object of measurement.

Run: uv run python spikes/debug/waiting-indicator/06-teardown-race-reachability.py
"""

from __future__ import annotations

import sys
import threading

ROUNDS = 1000
SWITCH_INTERVAL = 1e-9


class Region:
    """Records one entry per ``stop`` so a double stop stays countable."""

    def __init__(self) -> None:
        self.stops: list[str] = []

    def stop(self) -> None:
        self.stops.append("stop")


class UnlockedIndicator:
    """Replica of the teardown as it stood before deliverable 6."""

    def __init__(self) -> None:
        self._live: Region | None = Region()

    def end(self) -> None:
        if self._live is None:
            return
        self._teardown()

    def _teardown(self) -> None:
        live = self._live
        if live is None:
            return
        self._live = None
        live.stop()


class LockedIndicator:
    """Replica of the atomic claim deliverable 6 introduces."""

    def __init__(self) -> None:
        self._live: Region | None = Region()
        self._lock = threading.Lock()

    def end(self) -> None:
        if self._live is None:
            return
        self._teardown()

    def _claim_live(self) -> Region | None:
        with self._lock:
            live = self._live
            self._live = None
            return live

    def _teardown(self) -> None:
        live = self._claim_live()
        if live is None:
            return
        live.stop()


def _race(indicator: UnlockedIndicator | LockedIndicator) -> None:
    """Erase one open region from two threads released at the same instant."""
    barrier = threading.Barrier(2)

    def _end() -> None:
        barrier.wait()
        indicator.end()

    threads = [threading.Thread(target=_end) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def _count_double_stops(
    build: type[UnlockedIndicator] | type[LockedIndicator], rounds: int
) -> int:
    double_stops = 0
    for _ in range(rounds):
        indicator = build()
        region = indicator._live
        assert region is not None
        _race(indicator)
        if len(region.stops) > 1:
            double_stops += 1
    return double_stops


def main() -> None:
    previous = sys.getswitchinterval()
    sys.setswitchinterval(SWITCH_INTERVAL)
    try:
        unlocked = _count_double_stops(UnlockedIndicator, ROUNDS)
        locked = _count_double_stops(LockedIndicator, ROUNDS)
    finally:
        sys.setswitchinterval(previous)

    print(f"switch interval while racing: {SWITCH_INTERVAL}")
    print(f"rounds per variant: {ROUNDS}")
    print(f"unlocked double stops: {unlocked}")
    print(f"locked double stops:   {locked}")
    print(f"restored switch interval: {sys.getswitchinterval()}")


if __name__ == "__main__":
    main()
