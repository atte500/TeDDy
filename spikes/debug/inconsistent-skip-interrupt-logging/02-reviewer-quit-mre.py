"""MRE 02: what the console shows when the plan reviewer is quit with `q`.

A reviewer double manually executes the first action (as the `x` binding does),
then returns ``None`` — exactly what ``ReviewerApp.action_cancel`` produces via
``self.exit(None)``. Everything downstream of the reviewer is production code.

Run: uv run python spikes/debug/inconsistent-skip-interrupt-logging/02-reviewer-quit-mre.py
"""

from __future__ import annotations

import logging
import sys

from teddy_executor.adapters.outbound.console_interactor_helpers import (
    print_skipped_action,
)
from teddy_executor.core.domain.models import (
    ActionData,
    ActionLog,
    ActionStatus,
    Plan,
)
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
    def __init__(self) -> None:
        self.skips: list[tuple[str, str]] = []

    def notify_skipped_action(self, action, reason):
        self.skips.append((action.type, reason))
        print_skipped_action(action, reason)


class UnusedHandler:
    def execute(self, **kwargs):
        raise AssertionError("Nothing dispatches on the reviewer-quit path.")


class UnusedActionFactory:
    def create_action(self, action_type, params=None, session_root=None):
        return UnusedHandler()


class ManualThenQuitReviewer:
    """Manually executes the first action, then quits the reviewer with `q`."""

    def review(self, plan, project_context=None):
        action = plan.actions[0]
        action.executed = True
        action.action_log = ActionLog(
            status=ActionStatus.SUCCESS,
            action_type=action.type,
            params=action.params,
            details="manually harvested log",
        )
        return None

    def review_action(self, action, total_actions, agent_name=None):
        raise AssertionError("review_action must not run on the reviewer-quit path.")


def build_orchestrator() -> tuple[ExecutionOrchestrator, RecordingInteractor]:
    interactor = RecordingInteractor()
    executor = ActionExecutor(
        action_dispatcher=ActionDispatcher(UnusedActionFactory()),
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
        plan_reviewer=ManualThenQuitReviewer(),
        interrupt_guard=None,
    )
    return ExecutionOrchestrator(ports), interactor


def build_plan() -> Plan:
    return Plan(
        title="Quit Narration",
        rationale="One action runs by hand, the reviewer is then quit.",
        actions=[
            ActionData(
                type="READ",
                params={"resource": "README.md"},
                description="The action run by hand",
            ),
            ActionData(
                type="CREATE",
                params={"path": "b.txt"},
                description="The action never reached",
            ),
        ],
    )


def main() -> None:
    orchestrator, interactor = build_orchestrator()
    report = orchestrator.execute(plan=build_plan(), require_approval=True)

    print("\n=== OBSERVATION ===")
    print(f"run status: {report.run_summary.status.value}")
    print(f"action statuses: {[log.status.value for log in report.action_logs]}")
    print(f"skips announced through IUserInteractor: {len(interactor.skips)}")
    for action_type, reason in interactor.skips:
        print(f"  - {action_type}: {reason}")
    print("manual action console lines: counted above the observation block")
    print("=== END ===")


if __name__ == "__main__":
    main()
