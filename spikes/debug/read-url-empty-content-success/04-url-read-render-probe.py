"""Probe how a READ action renders in report.md, per mode and per outcome.

Drives the real ``MarkdownReportFormatter`` with hand-built ``ActionLog``s so
the observed rendering is exact and network-free:

- URL READ, success: does the body dump, and does the "Up-to-date contents"
  note dangle in session mode where ``## Resource Contents`` is suppressed?
- URL READ, failure: is the ``Error: ...`` string hidden behind the note in
  session mode and dumped as page content in non-session mode?
- Local full READ: the unchanged contrast case.
"""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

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

URL = "https://platform.claude.com/docs/en/build-with-claude/vision"
BODY = "REAL-PAGE-BODY-SENTINEL"
ERROR = "Error: Failed to fetch URL (the page yielded no extractable text)"


def _report(logs: list[ActionLog], is_session: bool) -> ExecutionReport:
    return ExecutionReport(
        run_summary=RunSummary(
            status=RunStatus.SUCCESS,
            start_time=datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc),
            end_time=datetime(2026, 1, 1, 12, 0, 1, tzinfo=timezone.utc),
        ),
        plan_title="URL READ Render Probe",
        rationale="probe",
        user_request=None,
        is_session=is_session,
        metadata={},
        original_actions=[],
        action_logs=logs,
    )


def _url_success() -> ActionLog:
    return ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="READ",
        params={"path": URL},
        details={"content": BODY},
    )


def _url_failure() -> ActionLog:
    return ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="READ",
        params={"path": URL},
        details={"content": ERROR},
    )


def _local_full() -> ActionLog:
    return ActionLog(
        status=ActionStatus.SUCCESS,
        action_type="READ",
        params={"File Path": "docs/spec.md"},
        details={"content": BODY},
    )


def _report_case(label: str, is_session: bool, log: ActionLog) -> None:
    output = MarkdownReportFormatter().format(_report([log], is_session))
    print(f"===== {label} / is_session={is_session} =====")
    print(output)
    print(
        "--- body_present={} resource_section={} dangling_note={} error_line={}".format(
            BODY in output,
            "## Resource Contents" in output,
            "Up-to-date contents" in output,
            "- **Error:**" in output,
        )
    )
    print()


def main() -> int:
    for label, is_session in (("SESSION", True), ("NON-SESSION", False)):
        _report_case("URL SUCCESS", is_session, _url_success())
        _report_case("URL FAILURE", is_session, _url_failure())
        _report_case("LOCAL FULL READ", is_session, _local_full())
    return 0


if __name__ == "__main__":
    sys.exit(main())
