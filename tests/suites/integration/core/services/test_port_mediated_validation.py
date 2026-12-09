"""Integration: the port-mediated run validates the plan exactly once.

``SessionOrchestrator`` — the production ``IRunPlanUseCase`` binding — validates
a plan and then delegates to ``ExecutionOrchestrator`` with ``pre_validated=True``
so the identical second pass is skipped. Registering ONE counting validator into
the composed graph proves that invariant over the real wiring: a port-mediated
run observes a single ``validate`` call, while a directly constructed
``ExecutionOrchestrator`` still validates once by default.
"""

from teddy_executor.core.domain.models import (
    ActionData,
    ActionLog,
    ActionStatus,
    Plan,
)
from teddy_executor.core.domain.models.orchestrator_ports import OrchestratorPorts
from teddy_executor.core.ports.inbound.plan_parser import IPlanParser
from teddy_executor.core.ports.inbound.plan_validator import IPlanValidator
from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
from teddy_executor.core.ports.outbound import IFileSystemManager, IUserInteractor
from teddy_executor.core.ports.outbound.execution_report_assembler import (
    IExecutionReportAssembler,
)
from teddy_executor.core.services.action_executor import ActionExecutor
from teddy_executor.core.services.execution_orchestrator import ExecutionOrchestrator
from tests.harness.setup.mocking import register_mock, spec_mock


def _pre_executed_plan() -> Plan:
    """A one-action plan whose action already ran, so no dispatch is required."""
    log = ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="EXECUTE",
        params={"command": "ls"},
    )
    action = ActionData(
        type="EXECUTE",
        params={"command": "ls"},
        description="step",
        executed=True,
        action_log=log,
    )
    return Plan(title="Plan", rationale="Test", actions=[action])


def test_a_port_mediated_run_validates_the_plan_exactly_once(env):
    """``IRunPlanUseCase`` validates once and skips the executor's second pass.

    The counting validator is registered as the single ``IPlanValidator`` before
    ``IRunPlanUseCase`` is resolved, so the real ``SessionOrchestrator`` and its
    inner ``ExecutionOrchestrator`` share it. One ``validate`` call proves the
    ``pre_validated=True`` delegation skipped the redundant pass; a broken
    forwarding would surface here as two calls.
    """
    validator = register_mock(env.container, IPlanValidator)
    validator.validate.return_value = []

    orchestrator = env.get_service(IRunPlanUseCase)
    orchestrator.execute(plan=_pre_executed_plan(), require_approval=False)

    validator.validate.assert_called_once()


def test_a_directly_constructed_execution_orchestrator_still_validates(env):
    """A direct ``ExecutionOrchestrator`` (default) keeps its own validation pass."""
    validator = spec_mock(IPlanValidator)
    validator.validate.return_value = []
    container = env.container
    orchestrator = ExecutionOrchestrator(
        ports=OrchestratorPorts(
            plan_parser=container.resolve(IPlanParser),
            plan_validator=validator,
            action_executor=container.resolve(ActionExecutor),
            file_system_manager=container.resolve(IFileSystemManager),
            report_assembler=container.resolve(IExecutionReportAssembler),
            user_interactor=container.resolve(IUserInteractor),
            plan_reviewer=None,
            interrupt_guard=None,
        )
    )

    orchestrator.execute(plan=_pre_executed_plan(), require_approval=False)

    validator.validate.assert_called_once()
