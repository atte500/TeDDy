import pytest
from datetime import datetime

from teddy_executor.core.domain.models import (
    ActionLog,
    ActionStatus,
    ExecutionReport,
    RunStatus,
    RunSummary,
)
from teddy_executor.core.domain.models.plan import Plan
from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.llm_client import ILlmClient
from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
from teddy_executor.core.services.session_lifecycle_manager import (
    SessionLifecycleManager,
)
from teddy_executor.core.services.session_replanner import SessionReplanner
from teddy_executor.core.services.session_orchestrator import SessionOrchestrator
from tests.harness.setup.mocking import spec_mock


@pytest.fixture
def orchestrator(  # noqa: PLR0913
    mock_run_plan,
    mock_session_manager,
    mock_fs,
    mock_plan_validator,
    mock_plan_parser,
    mock_user_interactor,
    mock_planning_service,
):
    replanner = SessionReplanner(
        file_system_manager=mock_fs,
        planning_service=mock_planning_service,
    )

    from teddy_executor.core.domain.models import ProjectContext

    mock_config = spec_mock(IConfigService)
    mock_config.get_setting.side_effect = lambda key, default=None: default

    mock_context_service = spec_mock(IGetContextUseCase)
    mock_context_service.get_context.return_value = ProjectContext(
        header="", content="", items=[]
    )

    orchestrator_instance = SessionOrchestrator(
        execution_orchestrator=mock_run_plan,
        session_service=mock_session_manager,
        file_system_manager=mock_fs,
        plan_validator=mock_plan_validator,
        plan_parser=mock_plan_parser,
        user_interactor=mock_user_interactor,
        lifecycle_manager=spec_mock(SessionLifecycleManager),
        replanner=replanner,
        context_service=mock_context_service,
        config_service=mock_config,
        prompt_manager=spec_mock(IPromptManager),
        llm_client=spec_mock(ILlmClient),
    )
    return orchestrator_instance


def create_interrupt_report(
    user_request: str = "Original",
    action_logs: list[ActionLog] | None = None,
) -> ExecutionReport:
    """The report an interrupted turn leaves behind.

    ``action_logs`` defaults to empty, which is the shape a reviewer quit
    produces before dispatch. A case that needs to state what ran passes the
    logs explicitly, so a skipped or executed outcome is never inferred from
    an absent list.
    """
    summary = RunSummary(
        status=RunStatus.INTERRUPTED,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )
    return ExecutionReport(
        run_summary=summary,
        user_request=user_request,
        metadata={},
        action_logs=list(action_logs or []),
        original_actions=[],
    )


def _declined_quit(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
    report: ExecutionReport,
):
    """Drive a session turn whose interrupt the operator answered with nothing."""
    mock_fs.path_exists.return_value = True
    mock_fs.read_file.return_value = "### Plan\nRationale"

    mock_plan = spec_mock(Plan)
    mock_plan.metadata = {}
    mock_plan_parser.parse.return_value = mock_plan
    mock_plan_validator.validate.return_value = []

    mock_run_plan.execute.return_value = report
    mock_user_interactor.ask_question.return_value = ""
    return orchestrator.execute(plan_path="session/turn1/plan.md", message="Start")


@pytest.mark.parametrize(
    "action_logs",
    [
        [],
        [ActionLog(status=ActionStatus.SKIPPED, action_type="EXECUTE", params={})],
        [ActionLog(status=ActionStatus.PENDING, action_type="EXECUTE", params={})],
    ],
    ids=["nothing-dispatched", "all-skipped", "pending"],
)
@pytest.mark.anyio
async def test_declined_quit_that_executed_nothing_clears_the_marker(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
    action_logs,
):
    """A turn that ran nothing keeps its plan and gains no report."""
    report = create_interrupt_report(
        user_request="Original Message (Should be ignored)",
        action_logs=action_logs,
    )

    result = _declined_quit(
        orchestrator,
        mock_user_interactor,
        mock_fs,
        mock_run_plan,
        mock_plan_parser,
        mock_plan_validator,
        report,
    )

    mock_user_interactor.ask_question.assert_called_once()
    assert result is None
    orchestrator._lifecycle_manager.finalize_turn.assert_not_called()
    orchestrator._lifecycle_manager.persist_report.assert_not_called()
    orchestrator._lifecycle_manager.clear_execution_marker.assert_called_once_with(
        "session/turn1/plan.md"
    )


@pytest.mark.parametrize(
    "status",
    [ActionStatus.SUCCESS, ActionStatus.FAILURE],
    ids=["success", "failure"],
)
@pytest.mark.anyio
async def test_declined_quit_that_executed_an_action_keeps_the_report(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
    status,
):
    """An action that ran, whether it succeeded or failed, is recorded."""
    report = create_interrupt_report(
        action_logs=[ActionLog(status=status, action_type="EXECUTE", params={})],
    )

    result = _declined_quit(
        orchestrator,
        mock_user_interactor,
        mock_fs,
        mock_run_plan,
        mock_plan_parser,
        mock_plan_validator,
        report,
    )

    mock_user_interactor.ask_question.assert_called_once()
    assert result is None
    orchestrator._lifecycle_manager.finalize_turn.assert_not_called()
    orchestrator._lifecycle_manager.clear_execution_marker.assert_not_called()
    orchestrator._lifecycle_manager.persist_report.assert_called_once_with(
        "session/turn1/plan.md", report
    )


@pytest.mark.anyio
async def test_interrupt_with_new_message_continues_session(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
):
    mock_fs.path_exists.return_value = True
    mock_fs.read_file.return_value = "### Plan\nRationale"

    mock_plan = spec_mock(Plan)
    mock_plan.metadata = {}
    mock_plan_parser.parse.return_value = mock_plan
    mock_plan_validator.validate.return_value = []

    report = create_interrupt_report(user_request="Original")
    mock_run_plan.execute.return_value = report

    mock_user_interactor.ask_question.return_value = "Try something else"

    result = orchestrator.execute(plan_path="session/turn1/plan.md")

    assert result is not None
    assert result.user_request == "Try something else"
    assert mock_plan.metadata["user_request"] == "Try something else"
    orchestrator._lifecycle_manager.finalize_turn.assert_called_once()
