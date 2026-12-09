"""Proof: one waiting region preserves the timer; reopening resets it.

The spinner-gap fix keeps ONE ``WaitingIndicator`` region open from plan
generation through parsing, validation, and the header render, then erases it
when the plan is ready. That design is only correct if relabeling an already
open region does not restart the elapsed clock -- otherwise the visible timer
would snap back toward ``0s`` the moment validation begins, which is the exact
opposite of "keep the counting going".

This probe drives the REAL ``WaitingIndicator`` with a recording live region
and a fake monotonic clock, and proves:
  A. ``begin`` on an already-open region replaces the label but keeps
     ``_started_at``, so elapsed keeps growing (5s -> 7s under one region).
  B. ``end`` followed by ``begin`` starts a fresh region and resets elapsed
     to ``0s`` -- the regression the fix must avoid by never closing early.

Run:
    uv run python spikes/debug/spinner-plan-gap/03-waiting-timer-continuity.py
"""

from __future__ import annotations

import io
import sys

from rich.console import Console

from teddy_executor.adapters.outbound.console_waiting_indicator import (
    WaitingIndicator,
)


class FakeClock:
    """A monotonic clock the probe advances by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingLive:
    """Stands in for a rich ``Live`` region; records its lifecycle."""

    def __init__(self, get_renderable) -> None:
        self._get_renderable = get_renderable
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1

    def render_plain(self) -> str:
        return self._get_renderable().plain


class RecordingLiveFactory:
    """Builds one recording live region per fresh wait and keeps them."""

    def __init__(self) -> None:
        self.lives: list[RecordingLive] = []

    def __call__(self, console, get_renderable) -> RecordingLive:
        live = RecordingLive(get_renderable)
        self.lives.append(live)
        return live


class RecordingExitHooks:
    """Records the exit hooks the indicator registers and removes."""

    def __init__(self) -> None:
        self.registered: list = []
        self.unregistered: list = []

    def register(self, hook) -> None:
        self.registered.append(hook)

    def unregister(self, hook) -> None:
        self.unregistered.append(hook)


def build_indicator(clock, factory, hooks) -> WaitingIndicator:
    console = Console(file=io.StringIO(), force_terminal=True)
    return WaitingIndicator(
        console=console,
        live_factory=factory,
        exit_hooks=hooks,
        monotonic=clock,
    )


def main() -> int:
    clock = FakeClock()
    factory = RecordingLiveFactory()
    hooks = RecordingExitHooks()
    indicator = build_indicator(clock, factory, hooks)

    # A: one region open across phases; elapsed must keep counting.
    indicator.begin("Waiting for Debugger to respond...")
    region = factory.lives[0]

    clock.advance(5.0)               # generation elapsed five seconds
    at_five = region.render_plain()

    clock.advance(2.0)               # parse + validation still under the region
    at_seven = region.render_plain()

    indicator.begin("Validating plan...")  # relabel while the region stays open
    after_relabel = region.render_plain()

    counting_continues = ("5s" in at_five and "7s" in at_seven
                          and "7s" in after_relabel and region.started == 1)
    label_replaced = "Validating plan..." in after_relabel

    # Erase the instant the plan is ready.
    indicator.end()
    stopped_once = region.stopped == 1

    # B: a fresh begin AFTER end must reset elapsed toward 0s.
    clock.advance(9.0)
    indicator.begin("Waiting again...")
    fresh_region = factory.lives[-1]
    reopened_reset = "0s" in fresh_region.render_plain()

    print("waiting-timer continuity proof\n")
    print(f"A one region keeps counting (5s -> 7s -> 7s) : {counting_continues}")
    print(f"A relabel swaps the visible label            : {label_replaced}")
    print(f"end() stops the open region exactly once     : {stopped_once}")
    print(f"B reopen after end resets elapsed to 0s      : {reopened_reset}")

    ok = counting_continues and label_replaced and stopped_once and reopened_reset
    if ok:
        print(
            "\nRESULT: PASS -- one open region preserves the elapsed clock; only a "
            "close-then-reopen resets it, so the fix must span generation -> parse "
            "-> validate -> header with a single region."
        )
        return 0
    print("\nRESULT: FAIL -- timer behaviour differs from the fix's assumption.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
