import re
from datetime import datetime, timezone

import pytest

from teddy_executor.core.domain.models import WebSearchResults
from teddy_executor.core.domain.models.execution_report import (
    ActionLog,
    ActionStatus,
    ExecutionReport,
    RunStatus,
    RunSummary,
)
from teddy_executor.core.services.markdown_report_formatter import (
    MarkdownReportFormatter,
)
from tests.harness.observers.report_parser import ReportParser

RESEARCH_HINT = "*Hint: Use READ on a result URL to fetch the page contents.*"

VALIDATION_AST = (
    "### Plan AST with Highlighted Failures\n"
    "```text\n"
    '[✗] [000] Heading (Level 1): "Test Plan"\n'
    "```\n"
)

HEADING_PATTERN = re.compile(r"^ {0,3}#{1,6} ")
FENCE_MARKER = "```"


def _get_report(action_logs=None, status=RunStatus.SUCCESS, **overrides):
    """Build a report with the shared run summary.

    ``overrides`` forwards any other ``ExecutionReport`` field, so a test states
    only the section it exercises instead of the builder tracking every field
    the domain model gains as new report sections acquire coverage.
    """
    return ExecutionReport(
        plan_title="Test Plan",
        run_summary=RunSummary(
            status=status,
            start_time=datetime.now(timezone.utc),
            end_time=datetime.now(timezone.utc),
        ),
        action_logs=action_logs or [],
        **overrides,
    )


def test_formats_read_action_with_resource_contents():
    """Verify READ action with Resource Contents section."""
    formatter = MarkdownReportFormatter()
    content = "Hello from the file!"
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="read",
                params={"Resource": "test.txt"},
                details={"content": content},
            )
        ]
    )

    parser = ReportParser(formatter.format(report))

    assert parser.extract_resource_contents()["test.txt"] == content
    assert parser.action_logs[0].params["File Path"] == "test.txt"


def test_formats_failed_edit_action_with_file_content():
    """Verify failed EDIT action includes original file content in Resource Contents."""
    formatter = MarkdownReportFormatter()
    content = "Original content."
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type="edit",
                params={"path": "config.txt"},
                details={"content": content},
            )
        ]
    )

    parser = ReportParser(formatter.format(report))

    assert parser.action_logs[0].status == "FAILURE"
    assert parser.extract_resource_contents()["config.txt"] == content


def test_formats_action_status_inline():
    """Verify status is rendered in the action block."""
    formatter = MarkdownReportFormatter()
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="CREATE",
                params={"path": "new.txt"},
            )
        ]
    )

    parser = ReportParser(formatter.format(report))

    assert parser.action_logs[0].status == "SUCCESS"


def test_formats_multiline_execute_command_correctly():
    """Verify multiline command rendering for a reviewer-modified EXECUTE."""
    formatter = MarkdownReportFormatter()
    cmd = "git add .\ngit commit"
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="EXECUTE",
                params={"command": cmd, "expected_outcome": "OK"},
                modified_fields=["command"],
            )
        ]
    )

    output = formatter.format(report)

    assert f"- **Command:**\n```shell\n{cmd}\n```" in output


def test_unmodified_successful_execute_omits_command_block():
    """A successful EXECUTE whose command matches the plan omits the command block."""
    formatter = MarkdownReportFormatter()
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="EXECUTE",
                params={"command": "echo hi", "expected_outcome": "prints hi"},
            )
        ]
    )

    output = formatter.format(report)

    assert "- **Command:**" not in output
    assert "- **Expected Outcome:** prints hi" in output


def test_modified_execute_renders_inline_command_block():
    """A reviewer-edited command stays visible so the deviation remains auditable."""
    formatter = MarkdownReportFormatter()
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="EXECUTE",
                params={"command": "echo hi"},
                modified_fields=["command"],
            )
        ]
    )

    output = formatter.format(report)

    assert "- **Command:** `echo hi`" in output


def test_failed_execute_renders_inline_command_block():
    """A failed EXECUTE keeps the executed command for diagnosis."""
    formatter = MarkdownReportFormatter()
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type="EXECUTE",
                params={"command": "exit 1"},
                details={"return_code": 1},
            )
        ]
    )

    output = formatter.format(report)

    assert "- **Command:** `exit 1`" in output


def test_failed_multiline_execute_renders_fenced_command_block():
    """A failed multiline command keeps the fenced form."""
    formatter = MarkdownReportFormatter()
    cmd = "git add .\ngit commit"
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type="EXECUTE",
                params={"command": cmd},
                details={"return_code": 1},
            )
        ]
    )

    output = formatter.format(report)

    assert f"- **Command:**\n```shell\n{cmd}\n```" in output


def test_failed_execute_without_command_renders_no_command_block():
    """A missing command parameter never renders a command block, even on failure."""
    formatter = MarkdownReportFormatter()
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type="EXECUTE",
                params={"expected_outcome": "nothing to run"},
            )
        ]
    )

    output = formatter.format(report)

    assert "- **Command:**" not in output


def test_formats_failed_execute_action_details():
    """Verify failed EXECUTE details (stdout/stderr/rc)."""
    formatter = MarkdownReportFormatter()
    details = {"stdout": "out", "stderr": "err", "return_code": 42}
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.FAILURE,
                action_type="execute",
                params={"command": "bad"},
                details=details,
            )
        ]
    )

    parser = ReportParser(formatter.format(report))

    assert parser.action_logs[0].details["stdout"] == "out"
    assert parser.action_logs[0].details["stderr"] == "err"
    expected_code = 42
    assert parser.action_logs[0].details["return_code"] == expected_code


def test_formats_research_action_with_results():
    """Verify RESEARCH action result rendering with the refined layout."""
    formatter = MarkdownReportFormatter()
    results: WebSearchResults = {
        "query_results": [
            {"query": "q", "results": [{"title": "T", "href": "H", "description": "B"}]}
        ]
    }
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="RESEARCH",
                params={"Description": "Res"},
                details=results,
            )
        ]
    )

    output = formatter.format(report)

    assert '#### SERP for "q"' in output
    assert "1. `H`" in output
    assert "   - **Title:** T" in output
    assert "   - **Description:** B" in output


def test_formats_validation_failed_report():
    """Verify VALIDATION_FAILED report includes errors."""
    formatter = MarkdownReportFormatter()
    errors = ["E1", "E2"]
    report = _get_report(status=RunStatus.VALIDATION_FAILED, validation_result=errors)

    output = formatter.format(report)

    assert "## Validation Errors" in output
    assert "E1" in output
    assert "E2" in output


@pytest.mark.parametrize(
    ("validation_result", "validation_ast"),
    [
        pytest.param(["E1", "E2"], None, id="errors-only"),
        pytest.param(None, VALIDATION_AST, id="ast-only"),
        pytest.param(["E1", "E2"], VALIDATION_AST, id="errors-and-ast"),
    ],
)
def test_validation_sections_start_their_own_block(validation_result, validation_ast):
    """Every validation section ends in its own block.

    `errors-and-ast` is the shape production always builds
    (`SessionReplanner.build_failure_report` sets both fields), and it is the
    shape where the `## Validation Errors:` loop's `{% endif -%}` stripped the
    blank line before the AST heading, gluing `### Plan AST with Highlighted
    Failures` onto the last error line.
    """
    formatter = MarkdownReportFormatter()
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="CREATE",
                params={"path": "new.txt"},
            )
        ],
        status=RunStatus.VALIDATION_FAILED,
        validation_result=validation_result,
        validation_ast=validation_ast,
    )

    output = formatter.format(report)

    assert "\n\n## Action Log\n" in output
    if validation_ast:
        heading = "### Plan AST with Highlighted Failures"
        index = output.index(heading)
        assert output[index - 2 : index] == "\n\n"


def test_research_query_without_results_renders_no_results_note():
    """An empty query renders the no-results note and suppresses the hint."""
    formatter = MarkdownReportFormatter()
    results = {"query_results": [{"query": "empty", "results": []}]}
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="RESEARCH",
                params={"Description": "Res"},
                details=results,
            )
        ]
    )

    output = formatter.format(report)

    assert '#### SERP for "empty"' in output
    assert "*(No results returned.)*" in output
    assert RESEARCH_HINT not in output


def test_research_query_missing_results_key_renders_no_results_note():
    """A query entry without a results key renders the no-results note."""
    formatter = MarkdownReportFormatter()
    results = {"query_results": [{"query": "missing"}]}
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="RESEARCH",
                params={"Description": "Res"},
                details=results,
            )
        ]
    )

    output = formatter.format(report)

    assert '#### SERP for "missing"' in output
    assert "*(No results returned.)*" in output


def test_research_partial_results_render_hint_when_any_query_has_results():
    """A result in any query keeps the hint visible even if another query is empty."""
    formatter = MarkdownReportFormatter()
    results = {
        "query_results": [
            {"query": "a", "results": []},
            {
                "query": "b",
                "results": [{"title": "T", "href": "H", "description": "B"}],
            },
        ]
    }
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="RESEARCH",
                params={"Description": "Res"},
                details=results,
            )
        ]
    )

    output = formatter.format(report)

    assert "*(No results returned.)*" in output
    assert RESEARCH_HINT in output


def test_research_empty_title_and_description_bullets_are_omitted():
    """A result with empty title and description keeps only its link."""
    formatter = MarkdownReportFormatter()
    results = {
        "query_results": [
            {
                "query": "q",
                "results": [{"title": "", "href": "H", "description": ""}],
            }
        ]
    }
    report = _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="RESEARCH",
                params={"Description": "Res"},
                details=results,
            )
        ]
    )

    output = formatter.format(report)

    assert "1. `H`" in output
    assert "- **Title:**" not in output
    assert "- **Description:**" not in output
    assert RESEARCH_HINT in output


def _populated_action_logs():
    """Every log shape that renders a section or block of its own."""
    search_results: WebSearchResults = {
        "query_results": [
            {"query": "q", "results": [{"title": "T", "href": "H", "description": "B"}]}
        ]
    }
    return [
        ActionLog(
            status=ActionStatus.SUCCESS,
            action_type="READ",
            params={"Resource": "notes.txt"},
            details={"content": "hello"},
        ),
        ActionLog(
            status=ActionStatus.SUCCESS,
            action_type="READ",
            params={"Resource": "big.txt", "Lines": "1-2"},
            details={"content": "line1\nline2\n"},
        ),
        ActionLog(
            status=ActionStatus.FAILURE,
            action_type="EXECUTE",
            params={"command": "exit 1"},
            details={"return_code": 1, "stdout": "out", "stderr": "err"},
        ),
        ActionLog(
            status=ActionStatus.SUCCESS,
            action_type="RESEARCH",
            params={"Description": "Res"},
            details=search_results,
        ),
    ]


def _report_with_validation_sections():
    return _get_report(
        _populated_action_logs(),
        status=RunStatus.VALIDATION_FAILED,
        validation_result=["E1"],
        validation_ast=VALIDATION_AST,
    )


def _report_with_resource_contents():
    return _get_report(
        _populated_action_logs(),
        failed_resources={"broken.py": "print(1)\n"},
    )


def _report_with_user_reply():
    return _get_report(
        [
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="MESSAGE",
                params={},
                details={"content": "done"},
            )
        ],
        user_request="please review",
    )


def _headings_abutting_body(rendered):
    """Heading lines whose predecessor is body content rather than a blank line.

    A heading directly under another heading is legitimate grouping — an H2
    section opening with its H3 children reads as one unit, exactly as
    `## Action Log` groups its action-type rows. Only a body-content
    predecessor is a violation: the heading cannot open its own block there.
    Lines inside a fence are content, never headings.
    """
    lines = rendered.split("\n")
    in_fence = False
    violations = []

    for index, line in enumerate(lines):
        if line.strip().startswith(FENCE_MARKER):
            in_fence = not in_fence
            continue
        if in_fence or index == 0 or not HEADING_PATTERN.match(line):
            continue
        predecessor = lines[index - 1]
        if predecessor.strip() and not HEADING_PATTERN.match(predecessor):
            violations.append(line)

    return violations


@pytest.mark.parametrize(
    "report_factory",
    [
        pytest.param(_report_with_validation_sections, id="validation-sections"),
        pytest.param(_report_with_resource_contents, id="resource-contents"),
        pytest.param(_report_with_user_reply, id="user-reply-and-request"),
    ],
)
def test_headings_never_abut_body_content(report_factory):
    """A heading that follows body content must start its own block.

    The template composes sections from conditional blocks whose `-%}` control
    strips the gap between them, so a section whose body begins with its own
    heading can glue onto whatever rendered before it — the failure that glued
    `### Plan AST with Highlighted Failures` onto the last validation error
    line. Stating the invariant over populated sections guards the class
    instead of one seam, so a section added later fails here rather than
    shipping glued.
    """
    output = MarkdownReportFormatter().format(report_factory())

    assert _headings_abutting_body(output) == []
