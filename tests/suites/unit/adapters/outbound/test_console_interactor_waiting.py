"""Unit tests: the console adapter's waiting delegation.

``ConsoleInteractorAdapter`` owns no rendering of the wait: the open, the
erase-then-redraw bracket around a durable write, and the close are all
forwarded to the ``IWaitingIndicator`` it holds, so the transient line has one
implementation. The indicator arrives through constructor injection, so the
delegation is observed without a live region.
"""

import io
from typing import Any

from rich.console import Console

from teddy_executor.adapters.outbound.console_interactor import (
    ConsoleInteractorAdapter,
)
from teddy_executor.adapters.outbound.console_waiting_indicator import (
    IWaitingIndicator,
)
from tests.harness.setup.mocking import POSIXPathMock

LABEL = "Waiting for pathfinder to respond..."


class RecordingIndicator:
    """A duck-typed indicator recording the waits it was asked to draw."""

    def __init__(self) -> None:
        self.begun: list[str] = []
        self.ends = 0
        self.suspends = 0
        self.resumes = 0

    def begin(self, message: str) -> None:
        self.begun.append(message)

    def end(self) -> None:
        self.ends += 1

    def suspend(self) -> None:
        self.suspends += 1

    def resume(self) -> None:
        self.resumes += 1


class RecordingConsole(Console):
    """A console snapshotting the indicator's bracket state as it prints.

    Capturing the two counters at the moment ``print`` runs is what pins the
    order: the region must already be erased by ``suspend`` and not yet redrawn
    by ``resume``, not merely suspended and resumed somewhere around the write.
    """

    def __init__(self, indicator: RecordingIndicator) -> None:
        super().__init__(file=io.StringIO(), force_terminal=False)
        self._indicator = indicator
        self.bracket_at_print: tuple[int, int] | None = None

    def print(self, *args: Any, **kwargs: Any) -> None:
        self.bracket_at_print = (self._indicator.suspends, self._indicator.resumes)
        super().print(*args, **kwargs)


def _adapter(
    indicator: IWaitingIndicator, console: Console | None = None
) -> ConsoleInteractorAdapter:
    config = POSIXPathMock()
    config.get_setting.return_value = None
    return ConsoleInteractorAdapter(
        system_env=POSIXPathMock(),
        config_service=config,
        console=(
            console
            if console is not None
            else Console(file=io.StringIO(), force_terminal=False)
        ),
        waiting_indicator=indicator,
    )


def test_begin_waiting_delegates_the_label() -> None:
    indicator = RecordingIndicator()

    # Act
    _adapter(indicator).begin_waiting(LABEL)

    # Assert: the indicator owns how the line is drawn.
    assert indicator.begun == [LABEL]


def test_end_waiting_delegates_the_teardown() -> None:
    indicator = RecordingIndicator()
    adapter = _adapter(indicator)

    adapter.begin_waiting(LABEL)

    # Act
    adapter.end_waiting()

    # Assert
    assert indicator.ends == 1


def test_display_message_brackets_the_print_with_the_waiting_region() -> None:
    indicator = RecordingIndicator()
    console = RecordingConsole(indicator)
    adapter = _adapter(indicator, console)

    # Act: an empty-response notice written while the region is open.
    adapter.display_message("Empty response received (Attempt 1/3). Retrying...")

    # Assert: the region is erased before the write and redrawn in the
    # ``finally``, so the notice owns a clean line and the wait survives it.
    assert console.bracket_at_print == (1, 0)
    assert indicator.suspends == 1
    assert indicator.resumes == 1
