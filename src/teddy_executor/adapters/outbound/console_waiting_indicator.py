"""The transient stderr live region drawn while a plan is generated.

A slow model leaves the terminal frozen: the waiting banner prints once and
nothing moves until the plan arrives. ``WaitingIndicator`` owns exactly one
transient line beneath the telemetry, gated on an attached terminal, and erases
it on completion so the settled layout stays byte-identical to a run without
the feature.

Two rich realities shape the production factory. ``Live.start`` enables stdout
and stderr redirection unconditionally rather than only for full-screen mode, so
the factory disables both; otherwise a worker thread would swap the
process-global streams. And ``rich.live`` registers no exit hook of its own, so
a region abandoned by a killed daemon worker would leave the cursor hidden —
hence the hook the indicator registers for the duration of the wait.
"""

from __future__ import annotations

import atexit
import logging
import threading
import time
from typing import Callable, Protocol, TypeVar

from rich.console import Console
from rich.live import Live
from rich.text import Text

from teddy_executor.core.utils.io import presentation_stream

logger = logging.getLogger(__name__)

SPINNER_FRAMES: tuple[str, ...] = tuple("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏")
SPINNER_REFRESH_PER_SECOND = 10

SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600


def format_elapsed(seconds: float) -> str:
    """Render an elapsed duration as ``45s``, ``1m0s``, or ``1h3m29s``.

    Every unit from the highest nonzero is rendered and nothing is zero-padded,
    so the field grows at each boundary rather than narrowing as the wait gets
    longer. It floors to whole seconds, because a tenths digit repainting ten
    times a second would read as noise rather than as progress.
    """
    total = int(seconds)
    if total < SECONDS_PER_HOUR:
        minutes, remainder = divmod(total, SECONDS_PER_MINUTE)
        return f"{minutes}m{remainder}s" if minutes else f"{remainder}s"
    hours, past_hours = divmod(total, SECONDS_PER_HOUR)
    minutes, remainder = divmod(past_hours, SECONDS_PER_MINUTE)
    return f"{hours}h{minutes}m{remainder}s"


class IWaitingIndicator(Protocol):
    """The waiting surface the console interactor delegates to.

    ``begin``/``end`` open and close a wait; ``suspend``/``resume`` bracket a
    durable write so it never lands in the region's row.
    """

    def begin(self, message: str) -> None: ...

    def end(self) -> None: ...

    def suspend(self) -> None: ...

    def resume(self) -> None: ...


class ILiveRegion(Protocol):
    """The slice of a rich ``Live`` region the indicator drives."""

    def start(self) -> None: ...

    def stop(self) -> None: ...


class IExitHooks(Protocol):
    """The two-operation slice of an exit-hook registry the indicator drives."""

    def register(self, hook: Callable[[], None]) -> None: ...

    def unregister(self, hook: Callable[[], None]) -> None: ...


class AtexitExitHooks:
    """Adapts the ``atexit`` module to ``IExitHooks``.

    ``atexit.register`` returns the callable and accepts forwarded arguments, so
    the module implements both operations without being structurally assignable
    to this protocol. Narrowing it here is what lets the production bind site
    type-check instead of being silenced with a cast.
    """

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
    """Build the live region for one wait, typed as the class handed in.

    ``live_class`` is supplied by the caller, so the composition site binds
    ``Live`` and a test can bind a recording double — and receive that double
    back, so its own lifecycle stays observable through the concrete type.
    """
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


def create_indicator(console: Console) -> WaitingIndicator:
    """Build the production indicator for ``console``.

    This is the one place the production region and the interpreter-exit
    registry are bound, so the indicator stays constructible from recording
    doubles.
    """
    return WaitingIndicator(
        console=console,
        live_factory=_production_live_factory,
        exit_hooks=AtexitExitHooks(),
        monotonic=time.monotonic,
    )


def presentation_console(console: Console) -> Console:
    """Return the console the transient line draws on.

    ``Tee`` mirrors the process streams for the whole turn, and a console built
    the way the interactor builds one resolves its file at write time, so
    drawing on it would send every refresh of the transient line into
    ``history.log``. The region therefore draws on the terminal behind that
    mirror, while the banner, the telemetry, and the retry notices keep writing
    through the console the adapter owns. An unmirrored console is returned
    unchanged, so a run without a ``Tee`` stays byte-identical. The derived
    console is left unsized on purpose: rich re-reads the terminal size on
    every refresh, so the region follows a mid-wait resize instead of keeping
    the width captured when it opened.
    """
    stream = console.file
    terminal = presentation_stream(stream)
    if terminal is stream:
        return console
    return Console(file=terminal)


class WaitingIndicator:
    """Owns the one transient line drawn for the duration of a model call."""

    def __init__(
        self,
        console: Console,
        live_factory: LiveFactory,
        exit_hooks: IExitHooks,
        monotonic: Callable[[], float],
    ) -> None:
        assert console is not None, "WaitingIndicator requires a console"
        assert live_factory is not None, "WaitingIndicator requires a live factory"
        assert exit_hooks is not None, "WaitingIndicator requires an exit registry"
        assert monotonic is not None, "WaitingIndicator requires a monotonic clock"
        self._console = console
        self._live_factory = live_factory
        self._exit_hooks = exit_hooks
        self._monotonic = monotonic
        self._live: ILiveRegion | None = None
        self._message = ""
        self._frame = 0
        self._started_at = 0.0
        # A durable write between ``suspend`` and ``resume`` leaves the region
        # erased; the flag is what tells ``resume`` to redraw it.
        self._suspended = False
        # Teardown is reachable from the worker's ``finally`` and from the
        # thread that receives a quit, so ownership transfers under this lock.
        self._lock = threading.Lock()
        # One stable bound method, so the registry can remove the very hook it
        # was given instead of matching a freshly created bound method.
        self._teardown_hook = self._teardown

    def begin(self, message: str) -> None:
        """Open the region, or replace its label when one is already open."""
        if not self._console.is_terminal:
            return
        # A new wait supersedes any interrupted one, so a suspended wait cannot
        # redraw a region after the caller has moved on.
        self._suspended = False
        self._message = message
        if self._live is not None:
            return
        self._frame = 0
        self._started_at = self._monotonic()
        self._open_region()

    def suspend(self) -> None:
        """Erase the region so a durable write owns a clean line.

        The exit hook goes with the region, so a process exit during the write
        finds nothing to stop. The elapsed anchor is deliberately untouched:
        one wait spans the write, so the delay keeps counting from the start.
        """
        if self._release() is not None:
            self._suspended = True

    def resume(self) -> None:
        """Redraw the region a ``suspend`` erased, from the same anchor."""
        if not self._suspended:
            return
        self._suspended = False
        self._open_region()

    def end(self) -> None:
        """Erase the region; a no-op when no region is open."""
        # Cleared before the guard: a suspended region still ends the wait, and
        # a later ``resume`` must not reopen what the caller closed.
        self._suspended = False
        if self._live is None:
            return
        self._teardown()

    def _open_region(self) -> None:
        """Draw one region from the stored label and elapsed anchor."""
        try:
            live = self._live_factory(presentation_console(self._console), self._render)
            self._live = live
            self._exit_hooks.register(self._teardown_hook)
            live.start()
        except Exception as error:
            # Display-only: ``begin_waiting`` runs outside the planning ``try``,
            # so a broken terminal must never abort the turn. rich tears a
            # partially started region down itself, so no stop is issued here.
            logger.warning("The waiting indicator could not start: %s", error)
            self._live = None
            self._exit_hooks.unregister(self._teardown_hook)

    def _render(self) -> Text:
        """Return the transient line, advancing one frame per refresh."""
        frame = SPINNER_FRAMES[self._frame % len(SPINNER_FRAMES)]
        self._frame += 1
        elapsed = format_elapsed(self._monotonic() - self._started_at)
        return Text(f"{frame} ({elapsed}) {self._message}", style="cyan")

    def _claim_live(self) -> ILiveRegion | None:
        """Take exclusive ownership of the open region, or return ``None``.

        Teardown is reachable from the worker's ``finally`` and from the thread
        that receives a quit, so the check-and-clear must be one atomic step: a
        check-then-clear split across threads could hand the same region to
        both of them and stop it twice.
        """
        with self._lock:
            live = self._live
            self._live = None
            return live

    def _teardown(self) -> None:
        """Release the region and the exit hook that guards it."""
        self._release()

    def _release(self) -> ILiveRegion | None:
        """Claim the open region, release its hook, and stop it.

        Returns the released region, or ``None`` when none was open, so a caller
        can distinguish a real erase from a no-op. The lock covers the claim
        only: holding it across ``stop`` would let a worker frozen inside a
        terminal write block the exit hook at shutdown.
        """
        live = self._claim_live()
        if live is None:
            return None
        self._exit_hooks.unregister(self._teardown_hook)
        try:
            live.stop()
        except Exception as error:
            # Teardown runs in a ``finally`` on the worker thread, so raising
            # here would corrupt the error that ended the wait.
            logger.warning("The waiting indicator could not stop cleanly: %s", error)
        return live
