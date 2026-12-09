"""MRE: silence between waiting-indicator teardown and plan readiness.

``PlanningService._perform_generation_with_retry`` erases the waiting indicator
in a ``finally`` the instant the LLM call returns. The session path then still
parses the plan, may write it back, validates it, and validates it a SECOND
time inside the execution orchestrator -- all with no spinner. That is the
observed pause.

This probe times parse + both validation passes against real production
objects and scales the edited file to show why the pause is only "sometimes"
visible (it grows with file size and with repeated structural lines).

Run:
    uv run python spikes/debug/spinner-plan-gap/01-spinner-plan-gap-mre.py
"""

from __future__ import annotations

import re
import tempfile
import time
from pathlib import Path

from teddy_executor.adapters.outbound.local_file_system_adapter import (
    LocalFileSystemAdapter,
)
from teddy_executor.core.services.edit_simulator import EditSimulator
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser
from teddy_executor.core.services.plan_validator import PlanValidator
from teddy_executor.core.services.validation_rules.edit import EditActionValidator

FENCE = "~" * 4


class _StubConfig:
    """IConfigService stand-in: every key resolves to the caller's default."""

    def get_setting(self, key, default=None):
        return default


def build_source(block_count: int) -> list[str]:
    """Return the source file as physical lines; each block is 4 lines + blank."""
    rows: list[str] = []
    for i in range(block_count):
        rows.append(f"def handler_{i}(value):")
        rows.append(f"    # process item {i}")
        rows.append(f"    result = value + {i}")
        rows.append("    return result")
        rows.append("")
    return rows


def make_edit(target: str, find_body: str, replace_body: str, i: int) -> str:
    return (
        "### `EDIT`\n"
        f"- **File Path:** `{target}`\n"
        f"- **Description:** edit {i}\n\n"
        "#### `FIND:`\n"
        f"{FENCE}\n{find_body}\n{FENCE}\n"
        "#### `REPLACE:`\n"
        f"{FENCE}\n{replace_body}\n{FENCE}\n\n"
    )


def build_plan(edits: list[str]) -> str:
    header = (
        "# Test Plan\n"
        "- **Agent:** Debugger\n"
        "- **Status:** Unresolved\n\n"
        "## Rationale\n"
        + FENCE
        + "\n"
        "Synthetic plan for the spinner-gap timing MRE.\n"
        + FENCE
        + "\n\n"
        "## Action Plan\n\n"
    )
    return header + "".join(edits)


def measure(parser, validator, fs, workdir, block_count, edit_count, fuzzy):
    """Time parse, the session validation pass, and the redundant second pass."""
    rows = build_source(block_count)
    fs.write_file("bigfile.py", "\n".join(rows) + "\n")

    edits = []
    for k in range(edit_count):
        block = block_count - 1 - k
        start = block * 5
        find_lines = rows[start : start + 4]
        if fuzzy:
            find_lines = list(find_lines)
            find_lines[2] = re.sub(r"\d+", "999999", find_lines[2])
        replace_lines = list(find_lines)
        replace_lines[3] = replace_lines[3] + "  # edited"
        edits.append(
            make_edit("bigfile.py", "\n".join(find_lines), "\n".join(replace_lines), k)
        )

    plan_content = build_plan(edits)
    session_dir = workdir / ".teddy" / "sessions" / "20260101_000000-mre" / "01"
    session_dir.mkdir(parents=True, exist_ok=True)
    plan_path = session_dir / "plan.md"
    plan_path.write_text(plan_content, encoding="utf-8", newline="")

    best = None
    for _ in range(3):
        t0 = time.perf_counter()
        plan = parser.parse(plan_content, plan_path=str(plan_path))
        t1 = time.perf_counter()
        errors1 = validator.validate(
            plan, context_paths={"Session": [], "Turn": ["bigfile.py"]}
        )
        t2 = time.perf_counter()
        validator.validate(plan)
        t3 = time.perf_counter()
        sample = (t1 - t0, t2 - t1, t3 - t2, len(plan.actions), len(errors1))
        if best is None or sum(sample[:3]) < sum(best[:3]):
            best = sample
    return best


def main() -> int:
    print("parse + double-validation cost AFTER the waiting indicator is torn down\n")
    header = (
        f"{'file_lines':>10} {'edits':>5} {'parse_ms':>9} {'val1_ms':>8} "
        f"{'val2_ms':>8} {'total_ms':>9} {'actions':>7} {'val1err':>7}"
    )
    print(header)
    print("-" * len(header))

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        fs = LocalFileSystemAdapter(EditSimulator(), root_dir=str(workdir))
        config = _StubConfig()
        validator = PlanValidator(fs, validators=[EditActionValidator(fs, config)])
        parser = MarkdownPlanParser()

        scenarios = [
            (20, 1, False),
            (100, 1, False),
            (600, 1, False),
            (600, 5, False),
            (600, 1, True),
        ]
        for block_count, edit_count, fuzzy in scenarios:
            try:
                best = measure(
                    parser, validator, fs, workdir, block_count, edit_count, fuzzy
                )
            except Exception as exc:  # surface an invalid probe plan clearly
                print(f"{block_count * 5:>10} {edit_count:>5}  ERROR: {exc}")
                continue
            parse_s, val1_s, val2_s, actions, errs = best
            total_s = parse_s + val1_s + val2_s
            mark = " *" if fuzzy else ""
            print(
                f"{block_count * 5:>10} {edit_count:>5} {parse_s * 1000:>9.2f} "
                f"{val1_s * 1000:>8.2f} {val2_s * 1000:>8.2f} {total_s * 1000:>9.2f} "
                f"{actions:>7} {errs:>7}{mark}"
            )

    print("\n* fuzzy FIND (no verbatim window): exercises the ambiguity path,")
    print("  which runs a SECOND full search to build its diagnostic.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
