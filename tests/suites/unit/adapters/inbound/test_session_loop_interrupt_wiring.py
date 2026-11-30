"""Unit tests: session-loop interrupt wiring (tracer bullet).

Drives `_orchestrate_session_loop` directly — the session-loop boundary
is the outermost boundary of the interrupt wiring (real SIGINT at the
CliRunner level is impractical in-process). The tracer-bullet contract:
the container-composed InterruptGuard is resolved and installed around
the turn loop, and a KeyboardInterrupt escaping the loop is caught at
the boundary with a termination notice (immediate-exit semantics:
nothing is in flight, no report, the process exits cleanly).
"""

import signal
import time
from datetime import datetime
from unittest.mock import Mock

from teddy_executor.adapters.inbound.session_cli_handlers import (
    _orchestrate_session_loop,
)
from teddy_executor.core.domain.models import ExecutionReport, RunStatus, RunSummary
from teddy_executor.core.domain.models.orchestrator_ports import OrchestratorPorts
from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
from teddy_executor.core.ports.outbound import ISystemEnvironment, IUserInteractor
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.session_loop_guard import ISessionLoopGuard
from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from teddy_executor.core.utils.interrupt_guard import InterruptGuard
from teddy_executor.core.utils.session_notices import format_interrupt_prompt
from tests.harness.setup.container_stub import ContainerStub


def _build_interrupt_harness(
    resume_side_effect: object = KeyboardInterrupt,
    *,
    presence: bool = False,
    reply: str = "",
) -> tuple[ContainerStub, Mock]:
    """Container stub + orchestrator double for the interrupt wiring.

    The InterruptGuard is a REAL guard over the monotonic clock (the guard
    is core logic — real domain objects, not mock stand-ins); by default
    the orchestrator double raises KeyboardInterrupt from resume() to
    simulate a Ctrl+C escaping the turn loop; tests pinning the handler
    lifecycle inject a capturing side_effect instead.

    Presence is injected rather than inherited from the stub's fallback: an
    unmapped ``ISystemEnvironment`` answers ``isatty()`` with a truthy child
    mock, which would silently turn the no-human fallback into a prompt.
    """
    config_service = Mock(spec=IConfigService)
    config_service.get_setting.side_effect = lambda key, default=None: default

    session_manager = Mock(spec=ISessionManager)
    session_manager.get_latest_turn.return_value = "01"
    session_manager.get_cumulative_cost.return_value = 0.0

    loop_guard = Mock(spec=ISessionLoopGuard)
    loop_guard.should_continue.return_value = (True, None)

    orchestrator = Mock(spec=IRunPlanUseCase)
    orchestrator.resume.side_effect = resume_side_effect

    system_env = Mock(spec=ISystemEnvironment)
    system_env.isatty.return_value = presence

    user_interactor = Mock(spec=IUserInteractor)
    user_interactor.ask_question.return_value = reply

    guard = InterruptGuard(monotonic=time.monotonic)

    container = ContainerStub(
        {
            IRunPlanUseCase: orchestrator,
            ISessionManager: session_manager,
            ISessionLoopGuard: loop_guard,
            IConfigService: config_service,
            InterruptGuard: guard,
            ISystemEnvironment: system_env,
            IUserInteractor: user_interactor,
        }
    )
    return container, orchestrator


def test_session_loop_catches_keyboard_interrupt_with_termination_notice(capsys):
    """A KeyboardInterrupt escaping the turn loop must be caught at the
    session-loop boundary and surfaced as a termination notice — not
    propagate as a raw traceback."""
    # Arrange
    container, _ = _build_interrupt_harness()

    # Act
    _orchestrate_session_loop(
        container=container,
        session_name="test-session",
        require_approval=False,
        no_copy=True,
    )

    # Assert: the boundary converts the signal into the key-tagged interrupt
    # notice. With no source recorded the notice defaults to (Ctrl+C) and
    # carries the shared resume hint on one line (Slice 00-37).
    captured = capsys.readouterr()
    assert (
        "Interrupted by user (Ctrl+C). To continue the session, use `teddy resume`."
        in captured.out
    )


def test_session_loop_names_the_quit_key_when_recorded(capsys):
    """When the guard recorded the `q` source (a bare quit-key press), the
    boundary notice names `q` instead of the default `Ctrl+C` (Slice 00-37).

    The press is recorded inside the run because the real quit-key listener
    records the key and self-delivers SIGINT mid-turn. The interrupt bracket
    clears transient press state on entry, so a source recorded before the loop
    belongs to a previous run and must not name this run's notice.
    """
    # Arrange
    container, orchestrator = _build_interrupt_harness()

    def press_quit_key_then_interrupt(*args: object, **kwargs: object) -> None:
        container.resolve(InterruptGuard).record_source("q")
        raise KeyboardInterrupt

    orchestrator.resume.side_effect = press_quit_key_then_interrupt

    # Act
    _orchestrate_session_loop(
        container=container,
        session_name="test-session",
        require_approval=False,
        no_copy=True,
    )

    # Assert: the notice names the key the user actually pressed.
    captured = capsys.readouterr()
    assert (
        "Interrupted by user (q). To continue the session, use `teddy resume`."
        in captured.out
    )


def test_handler_installed_during_the_turn_loop(monkeypatch):
    """Wiring pin: the guard's SIGINT handler is installed while the turn
    loop runs — the orchestrator's resume() executes under the
    container-composed guard's handler, not the default disposition."""
    # Arrange
    monkeypatch.setattr(
        "teddy_executor.adapters.inbound.cli_helpers.handle_report_output",
        lambda *args, **kwargs: None,
    )
    observed_handlers: list[object] = []

    def capture_handler_and_terminate(
        *args: object, **kwargs: object
    ) -> tuple[str, None]:
        observed_handlers.append(signal.getsignal(signal.SIGINT))
        return ("test-session", None)

    container, _ = _build_interrupt_harness(
        resume_side_effect=capture_handler_and_terminate
    )
    guard = container.resolve(InterruptGuard)

    # Act
    _orchestrate_session_loop(
        container=container,
        session_name="test-session",
        require_approval=False,
        no_copy=True,
    )

    # Assert: resume() ran inside the guard's handler window.
    assert observed_handlers, "resume() must observe the installed SIGINT handler"
    assert observed_handlers[0] == guard._handle_signal


def test_previous_sigint_disposition_restored_after_the_loop(monkeypatch):
    """Wiring pin: the session-loop boundary owns the handler lifecycle —
    the pre-loop SIGINT disposition is restored once the loop exits."""
    # Arrange
    monkeypatch.setattr(
        "teddy_executor.adapters.inbound.cli_helpers.handle_report_output",
        lambda *args, **kwargs: None,
    )
    previous = signal.getsignal(signal.SIGINT)
    assert previous is not None
    container, _ = _build_interrupt_harness(
        resume_side_effect=lambda *args, **kwargs: ("test-session", None)
    )

    try:
        # Act
        _orchestrate_session_loop(
            container=container,
            session_name="test-session",
            require_approval=False,
            no_copy=True,
        )

        # Assert: the boundary restored the caller's disposition.
        assert signal.getsignal(signal.SIGINT) is previous
    finally:
        signal.signal(signal.SIGINT, previous)


def test_container_guard_identity_across_boundary_and_ports_factory(container):
    """Wiring pin: the boundary's guard and the ports-factory guard are the
    SAME instance — the singleton scope shares the WAITING/EXECUTING phase
    state and the interrupted drain flag across the composition root."""
    # Arrange / Act
    guard = container.resolve(InterruptGuard)
    ports = container.resolve(OrchestratorPorts)

    # Assert: one process-global guard instance serves both consumers.
    assert ports.interrupt_guard is guard


def _success_report() -> ExecutionReport:
    """A minimal successful report so the loop reaches its interrupt branch."""
    now = datetime.now()
    return ExecutionReport(
        run_summary=RunSummary(status=RunStatus.SUCCESS, start_time=now, end_time=now)
    )


def _drain_first_turn(container: ContainerStub):
    """Return a resume side_effect whose first turn drains via a `q` press.

    Later turns return no report, so a continuation leaves the loop instead of
    spinning.
    """

    pending = {"first": True}

    def resume(*args: object, **kwargs: object):
        if pending["first"]:
            pending["first"] = False
            guard = container.resolve(InterruptGuard)
            guard.record_source("q")
            guard.interrupted.set()
            return ("test-session", _success_report())
        return ("test-session", None)

    return resume


def test_drained_interrupt_prompts_then_terminates_on_an_empty_reply(
    monkeypatch, capsys
):
    """A drained interrupt with a terminal attached asks how to proceed, and an
    empty reply ends the session with the shared termination notice."""
    monkeypatch.setattr(
        "teddy_executor.adapters.inbound.cli_helpers.handle_report_output",
        lambda *args, **kwargs: None,
    )
    container, orchestrator = _build_interrupt_harness(presence=True)
    orchestrator.resume.side_effect = _drain_first_turn(container)

    # Act
    _orchestrate_session_loop(
        container=container,
        session_name="test-session",
        require_approval=False,
        no_copy=True,
    )

    # Assert: the framed question replaces the one-line notice, and the empty
    # reply ends the session on the shared termination notice.
    user_interactor = container.resolve(IUserInteractor)
    user_interactor.ask_question.assert_called_once_with(format_interrupt_prompt("q"))
    assert (
        "Session terminated. To continue the session, use `teddy resume`."
        in capsys.readouterr().out
    )


def test_drained_interrupt_reply_becomes_the_next_instruction(monkeypatch, capsys):
    """A non-empty reply continues the session: the loop resumes with the
    operator's answer as the next instruction and clears the drain state."""
    monkeypatch.setattr(
        "teddy_executor.adapters.inbound.cli_helpers.handle_report_output",
        lambda *args, **kwargs: None,
    )
    container, orchestrator = _build_interrupt_harness(
        presence=True, reply="Try something else"
    )
    orchestrator.resume.side_effect = _drain_first_turn(container)

    # Act
    _orchestrate_session_loop(
        container=container,
        session_name="test-session",
        require_approval=False,
        no_copy=True,
    )

    # Assert: the answer is threaded into the next turn, the drain flag is
    # cleared so the next turn is not re-prompted, and nothing terminated.
    instructions = [
        call.kwargs["message"] for call in orchestrator.resume.call_args_list
    ]
    assert instructions == [None, "Try something else"]
    assert container.resolve(InterruptGuard).interrupted.is_set() is False
    assert "Session terminated" not in capsys.readouterr().out
