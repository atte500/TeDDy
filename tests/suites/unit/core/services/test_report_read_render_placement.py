"""Regression tests for report content render placement.

Contract under test: a successful READ action's content must render EXACTLY
ONCE in the generated execution report, in both session and non-session
(execute) modes:

- Full READ (no ``lines`` param): rendered under ``## Resource Contents``
  (non-session only) with the "Up-to-date contents" note.
- Line-scoped READ (``lines`` param): rendered inline inside its Action Log
  entry, with no ``## Resource Contents`` section and no note.
- Failed action with content: rendered under ``## Resource Contents``
  (non-session only).
- URL READ (any param alias): rendered like a full READ — its body renders under
  ``## Resource Contents`` in non-session mode and is suppressed in session mode
  (where the body reaches the agent through ``input.md``). A failed URL fetch
  reports FAILURE with the reason as a plain-string detail; that reason renders
  as the entry's **Details:** line, never as page content.
"""

from datetime import datetime, timezone

import pytest

from teddy_executor.core.domain.models import (
    ActionLog,
    ActionStatus,
    ExecutionReport,
    RunStatus,
    RunSummary,
)
from teddy_executor.core.services.markdown_report_formatter import (
    MarkdownReportFormatter,
)

SENTINEL = "REPORT-RENDER-PLACEMENT-SENTINEL"
CONTENT = f"line-before\n{SENTINEL}\nline-after"


def _build_report(action_logs: list[ActionLog], is_session: bool) -> ExecutionReport:
    return ExecutionReport(
        run_summary=RunSummary(
            status=RunStatus.SUCCESS,
            start_time=datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            end_time=datetime(2026, 1, 1, 12, 0, 1, tzinfo=timezone.utc),
        ),
        plan_title="Report Render Placement Regression",
        rationale="Locks the READ content render-placement contract.",
        user_request=None,
        is_session=is_session,
        metadata={},
        original_actions=[],
        action_logs=action_logs,
    )


def _format(action_logs: list[ActionLog], is_session: bool) -> str:
    return MarkdownReportFormatter().format(_build_report(action_logs, is_session))


def _line_scoped_read_log() -> ActionLog:
    return ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="READ",
        params={"File Path": "docs/spec.md", "lines": "1-3"},
        details={"content": CONTENT},
    )


def _full_read_log() -> ActionLog:
    return ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="READ",
        params={"File Path": "docs/spec.md"},
        details={"content": CONTENT},
    )


URL = "https://platform.claude.com/docs/en/build-with-claude/vision"
FAILURE_REASON = "the page yielded no extractable text"


def _url_read_log(content: str, target_key: str = "path") -> ActionLog:
    return ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="READ",
        params={target_key: URL},
        details={"content": content},
    )


def _failed_url_read_log(reason: str) -> ActionLog:
    return ActionLog(
        status=ActionStatus.FAILURE,
        action_type="READ",
        params={"path": URL},
        details=reason,
    )


def test_line_scoped_read_renders_exactly_once_in_execute_mode():
    output = _format([_line_scoped_read_log()], is_session=False)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" not in output


def test_line_scoped_read_renders_exactly_once_in_session_mode():
    output = _format([_line_scoped_read_log()], is_session=True)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" not in output


def test_full_read_renders_in_resource_contents_in_execute_mode():
    output = _format([_full_read_log()], is_session=False)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" in output
    assert "Up-to-date contents are provided under `Resource Contents`" in output


def test_full_read_renders_no_resource_contents_in_session_mode():
    output = _format([_full_read_log()], is_session=True)
    assert "## Resource Contents" not in output


def test_failed_action_with_content_renders_in_resource_contents():
    failed_log = ActionLog(
        status=ActionStatus.FAILURE,
        action_type="CREATE",
        params={"File Path": "docs/spec.md"},
        details={"error": "boom", "content": CONTENT},
    )
    output = _format([failed_log], is_session=False)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" in output


def test_line_scoped_read_renders_cap_hint_once():
    output = _format([_line_scoped_read_log()], is_session=False)
    assert output.count("Omit 'Lines' unless you need a specific range") == 1
    assert "up to 1000 lines" in output


def test_line_scoped_read_cap_hint_quotes_configured_cap():
    report = _build_report([_line_scoped_read_log()], is_session=False)
    output = MarkdownReportFormatter(read_max_lines=250).format(report)
    assert "up to 250 lines" in output


def test_full_read_renders_no_cap_hint():
    output = _format([_full_read_log()], is_session=False)
    assert "Omit 'Lines'" not in output


def test_failed_line_scoped_read_renders_no_cap_hint():
    failed_log = ActionLog(
        status=ActionStatus.FAILURE,
        action_type="READ",
        params={"File Path": "docs/spec.md", "lines": "1-3"},
        details={"error": "boom", "content": CONTENT},
    )
    output = _format([failed_log], is_session=False)
    assert "Omit 'Lines'" not in output


def test_url_read_success_renders_in_resource_contents_in_execute_mode():
    output = _format([_url_read_log(CONTENT)], is_session=False)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" in output
    assert "Up-to-date contents are provided under `Resource Contents`" in output
    assert "Fetched:" not in output
    assert "- **Status:** SUCCESS" in output


def test_url_read_success_renders_no_body_in_session_mode():
    output = _format([_url_read_log(CONTENT)], is_session=True)
    assert SENTINEL not in output
    assert "## Resource Contents" not in output
    # The note is intentional: the body lives in input.md's Resource Contents.
    assert "Up-to-date contents are provided under `Resource Contents`" in output
    assert "Fetched:" not in output
    assert "- **Status:** SUCCESS" in output


@pytest.mark.parametrize("target_key", ["Resource", "resource", "path", "File Path"])
def test_url_read_target_renders_under_every_param_alias_in_execute_mode(target_key):
    output = _format([_url_read_log(CONTENT, target_key)], is_session=False)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" in output


def test_failed_url_read_renders_reason_without_dumping_content_in_session_mode():
    output = _format([_failed_url_read_log(FAILURE_REASON)], is_session=True)
    assert f"- **Details:** `{FAILURE_REASON}`" in output
    assert "- **Status:** FAILURE" in output
    assert "## Resource Contents" not in output
    assert "Up-to-date contents" not in output


def test_failed_url_read_renders_reason_without_dumping_content_in_execute_mode():
    output = _format([_failed_url_read_log(FAILURE_REASON)], is_session=False)
    assert f"- **Details:** `{FAILURE_REASON}`" in output
    assert "- **Status:** FAILURE" in output
    assert "## Resource Contents" not in output
    assert "Up-to-date contents" not in output


def test_url_read_body_starting_with_legacy_error_sentinel_still_renders():
    """A body is content, whatever its opening characters happen to say.

    The removed fetch-error sentinel carried no meaning once a failed READ
    reported FAILURE with a string reason, so a successful page whose extracted
    text begins with those words must still render under Resource Contents.
    """
    body = f"Error: Failed to fetch URL\n{SENTINEL}\nbody"
    output = _format([_url_read_log(body)], is_session=False)
    assert output.count(SENTINEL) == 1
    assert "## Resource Contents" in output
