"""Contract tests for the two additive seams behind the plan-ready fix.

The transient wait must stay open until the plan is visible, and the plan must
be validated once per turn. Both are introduced as keyword-only flags defaulting
to ``False`` so every existing caller keeps its current behavior. A port's
signature is its contract, so these tests pin the declarations themselves.
"""

import inspect

from teddy_executor.core.ports.inbound.planning_use_case import IPlanningUseCase
from teddy_executor.core.services.execution_orchestrator import ExecutionOrchestrator
from teddy_executor.core.services.planning_service import PlanningService


def _assert_keyword_only_flag(signature: inspect.Signature, name: str) -> None:
    parameters = signature.parameters
    assert name in parameters, f"missing additive seam '{name}'"
    parameter = parameters[name]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is False


def test_planning_port_declares_keyword_only_hold_wait() -> None:
    _assert_keyword_only_flag(
        inspect.signature(IPlanningUseCase.generate_plan), "hold_wait"
    )


def test_planning_service_mirrors_hold_wait() -> None:
    _assert_keyword_only_flag(
        inspect.signature(PlanningService.generate_plan), "hold_wait"
    )


def test_execution_orchestrator_declares_keyword_only_pre_validated() -> None:
    _assert_keyword_only_flag(
        inspect.signature(ExecutionOrchestrator.execute), "pre_validated"
    )
