from dataclasses import replace
from datetime import datetime

import pytest

from teddy_executor.core.domain.models import (
    ActionLog,
    ActionStatus,
    ExecutionReport,
    RunStatus,
    RunSummary,
)
from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.llm_client import ILlmClient
from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
from teddy_executor.core.domain.models.report_assembly_data import ReportAssemblyData
from teddy_executor.core.services.execution_report_assembler import (
    ExecutionReportAssembler,
)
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
    mock_env,
):
    # A terminal is attached, so the interrupt prompt is genuinely reachable:
    # presence is injected rather than left to a truthy default.
    mock_env.isatty.return_value = True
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
        system_environment=mock_env,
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
    # The handler writes the reply into the report's metadata, which the
    # assembler binds to the plan's own dict in production. The mocked
    # run_plan hands back a separate dict, so the report is the surface this
    # assertion can honestly observe.
    assert result.metadata["user_request"] == "Try something else"
    orchestrator._lifecycle_manager.finalize_turn.assert_called_once()


@pytest.mark.anyio
async def test_reply_reaches_the_plan_annotation_through_the_assembled_report(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
):
    """One write serves both the rendered section and the console echo.

    The assembler binds the report's metadata to the plan's own dict and the
    interrupt path rebuilds only the run summary, so recording the reply on the
    report is what puts it on the plan's annotation. A second write to the plan
    would be redundant rather than load-bearing.
    """
    mock_fs.path_exists.return_value = True
    mock_fs.read_file.return_value = "### Plan\nRationale"

    plan = Plan(
        title="Interrupted Plan",
        rationale="Rationale",
        actions=[ActionData(type="EXECUTE", params={"command": "echo 1"})],
    )
    mock_plan_parser.parse.return_value = plan
    mock_plan_validator.validate.return_value = []

    assembled = ExecutionReportAssembler().assemble(
        ReportAssemblyData(
            plan=plan,
            action_logs=[
                ActionLog(status=ActionStatus.SKIPPED, action_type="EXECUTE", params={})
            ],
            start_time=datetime.now(),
        )
    )
    mock_run_plan.execute.return_value = replace(
        assembled,
        run_summary=replace(assembled.run_summary, status=RunStatus.INTERRUPTED),
    )
    mock_user_interactor.ask_question.return_value = "Retry the tests"

    result = orchestrator.execute(plan_path="session/turn1/plan.md")

    assert result is not None
    assert result.user_request == "Retry the tests"
    assert plan.metadata["user_request"] == "Retry the tests"


@pytest.mark.anyio
async def test_annotation_then_decline_writes_nothing(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
):
    """An unconfirmed annotation is a draft, so a declined quit discards it.

    The reviewer harvests the message key's text into the caller's own plan
    metadata in memory only, so it is never a file until something writes it.
    Declining the continuation writes nothing at all: the turn keeps its
    reviewed plan, gains no report, and the annotation reaches no surface.
    """
    mock_fs.path_exists.return_value = True
    mock_fs.read_file.return_value = "### Plan\nRationale"

    plan = Plan(
        title="Annotated Plan",
        rationale="Rationale",
        actions=[ActionData(type="EXECUTE", params={"command": "echo 1"})],
        metadata={"user_request": "Draft annotation"},
    )
    mock_plan_parser.parse.return_value = plan
    mock_plan_validator.validate.return_value = []

    mock_run_plan.execute.return_value = create_interrupt_report()
    mock_user_interactor.ask_question.return_value = ""

    result = orchestrator.execute(plan_path="session/turn1/plan.md")

    assert result is None
    orchestrator._lifecycle_manager.persist_report.assert_not_called()
    orchestrator._lifecycle_manager.finalize_turn.assert_not_called()
    mock_fs.write_file.assert_not_called()


@pytest.mark.anyio
async def test_annotation_then_reply_supersedes_the_annotation(  # noqa: PLR0913
    orchestrator,
    mock_user_interactor,
    mock_fs,
    mock_run_plan,
    mock_plan_parser,
    mock_plan_validator,
):
    """A newer explicit decision supersedes a draft annotation, once.

    The assembler binds the report's metadata to the plan's own dict, so the
    reply overwrites the draft in one place and the single ``## User Request``
    section renders that one value. The report is assembled for real here
    because the mocked ``run_plan`` hands back a separate dict and would pass
    this for the wrong reason.
    """
    mock_fs.path_exists.return_value = True
    mock_fs.read_file.return_value = "### Plan\nRationale"

    plan = Plan(
        title="Annotated Plan",
        rationale="Rationale",
        actions=[ActionData(type="EXECUTE", params={"command": "echo 1"})],
        metadata={"user_request": "Draft annotation"},
    )
    mock_plan_parser.parse.return_value = plan
    mock_plan_validator.validate.return_value = []

    assembled = ExecutionReportAssembler().assemble(
        ReportAssemblyData(
            plan=plan,
            action_logs=[
                ActionLog(status=ActionStatus.SKIPPED, action_type="EXECUTE", params={})
            ],
            start_time=datetime.now(),
        )
    )
    mock_run_plan.execute.return_value = replace(
        assembled,
        run_summary=replace(assembled.run_summary, status=RunStatus.INTERRUPTED),
    )
    mock_user_interactor.ask_question.return_value = "Actual reply"

    result = orchestrator.execute(plan_path="session/turn1/plan.md")

    assert result is not None
    assert result.user_request == "Actual reply"
    assert result.metadata is plan.metadata
    assert plan.metadata["user_request"] == "Actual reply"
