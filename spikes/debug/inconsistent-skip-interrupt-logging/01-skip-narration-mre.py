"""MRE 01: what the console shows when an action never dispatches.

Drives the real ``ExecutionOrchestrator`` with a real ``ActionExecutor``, a real
``ActionDispatcher`` (behind a fake action handler), the real report assembler
and the real skip renderer, so every printed line is the production one.

Run: uv run python spikes/debug/inconsistent-skip-interrupt-logging/01-skip-narration-mre.py
"""

from __future__ import annotations

import logging
import sys

from teddy_executor.adapters.outbound.console_interactor_helpers import (
    print_skipped_action,
)
from teddy_executor.core.domain.models import ActionData, Plan
from teddy_executor.core.domain.models.orchestrator_ports import OrchestratorPorts
from teddy_executor.core.services.action_dispatcher import ActionDispatcher
from teddy_executor.core.services.action_executor import ActionExecutor
from teddy_executor.core.services.edit_simulator import EditSimulator
from teddy_executor.core.services.execution_orchestrator import ExecutionOrchestrator
from teddy_executor.core.services.execution_report_assembler import (
    ExecutionReportAssembler,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[logging.StreamHandler(sys.stderr)],
    force=True,
)


class FakePlanParser:
    def parse(self, content, plan_path=None):
        raise AssertionError("A pre-parsed plan must never be re-parsed.")


class FakePlanValidator:
    def validate(self, plan, context_paths=None):
        return []


class FakeFileSystem:
    def read_file(self, path):
        return ""

    def path_exists(self, path):
        return True

    def read_raw_file(self, path):
        return ""


class FakeConfig:
    def get_setting(self, key, default=None):
        return default


class RecordingInteractor:
    """Records every skip while rendering it through the production renderer."""

    def __init__(self) -> None:
        self.skips: list[tuple[str, str]] = []

    def notify_skipped_action(self, action, reason):
        self.skips.append((action.type, reason))
        print_skipped_action(action, reason)

    def confirm_action(self, action, action_prompt, change_set=None):
        return True, ""


class FailingHandler:
    def execute(self, **kwargs):
        return {"stdout": "boom", "stderr": "boom", "return_code": 1}


class FailingActionFactory:
    def create_action(self, action_type, params=None, session_root=None):
        return FailingHandler()


def build_orchestrator() -> tuple[ExecutionOrchestrator, RecordingInteractor]:
    interactor = RecordingInteractor()
    executor = ActionExecutor(
        action_dispatcher=ActionDispatcher(FailingActionFactory()),
        user_interactor=interactor,
        file_system_manager=FakeFileSystem(),
        edit_simulator=EditSimulator(),
        config_service=FakeConfig(),
    )
    ports = OrchestratorPorts(
        plan_parser=FakePlanParser(),
        plan_validator=FakePlanValidator(),
        action_executor=executor,
        file_system_manager=FakeFileSystem(),
        report_assembler=ExecutionReportAssembler(),
        user_interactor=interactor,
        plan_reviewer=None,
        interrupt_guard=None,
    )
    return ExecutionOrchestrator(ports), interactor


def build_plan() -> Plan:
    return Plan(
        title="Skip Narration",
        rationale="Three ways an action can fail to dispatch.",
        actions=[
            ActionData(type="CREATE", params={"path": "a.txt"}, selected=False),
            ActionData(
                type="EXECUTE",
                params={"command": "false"},
                description="The one action that runs",
            ),
            ActionData(type="CREATE", params={"path": "b.txt"}),
        ],
    )


def main() -> None:
    orchestrator, interactor = build_orchestrator()
    report = orchestrator.execute(plan=build_plan(), require_approval=False)

    print("\n=== OBSERVATION ===")
    print(f"run status: {report.run_summary.status.value}")
    print(f"action statuses: {[log.status.value for log in report.action_logs]}")
    print(f"skips announced through IUserInteractor: {len(interactor.skips)}")
    for action_type, reason in interactor.skips:
        print(f"  - {action_type}: {reason}")
    print("=== END ===")


if __name__ == "__main__":
    main()
