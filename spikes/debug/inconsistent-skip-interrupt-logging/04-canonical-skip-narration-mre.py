"""MRE 04: the fixed skip renderer against the real execution path.

Identical wiring to MRE 01, except the skip renderer is imported from the
sandbox replica of ``cli_formatter``. A passing run proves that rendering every
skip through the canonical ``{TYPE}{ - description}`` + ``SKIPPED`` pair is
enough to unify deselection, halt-after-failure and interrupt-drain narration.

Run: uv run python spikes/debug/inconsistent-skip-interrupt-logging/04-canonical-skip-narration-mre.py
"""

from __future__ import annotations

import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from replica_cli_formatter import echo_skipped_action  # noqa: E402

from teddy_executor.core.domain.models import ActionData, Plan  # noqa: E402
from teddy_executor.core.domain.models.orchestrator_ports import (  # noqa: E402
    OrchestratorPorts,
)
from teddy_executor.core.services.action_dispatcher import ActionDispatcher  # noqa: E402
from teddy_executor.core.services.action_executor import ActionExecutor  # noqa: E402
from teddy_executor.core.services.edit_simulator import EditSimulator  # noqa: E402
from teddy_executor.core.services.execution_orchestrator import (  # noqa: E402
    ExecutionOrchestrator,
)
from teddy_executor.core.services.execution_report_assembler import (  # noqa: E402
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
    """Renders every skip through the replica's canonical narration."""

    def __init__(self) -> None:
        self.skips: list[tuple[str, str]] = []

    def notify_skipped_action(self, action, reason):
        self.skips.append((action.type, reason))
        echo_skipped_action(action, reason)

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
        title="Canonical Skip Narration",
        rationale="Three ways an action can fail to dispatch.",
        actions=[
            ActionData(
                type="CREATE",
                params={"path": "a.txt"},
                selected=False,
                description="The deselected file",
            ),
            ActionData(
                type="EXECUTE",
                params={"command": "false"},
                description="The one action that runs",
            ),
            ActionData(
                type="CREATE",
                params={"path": "b.txt"},
                description="The action halted by the failure",
            ),
        ],
    )


def main() -> None:
    orchestrator, interactor = build_orchestrator()
    report = orchestrator.execute(plan=build_plan(), require_approval=False)

    print("\n=== OBSERVATION ===")
    print(f"run status: {report.run_summary.status.value}")
    print(f"action statuses: {[log.status.value for log in report.action_logs]}")
    print("report details per action:")
    for log in report.action_logs:
        print(f"  - {log.action_type} [{log.status.value}]: {log.details!r}")
    print(f"skips announced through IUserInteractor: {len(interactor.skips)}")
    print("=== END ===")


if __name__ == "__main__":
    main()
