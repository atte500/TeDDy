"""Replica of the proposed fix: erase the waiting region around a durable write.

The production ``WaitingIndicator`` owns one transient region drawn on the
terminal behind the session mirror. This replica adds ``suspend``/``resume`` so a
durable message can claim a clean line while the wait keeps its elapsed anchor.

It subclasses the production class on purpose: claiming under the lock, the exit
hook, the derived drawing console, and the elapsed formatting are the real
implementations. Only the two new operations and the region-opening body are
replicated, because production inlines that body inside ``begin``.
"""

from __future__ import annotations

import logging

from teddy_executor.adapters.outbound.console_waiting_indicator import (
    WaitingIndicator,
    presentation_console,
)

logger = logging.getLogger(__name__)


class SuspendingWaitingIndicator(WaitingIndicator):
    """The production indicator plus a suspend/resume bracket."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self._suspended = False

    def begin(self, message: str) -> None:
        """Open a fresh wait; a suspended wait cannot outlive a new one."""
        self._suspended = False
        super().begin(message)

    def suspend(self) -> None:
        """Erase the region so the next durable write owns a clean line."""
        live = self._claim_live()
        if live is None:
            return
        self._suspended = True
        self._exit_hooks.unregister(self._teardown_hook)
        try:
            live.stop()
        except Exception as error:
            # Display-only: a broken terminal must never break the caller.
            logger.warning("The waiting indicator could not suspend: %s", error)

    def resume(self) -> None:
        """Redraw the region with the elapsed anchor it had before the write."""
        if not self._suspended:
            return
        self._suspended = False
        self._open_region()

    def end(self) -> None:
        """Close the wait, whether the region is drawn or suspended."""
        self._suspended = False
        super().end()

    def _open_region(self) -> None:
        """Draw one region from the stored label and elapsed anchor."""
        try:
            live = self._live_factory(
                presentation_console(self._console), self._render
            )
            self._live = live
            self._exit_hooks.register(self._teardown_hook)
            live.start()
        except Exception as error:
            logger.warning("The waiting indicator could not start: %s", error)
            self._live = None
            self._exit_hooks.unregister(self._teardown_hook)
