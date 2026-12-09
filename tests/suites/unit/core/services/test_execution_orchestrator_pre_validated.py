"""Unit tests: ``ExecutionOrchestrator.execute`` honouring a pre-validated plan.

The session orchestrator validates a plan before it delegates to the execution
orchestrator. That second, identical pass is pure cost, so ``pre_validated``
lets the caller record the verdict and skip the in-service validation. The
default keeps validating and raising, so a direct or stateless caller is
unchanged.
"""

import pytest

from teddy_executor.core.domain.models import (
    ActionData,
    ActionLog,
    ActionStatus,
    Plan,
)
from teddy_executor.core.domain.models.orchestrator_ports import OrchestratorPorts
from teddy_executor.core.ports.inbound.plan_parser import (
    IPlanParser,
    InvalidPlanError,
)
from teddy_executor.core.ports.inbound.plan_validator import IPlanValidator
from teddy_executor.core.ports.outbound import IFileSystemManager, IUserInteractor
from teddy_executor.core.ports.outbound.execution_report_assembler import (
    IExecutionReportAssembler,
)
from teddy_executor.core.services.action_executor import ActionExecutor
from teddy_executor.core.services.execution_orchestrator import ExecutionOrchestrator
from tests.harness.setup.mocking import POSIXPathMock, spec_mock


def _pre_executed_plan() -> Plan:
    """A one-action plan whose action already ran, so no dispatch is needed."""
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


def _validator_double() -> POSIXPathMock:
    """A spec-bound validator double that passes by default."""
    validator = spec_mock(IPlanValidator)
    validator.validate.return_value = []
    return validator


def _orchestrator_with(env, validator: POSIXPathMock) -> ExecutionOrchestrator:
    """Build the orchestrator with an injected validator over real sibling ports."""
    container = env.container
    return ExecutionOrchestrator(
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


def test_a_pre_validated_plan_skips_the_validator(env) -> None:
    validator = _validator_double()
    orchestrator = _orchestrator_with(env, validator)

    orchestrator.execute(
        plan=_pre_executed_plan(), require_approval=False, pre_validated=True
    )

    validator.validate.assert_not_called()


def test_the_default_still_validates_once(env) -> None:
    validator = _validator_double()
    orchestrator = _orchestrator_with(env, validator)

    orchestrator.execute(plan=_pre_executed_plan(), require_approval=False)

    validator.validate.assert_called_once()


def test_the_default_raises_on_validation_errors(env) -> None:
    validator = _validator_double()
    error = POSIXPathMock()
    error.message = "the plan is invalid"
    error.offending_node = None
    validator.validate.return_value = [error]
    orchestrator = _orchestrator_with(env, validator)

    with pytest.raises(InvalidPlanError):
        orchestrator.execute(plan=_pre_executed_plan(), require_approval=False)
