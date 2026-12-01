"""MRE + replica proof: the '### Plan AST with Highlighted Failures' heading
abuts the last validation error line instead of starting its own block.

Every reachable validation-failure shape is rendered twice through the
production formatter: once with the shipped template, and once with the sandbox
replica that carries the proposed separator. The replica is compiled with the
formatter's own Jinja environment and passes through the formatter's own
post-render sanitizer, so the template bytes are the only variable.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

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
REPLICA_TEMPLATE = Path(__file__).with_name("replica_execution_report.md.j2")

VALIDATION_ERRORS = [
    "Plan content is invalid. Expected a Level 3 Action Heading, but found EOF."
]
VALIDATION_AST = (
    f"{HEADING}\n"
    "```text\n"
    '[✗] [000] Heading (Level 1): "Test Plan"\n'
    "```\n"
)

SHAPES: list[tuple[str, dict[str, bool]]] = [
    ("validation_result only", {"errors": True, "ast": False}),
    ("validation_ast only", {"errors": False, "ast": True}),
    ("validation_result + validation_ast", {"errors": True, "ast": True}),
]


def build_report(*, errors: bool, ast: bool) -> ExecutionReport:
    """Build the validation-failure report shape production produces."""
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


def render_production(report: ExecutionReport) -> str:
    """Render with the shipped template through the shipped pipeline."""
    return MarkdownReportFormatter().format(report)


def render_replica(report: ExecutionReport) -> str:
    """Render with the replica template through the shipped pipeline.

    The replica source is compiled with the formatter's own Jinja environment
    (same trim/lstrip flags, same filters) and the result runs through the
    formatter's own sanitizer, so only the template bytes differ.
    """
    formatter = MarkdownReportFormatter()
    formatter.template = formatter.env.from_string(
        REPLICA_TEMPLATE.read_text(encoding="utf-8")
    )
    return formatter.format(report)


def heading_starts_block(output: str) -> bool | None:
    """Whether a blank line precedes the heading; None when it is absent."""
    if HEADING not in output:
        return None
    index = output.index(HEADING)
    return output[max(0, index - 2) : index] == "\n\n"


def describe(starts_block: bool | None) -> str:
    if starts_block is None:
        return "absent"
    return "blank line" if starts_block else "glued"


def main() -> int:
    failures = 0
    production_glued: list[str] = []

    print(f"{'shape':<36} {'production':<12} {'replica':<12} identical")
    for label, kwargs in SHAPES:
        report = build_report(**kwargs)
        production = render_production(report)
        replica = render_replica(report)

        production_state = heading_starts_block(production)
        replica_state = heading_starts_block(replica)
        identical = production == replica

        print(
            f"{label:<36} {describe(production_state):<12} "
            f"{describe(replica_state):<12} {identical}"
        )

        if production_state is False:
            production_glued.append(label)
        if production_state and not replica_state:
            failures += 1
            print("  ! replica regressed a shape production renders correctly")
        if production_state is False and replica_state is not True:
            failures += 1
            print("  ! replica did not fix the glued heading")
        if production_state is not False and not identical:
            failures += 1
            print("  ! replica changed a shape the fix must not touch")
        if "\n\n## Action Log\n" not in replica:
            failures += 1
            print("  ! replica lost the blank line before '## Action Log'")

    if not production_glued:
        failures += 1
        print("\n! production no longer reproduces the glued heading")

    both = build_report(errors=True, ast=True)
    print("\npreceding bytes, validation_result + validation_ast:")
    for name, renderer in (
        ("production", render_production),
        ("replica   ", render_replica),
    ):
        rendered = renderer(both)
        index = rendered.index(HEADING)
        print(f"  {name}: {rendered[max(0, index - 60) : index]!r}")

    print()
    if failures:
        print(f"VERDICT: FAILED ({failures} unexpected observations)")
        return 1
    print(
        "VERDICT: PASSED - the replica fixes "
        f"{len(production_glued)} glued shape(s) and leaves every other shape "
        "byte-identical."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
