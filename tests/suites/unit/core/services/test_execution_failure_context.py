"""Regression test for Bug 19: Execution failure context auto-add.

When an EDIT action fails at runtime (e.g., FIND block mismatch),
the action_logs entry has FAILURE status. The fix ensures that
_apply_execution_effects still adds the file path to the context set.
"""

import pytest
from unittest.mock import create_autospec
from teddy_executor.core.domain.models.execution_report import (
    ExecutionReport,
    RunSummary,
    RunStatus,
    ActionStatus,
    ActionLog,
)
from teddy_executor.core.domain.models.plan import ActionType
from teddy_executor.core.services.session_service import SessionService
from datetime import datetime


@pytest.fixture
def session_service():
    from teddy_executor.core.ports.outbound.config_service import IConfigService
    from teddy_executor.core.ports.outbound.file_system_manager import (
        IFileSystemManager,
    )
    from teddy_executor.core.ports.outbound.session_repository import ISessionRepository
    from teddy_executor.core.ports.outbound.time_service import ITimeService
    from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
    from teddy_executor.core.ports.inbound.init import IInitUseCase

    fs = create_autospec(IFileSystemManager)
    repo = create_autospec(ISessionRepository)
    time_svc = create_autospec(ITimeService)
    prompt_mgr = create_autospec(IPromptManager)
    init_svc = create_autospec(IInitUseCase)
    config_svc = create_autospec(IConfigService)
    repo.is_valid_path.return_value = True
    return SessionService(
        file_system_manager=fs,
        repository=repo,
        time_service=time_svc,
        prompt_manager=prompt_mgr,
        init_service=init_svc,
        config_service=config_svc,
    )


def make_report_with_action_logs(action_logs, original_actions=None):
    summary = RunSummary(
        status=RunStatus.FAILURE, start_time=datetime.now(), end_time=datetime.now()
    )
    return ExecutionReport(
        run_summary=summary,
        plan_title="Test Bug 19",
        action_logs=action_logs,
        original_actions=original_actions or [],
    )


class TestBug19ExecutionFailureContext:
    """Regression tests for Bug 19: file path auto-add on execution failure."""

    def test_path_added_when_edit_fails_at_runtime(self, session_service):
        """Execution failure with FAILURE status should still add the file path."""
        action_logs = [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type=ActionType.EDIT.value,
                params={"path": "src/some_file.py"},
                details="FIND block mismatch at runtime",
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "src/some_file.py" in paths, (
            "FAILURE-status EDIT should add its file path to context"
        )

    def test_path_not_added_when_create_fails_at_runtime(self, session_service):
        """Execution failure for CREATE should NOT add the file path (per current spec)."""
        action_logs = [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type=ActionType.CREATE.value,
                params={"path": "src/new_file.py"},
                details="Write permission denied",
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "src/new_file.py" not in paths

    def test_path_not_added_for_skipped_actions(self, session_service):
        """SKIPPED actions should NOT add their file paths."""
        action_logs = [
            ActionLog(
                status=ActionStatus.SKIPPED,
                action_type=ActionType.EDIT.value,
                params={"path": "src/skipped_file.py"},
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "src/skipped_file.py" not in paths

    def test_path_not_added_for_pending_actions(self, session_service):
        """PENDING actions should NOT add their file paths."""
        action_logs = [
            ActionLog(
                status=ActionStatus.PENDING,
                action_type=ActionType.EDIT.value,
                params={"path": "src/pending_file.py"},
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "src/pending_file.py" not in paths

    def test_path_added_for_success_actions(self, session_service):
        """Baseline: SUCCESS actions should continue to add their file paths."""
        action_logs = [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type=ActionType.EDIT.value,
                params={"path": "src/success_file.py"},
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "src/success_file.py" in paths

    def test_path_added_when_read_fails_at_runtime(self, session_service):
        """A failed READ contributes its resource so the next payload states why.

        The reason reaches the next turn only if the resource stays in context;
        dropping it would lose the ``--- FETCH FAILED: ---`` marker.
        """
        action_logs = [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type=ActionType.READ.value,
                params={"resource": "https://example.com/unreachable"},
                details="the server returned 503",
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "https://example.com/unreachable" in paths, (
            "a failed READ must add its resource so the reason reaches the next payload"
        )

    def test_path_not_added_for_failed_local_read(self, session_service):
        """A failed local read admits nothing; its reason already lives in the report.

        Re-admitting a path that could not be read as text would only fail again
        at assembly, so context stays clean of it.
        """
        action_logs = [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type=ActionType.READ.value,
                params={"resource": "docs/corrupt.pdf"},
                details="the PDF could not be parsed",
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "docs/corrupt.pdf" not in paths

    def test_path_not_added_for_failed_line_scoped_url_read(self, session_service):
        """A line-scoped read names a partial view, so even a failed URL admits nothing.

        Without the line-range guard a failed URL READ would be admitted like a
        whole-resource failure; the guard keeps the partial view out of context.
        """
        action_logs = [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type=ActionType.READ.value,
                params={"resource": "https://example.com/page", "lines": "1-3"},
                details="the server returned 503",
            ),
        ]
        report = make_report_with_action_logs(action_logs)
        paths = set()
        session_service._apply_execution_effects(paths, report)
        assert "https://example.com/page" not in paths
