"""Unit tests for the interrupt prompt at the session boundary.

``SessionOrchestrator`` asks how to proceed when a reviewer quit interrupted the
plan. The prompt names the key the operator actually pressed, and the question
is asked exactly once per interrupt: a killed command already leaves the session
loop holding the guard, so the orchestrator stays silent in that case.
"""

from datetime import datetime, timezone
from typing import Any

from teddy_executor.core.domain.models.execution_report import (
    ActionLog,
    ActionStatus,
    ExecutionReport,
    RunStatus,
    RunSummary,
)
from teddy_executor.core.services.session_orchestrator import SessionOrchestrator
from teddy_executor.core.utils.session_notices import format_interrupt_prompt


def _interrupted_report(
    action_logs: list[ActionLog] | None = None,
    metadata: dict[str, str] | None = None,
) -> ExecutionReport:
    """The report a reviewer quit or a killed command leaves behind."""
    now = datetime.now(timezone.utc)
    return ExecutionReport(
        plan_title="Interrupted Plan",
        run_summary=RunSummary(
            status=RunStatus.INTERRUPTED, start_time=now, end_time=now
        ),
        action_logs=list(action_logs or []),
        metadata=dict(metadata or {}),
    )


def _killed_action_log() -> ActionLog:
    """The log a command killed mid-flight leaves behind."""
    return ActionLog(status=ActionStatus.INTERRUPTED, action_type="EXECUTE", params={})


def _orchestrator(user_interactor: Any) -> SessionOrchestrator:
    """The interrupt handler reaches only the interactor and the report."""
    return SessionOrchestrator(
        execution_orchestrator=None,
        session_service=None,
        file_system_manager=None,
        plan_validator=None,
        plan_parser=None,
        user_interactor=user_interactor,
        lifecycle_manager=None,
        replanner=None,
        context_service=None,
        config_service=None,
        llm_client=None,
        prompt_manager=None,
    )


def test_reviewer_quit_asks_the_framed_interrupt_prompt(mock_user_interactor: Any):
    """A reviewer quit names the pressed key in the framed prompt."""
    # Arrange
    mock_user_interactor.ask_question.return_value = "Retry the tests"
    orchestrator = _orchestrator(mock_user_interactor)
    report = _interrupted_report(metadata={"interrupt_source": "q"})

    # Act
    result = orchestrator._handle_interrupted_session(report, None)

    # Assert
    mock_user_interactor.ask_question.assert_called_once_with(
        format_interrupt_prompt("q")
    )
    assert result.user_request == "Retry the tests"


def test_killed_action_leaves_the_question_to_the_session_loop(
    mock_user_interactor: Any,
):
    """A killed command means the loop owns the question, so ask nothing here."""
    # Arrange
    orchestrator = _orchestrator(mock_user_interactor)
    report = _interrupted_report(action_logs=[_killed_action_log()])

    # Act
    result = orchestrator._handle_interrupted_session(report, None)

    # Assert
    mock_user_interactor.ask_question.assert_not_called()
    assert result is report
