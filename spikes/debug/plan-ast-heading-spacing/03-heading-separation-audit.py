"""Audit: a section heading rendered outside a fence must start its own block.

The report template composes every section from conditionally rendered blocks
whose `-%}` whitespace control strips the gap between them, so a section whose
body begins with its own heading can glue onto whatever rendered before it.
This renders maximally populated report shapes and lists every heading line
whose predecessor is not blank, so the reach of the defect class is measured
rather than reasoned about from Jinja whitespace semantics.
"""

from __future__ import annotations

import inspect
import re
from datetime import datetime, timezone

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

HEADING_PATTERN = re.compile(r"^ {0,3}#{1,6} ")
FENCE_MARKER = "```"

VALIDATION_AST = (
    "### Plan AST with Highlighted Failures\n"
    "```text\n"
    '[✗] [000] Heading (Level 1): "Test Plan"\n'
    "```\n"
)


def _build_report(**candidate) -> ExecutionReport:
    """Build a report, keeping only the fields this domain model declares.

    The probe is written before every optional field is known, so the model's
    own signature decides what is applicable and anything dropped is printed.
    """
    accepted = set(inspect.signature(ExecutionReport.__init__).parameters)
    dropped = sorted(set(candidate) - accepted)
    if dropped:
        print(f"  (unsupported fields dropped: {', '.join(dropped)})")
    return ExecutionReport(**{k: v for k, v in candidate.items() if k in accepted})


def _summary() -> RunSummary:
    now = datetime.now(timezone.utc)
    return RunSummary(
        status=RunStatus.VALIDATION_FAILED, start_time=now, end_time=now
    )


def _action_logs() -> list[ActionLog]:
    """Every log shape that renders its own section or block."""
    search_results: WebSearchResults = {
        "query_results": [
            {
                "query": "q",
                "results": [{"title": "T", "href": "H", "description": "B"}],
            }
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


def _shapes() -> list[tuple[str, ExecutionReport]]:
    return [
        (
            "validation sections",
            _build_report(
                plan_title="Test Plan",
                run_summary=_summary(),
                action_logs=_action_logs(),
                validation_result=["E1"],
                validation_ast=VALIDATION_AST,
            ),
        ),
        (
            "resource contents and failed resources",
            _build_report(
                plan_title="Test Plan",
                run_summary=_summary(),
                action_logs=_action_logs(),
                failed_resources={"broken.py": "print(1)\n"},
            ),
        ),
        (
            "user reply and user request",
            _build_report(
                plan_title="Test Plan",
                run_summary=_summary(),
                action_logs=[
                    ActionLog(
                        status=ActionStatus.SUCCESS,
                        action_type="MESSAGE",
                        params={},
                        details={"content": "done"},
                    )
                ],
                user_request="please review",
            ),
        ),
    ]


def _glued_headings(rendered: str) -> list[tuple[int, str, str, bool]]:
    """Return (line number, predecessor, heading, predecessor is a heading).

    A heading directly under another heading is legitimate grouping: an H2
    section opening with its H3 children reads as one unit, exactly as
    `## Action Log` groups its `### \\`TYPE\\`` rows. The reported defect is the
    narrower, stronger case of a heading abutting *body content*, so the two
    kinds are reported separately instead of collapsed into one count.
    """
    lines = rendered.split("\n")
    in_fence = False
    violations: list[tuple[int, str, str, bool]] = []

    for index, line in enumerate(lines):
        if line.strip().startswith(FENCE_MARKER):
            in_fence = not in_fence
            continue
        if in_fence or index == 0 or not HEADING_PATTERN.match(line):
            continue
        predecessor = lines[index - 1]
        if predecessor.strip():
            violations.append(
                (index, predecessor, line, bool(HEADING_PATTERN.match(predecessor)))
            )

    return violations


def main() -> int:
    formatter = MarkdownReportFormatter()
    abutting_body = 0
    nested = 0

    for label, report in _shapes():
        print(f"=== {label} ===")
        findings = _glued_headings(formatter.format(report))
        if not findings:
            print("  OK: every heading starts its own block")
        for line_no, predecessor, heading, predecessor_is_heading in findings:
            kind = "NESTED HEADING" if predecessor_is_heading else "ABUTS BODY"
            if predecessor_is_heading:
                nested += 1
            else:
                abutting_body += 1
            print(f"  {kind} at line {line_no}:")
            print(f"    before: {predecessor!r}")
            print(f"    heading: {heading!r}")
        print()

    print(f"{abutting_body} heading(s) abut body content.")
    print(f"{nested} heading(s) sit directly under another heading.")
    print()
    if abutting_body:
        print("VERDICT: the body-content invariant is still violated")
        return 1
    print("VERDICT: every heading that follows body content starts its own block")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
