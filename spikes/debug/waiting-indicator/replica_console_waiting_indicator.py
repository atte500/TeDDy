"""Replica of the waiting indicator drawing past the log mirror.

The probes proved the mount point: ``Console.file`` resolves late to
``sys.stderr``, which ``Tee`` has replaced with a mirroring writer for the whole
turn, so every refresh of the transient line reaches ``history.log``. This
replica keeps the production module's terminal gate, label, frame counter, and
teardown unchanged and changes one thing: the region is built on the console
whose file is the terminal *behind* that mirror.

``presentation_stream`` and ``presentation_console`` are the helpers this case
proposes to add, the first beside ``Tee`` in ``core/utils/io.py``; every other
import resolves an unaltered dependency from ``src/``.
"""

from __future__ import annotations

import atexit
import logging
from typing import Callable, Protocol, TextIO, TypeVar

from rich.console import Console
from rich.live import Live
from rich.text import Text

from teddy_executor.core.utils.io import _TeeWriter

logger = logging.getLogger(__name__)

SPINNER_FRAMES: tuple[str, ...] = tuple("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
SPINNER_REFRESH_PER_SECOND = 10


def presentation_stream(stream: TextIO) -> TextIO:
    """Return the terminal behind a mirroring writer, or ``stream`` itself."""
    if isinstance(stream, _TeeWriter):
        return stream._original
    return stream


def presentation_console(console: Console) -> Console:
    """Return the console the transient line draws on.

    An unmirrored console is returned unchanged, so a run without a ``Tee``
    keeps drawing on the very object the interactor owns and no existing
    behaviour moves.
    """
    stream = console.file
    terminal = presentation_stream(stream)
    if terminal is stream:
        return console
    return Console(file=terminal, width=console.width, height=console.height)


class IWaitingIndicator(Protocol):
    """The waiting surface the console interactor delegates to."""

    def begin(self, message: str) -> None: ...

    def end(self) -> None: ...


class ILiveRegion(Protocol):
    """The slice of a rich ``Live`` region the indicator drives."""

    def start(self) -> None: ...

    def stop(self) -> None: ...


class IExitHooks(Protocol):
    """The two-operation slice of an exit-hook registry the indicator drives."""

    def register(self, hook: Callable[[], None]) -> None: ...

    def unregister(self, hook: Callable[[], None]) -> None: ...


class AtexitExitHooks:
    """Adapts the ``atexit`` module to ``IExitHooks``."""

    def register(self, hook: Callable[[], None]) -> None:
        atexit.register(hook)

    def unregister(self, hook: Callable[[], None]) -> None:
        atexit.unregister(hook)


LiveFactory = Callable[[Console, Callable[[], Text]], ILiveRegion]

LiveRegionT = TypeVar("LiveRegionT", bound=ILiveRegion)


def create_live(
    console: Console,
    get_renderable: Callable[[], Text],
    live_class: Callable[..., LiveRegionT],
) -> LiveRegionT:
    """Build the live region for one wait, typed as the class handed in."""
    return live_class(
        console=console,
        get_renderable=get_renderable,
        transient=True,
        redirect_stdout=False,
        redirect_stderr=False,
        refresh_per_second=SPINNER_REFRESH_PER_SECOND,
    )


def _production_live_factory(
    console: Console, get_renderable: Callable[[], Text]
) -> ILiveRegion:
    """Build one production region from rich's ``Live``."""
    return create_live(console, get_renderable, Live)


def create_indicator(console: Console) -> "WaitingIndicator":
    """Build the production indicator for ``console``."""
    return WaitingIndicator(
        console=console,
        live_factory=_production_live_factory,
        exit_hooks=AtexitExitHooks(),
    )


class WaitingIndicator:
    """Owns the one transient line drawn for the duration of a model call."""

    def __init__(
        self,
        console: Console,
        live_factory: LiveFactory,
        exit_hooks: IExitHooks,
    ) -> None:
        assert console is not None, "WaitingIndicator requires a console"
        assert live_factory is not None, "WaitingIndicator requires a live factory"
        assert exit_hooks is not None, "WaitingIndicator requires an exit registry"
        self._console = console
        self._live_factory = live_factory
        self._exit_hooks = exit_hooks
        self._live: ILiveRegion | None = None
        self._message = ""
        self._frame = 0
        self._teardown_hook = self._teardown

    def begin(self, message: str) -> None:
        """Open the region, or replace its label when one is already open."""
        if not self._console.is_terminal:
            return
        self._message = message
        if self._live is not None:
            return
        self._frame = 0
        try:
            # The delta: the gate reads the injected console, the drawing reads
            # the terminal behind any mirror, so the audit log stays free of
            # animation frames while durable output keeps flowing into it.
            surface = presentation_console(self._console)
            live = self._live_factory(surface, self._render)
            self._live = live
            self._exit_hooks.register(self._teardown_hook)
            live.start()
        except Exception as error:
            logger.warning("The waiting indicator could not start: %s", error)
            self._live = None
            self._exit_hooks.unregister(self._teardown_hook)

    def end(self) -> None:
        """Erase the region; a no-op when no region is open."""
        if self._live is None:
            return
        self._teardown()

    def _render(self) -> Text:
        """Return the transient line, advancing one frame per refresh."""
        frame = SPINNER_FRAMES[self._frame % len(SPINNER_FRAMES)]
        self._frame += 1
        return Text(f"{frame} {self._message}", style="cyan")

    def _teardown(self) -> None:
        """Release the region and the exit hook that guards it."""
        live = self._live
        if live is None:
            return
        self._live = None
        self._exit_hooks.unregister(self._teardown_hook)
        try:
            live.stop()
        except Exception as error:
            logger.warning("The waiting indicator could not stop cleanly: %s", error)
