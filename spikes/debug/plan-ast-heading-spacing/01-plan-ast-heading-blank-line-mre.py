"""MRE: the '### Plan AST with Highlighted Failures' heading abuts the last
validation error line instead of starting its own block.

Renders the validation-failure report through the production formatter for each
reachable combination of the two validation fields, and reports the bytes
immediately preceding the AST heading for each.
"""

from __future__ import annotations

from datetime import datetime, timezone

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

HEADING = "### Plan AST with Highlighted Failures"

VALIDATION_ERRORS = [
    "Plan content is invalid. Expected a Level 3 Action Heading, but found EOF."
]

VALIDATION_AST = (
    f"{HEADING}\n"
    "```text\n"
    '[✗] [000] Heading (Level 1): "Test Plan"\n'
    "```\n"
)


def build_report(*, errors: bool, ast: bool) -> ExecutionReport:
    """Build the validation-failure report shape the replanner produces."""
    now = datetime.now(timezone.utc)
    return ExecutionReport(
        plan_title="Test Plan",
        run_summary=RunSummary(
            status=RunStatus.VALIDATION_FAILED, start_time=now, end_time=now
        ),
        action_logs=[
            ActionLog(
                status=ActionStatus.SUCCESS,
                action_type="CREATE",
                params={"path": "new.txt"},
            )
        ],
        validation_result=VALIDATION_ERRORS if errors else None,
        validation_ast=VALIDATION_AST if ast else None,
    )


def main() -> int:
    formatter = MarkdownReportFormatter()
    shapes = [
        ("validation_ast only", {"errors": False, "ast": True}),
        ("validation_result + validation_ast", {"errors": True, "ast": True}),
    ]
    failures = 0
    for label, kwargs in shapes:
        output = formatter.format(build_report(**kwargs))
        index = output.index(HEADING)
        preceding = output[max(0, index - 70) : index]
        starts_block = preceding.endswith("\n\n")
        print(f"[{'OK' if starts_block else 'BUG'}] {label}")
        print(f"        preceding bytes: {preceding!r}")
        if not starts_block:
            failures += 1
    print()
    print(f"{failures} of {len(shapes)} reachable shapes render the heading")
    print("without a preceding blank line.")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
