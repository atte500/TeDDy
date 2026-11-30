"""MRE 03: what the console shows when a yolo run is interrupted mid-batch.

A guard double sets its drain flag while the first action is in flight, which
is exactly what the production guard does when SIGINT lands during dispatch.
Everything else is production code.

Run: uv run python spikes/debug/inconsistent-skip-interrupt-logging/03-yolo-interrupt-drain-mre.py
"""

from __future__ import annotations

import logging
import sys
import threading
from contextlib import contextmanager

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


class FakeInterruptGuard:
    """Sets the drain flag the way a mid-dispatch SIGINT does."""

    def __init__(self) -> None:
        self.interrupted = threading.Event()

    @contextmanager
    def enter_executing(self):
        yield self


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


class InterruptingHandler:
    """Raises the drain flag mid-dispatch, then succeeds."""

    def __init__(self, guard: FakeInterruptGuard) -> None:
        self._guard = guard

    def execute(self, **kwargs):
        self._guard.interrupted.set()
        return {"stdout": "first action output", "stderr": "", "return_code": 0}


class InterruptingActionFactory:
    def __init__(self, guard: FakeInterruptGuard) -> None:
        self._guard = guard

    def create_action(self, action_type, params=None, session_root=None):
        return InterruptingHandler(self._guard)


def build_plan() -> Plan:
    return Plan(
        title="Yolo Drain",
        rationale="The first action is in flight when the interrupt lands.",
        actions=[
            ActionData(
                type="EXECUTE",
                params={"command": "echo first"},
                description="First action",
            ),
            ActionData(
                type="EXECUTE",
                params={"command": "echo second"},
                description="Second action",
            ),
        ],
    )


def main() -> None:
    guard = FakeInterruptGuard()
    interactor = RecordingInteractor()
    executor = ActionExecutor(
        action_dispatcher=ActionDispatcher(InterruptingActionFactory(guard)),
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
        interrupt_guard=guard,
    )
    report = ExecutionOrchestrator(ports).execute(
        plan=build_plan(), require_approval=False
    )

    print("\n=== OBSERVATION ===")
    print(f"run status: {report.run_summary.status.value}")
    print(f"action statuses: {[log.status.value for log in report.action_logs]}")
    print(f"skips announced through IUserInteractor: {len(interactor.skips)}")
    for action_type, reason in interactor.skips:
        print(f"  - {action_type}: {reason}")
    print("=== END ===")


if __name__ == "__main__":
    main()
