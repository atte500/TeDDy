from datetime import datetime

import pytest

from teddy_executor.core.domain.models import (
    ActionLog,
    ExecutionReport,
    RunSummary,
    ActionStatus,
    RunStatus,
)


def test_run_summary_creation():
    """Test that RunSummary can be created with valid enum status."""
    summary = RunSummary(
        status=RunStatus.SUCCESS,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )
    assert summary.status == RunStatus.SUCCESS
    assert summary.status == "SUCCESS"  # Should also be comparable to string


def test_action_log_creation():
    """Test that ActionLog can be created with valid enum status."""
    log = ActionLog(
        status=ActionStatus.SKIPPED,
        action_type="test_action",
        params={"a": 1},
        details="skipped",
    )
    assert log.status == ActionStatus.SKIPPED
    assert log.status == "SKIPPED"
    assert log.modified_fields == []


def test_execution_report_creation():
    """Test that a full ExecutionReport can be composed."""
    summary = RunSummary(
        status=RunStatus.FAILURE,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )
    log = ActionLog(
        status=ActionStatus.FAILURE, action_type="test", params={}, details="error"
    )
    report = ExecutionReport(
        run_summary=summary,
        action_logs=[log],
        is_session=True,
    )

    assert report.run_summary.status == RunStatus.FAILURE
    assert len(report.action_logs) == 1
    assert report.action_logs[0].status == ActionStatus.FAILURE
    assert report.is_session is True


def test_execution_report_defaults_to_non_session():
    """Test that is_session defaults to False."""
    summary = RunSummary(
        status=RunStatus.SUCCESS,
        start_time=datetime.now(),
        end_time=datetime.now(),
    )
    report = ExecutionReport(run_summary=summary)
    assert report.is_session is False


def _report_with_statuses(*statuses: ActionStatus) -> ExecutionReport:
    """Build a report carrying one action log per given status."""
    now = datetime.now()
    return ExecutionReport(
        run_summary=RunSummary(
            status=RunStatus.INTERRUPTED, start_time=now, end_time=now
        ),
        action_logs=[
            ActionLog(status=status, action_type="EXECUTE", params={})
            for status in statuses
        ],
    )


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (ActionStatus.SUCCESS, True),
        (ActionStatus.FAILURE, True),
        (ActionStatus.INTERRUPTED, True),
        (ActionStatus.SKIPPED, False),
        (ActionStatus.PENDING, False),
    ],
)
def test_has_executed_action_counts_only_execution_outcomes(
    status: ActionStatus, expected: bool
):
    """A success, failure, or killed child is execution; a skip or pending is not."""
    assert _report_with_statuses(status).has_executed_action is expected


def test_report_without_action_logs_has_executed_nothing():
    """A reviewer quit produces a report before dispatch, so its log list is empty."""
    assert _report_with_statuses().has_executed_action is False


@pytest.mark.parametrize(
    "statuses",
    [
        (ActionStatus.SKIPPED,),
        (ActionStatus.PENDING,),
        (ActionStatus.SKIPPED, ActionStatus.PENDING),
    ],
)
def test_report_with_only_unexecuted_logs_has_executed_nothing(statuses):
    """Any mix of skips and pendings records the absence of execution."""
    assert _report_with_statuses(*statuses).has_executed_action is False


@pytest.mark.parametrize(
    "executed",
    [ActionStatus.SUCCESS, ActionStatus.FAILURE, ActionStatus.INTERRUPTED],
)
def test_one_executed_log_among_unexecuted_ones_counts_as_execution(executed):
    """A single hand-run action keeps the report even when the rest were skipped."""
    report = _report_with_statuses(ActionStatus.SKIPPED, executed, ActionStatus.PENDING)
    assert report.has_executed_action is True
