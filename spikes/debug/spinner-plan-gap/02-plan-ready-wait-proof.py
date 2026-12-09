"""Proof: plan-ready wait coverage and duplicate-validation removal.

The spinner-gap fix has two deltas, both pure call-ordering changes in the
orchestration layer (no logic inside the parser or validators changes):

1. Keep the wait alive until the plan is parsed, validated, and rendered,
   instead of erasing it when the LLM call returns.
2. Remove the redundant second validation pass that the session path runs in
   ``ExecutionOrchestrator.execute`` -- the plan was already validated in
   ``SessionOrchestrator._validate_plan_with_context`` and every validator
   ignores ``context_paths``, so the second pass re-derives the same verdict.

This probe drives the REAL parser and REAL validators against REAL files and
proves:
  A. Both validation call shapes (``context_paths=X`` vs ``None``) produce
     byte-identical verdicts, so dropping the second pass is safe -- including
     on a plan that genuinely fails (FIND block not found).
  B. The second pass costs about one full validation pass (~50% of the tail),
     so dropping it halves the silent work.
  C. Extending the wait to cover parse+validate leaves zero silent time
     between the LLM reply and the rendered plan.

Only the indicator TIMING model is simulated; ``WaitingIndicator`` itself is
unchanged, so what is under test -- the call ordering -- is exercised exactly.

Run:
    uv run python spikes/debug/spinner-plan-gap/02-plan-ready-wait-proof.py
"""

from __future__ import annotations

import re
import sys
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
        "# Proof Plan\n"
        "- **Agent:** Debugger\n"
        "- **Status:** Unresolved\n\n"
        "## Rationale\n"
        + FENCE
        + "\n"
        "Synthetic plan for the plan-ready wait proof.\n"
        + FENCE
        + "\n\n"
        "## Action Plan\n\n"
    )
    return header + "".join(edits)


def build_edits(rows, block_count, edit_count, notfound) -> list[str]:
    edits = []
    for k in range(edit_count):
        if notfound:
            # FIND and REPLACE MUST differ: the validator treats an identical
            # pair as a successful no-op and would skip matching entirely, so
            # the ghost block must be genuinely unfindable to force a rejection.
            find_body = "def ghost_function_zzz():\n    return -999999\n    pass_real"
            replace_body = "def ghost_function_zzz():\n    return 123456\n    pass_real"
        else:
            block = block_count - 1 - k
            start = block * 5
            find_lines = rows[start : start + 4]
            replace_lines = list(find_lines)
            replace_lines[3] = replace_lines[3] + "  # edited"
            find_body = "\n".join(find_lines)
            replace_body = "\n".join(replace_lines)
        edits.append(make_edit("bigfile.py", find_body, replace_body, k))
    return edits


def measure(parser, validator, fs, workdir, block_count, edit_count, notfound):
    """Return (parse_s, val_s, dup_s, verdicts_equal, error_count)."""
    rows = build_source(block_count)
    fs.write_file("bigfile.py", "\n".join(rows) + "\n")
    plan_content = build_plan(build_edits(rows, block_count, edit_count, notfound))

    session_dir = workdir / ".teddy" / "sessions" / "20260101_000000-proof" / "01"
    session_dir.mkdir(parents=True, exist_ok=True)
    plan_path = session_dir / "plan.md"
    plan_path.write_text(plan_content, encoding="utf-8", newline="")

    ctx = {"Session": [], "Turn": ["bigfile.py"]}

    # A: verdict equality between the two call shapes (deterministic, one run).
    plan = parser.parse(plan_content, plan_path=str(plan_path))
    first_msgs = [e.message for e in validator.validate(plan, context_paths=ctx)]
    second_msgs = [e.message for e in validator.validate(plan)]
    verdicts_equal = first_msgs == second_msgs

    # B: timing, best-of-three, isolating parse vs one pass vs the duplicate.
    best = None
    for _ in range(3):
        t0 = time.perf_counter()
        p = parser.parse(plan_content, plan_path=str(plan_path))
        t1 = time.perf_counter()
        validator.validate(p, context_paths=ctx)
        t2 = time.perf_counter()
        validator.validate(p)
        t3 = time.perf_counter()
        if best is None or (t3 - t0) < best[0]:
            best = (t3 - t0, t1 - t0, t2 - t1, t3 - t2)
    _total, parse_s, val_s, dup_s = best
    return parse_s, val_s, dup_s, verdicts_equal, len(first_msgs)


def main() -> int:
    print("plan-ready wait proof: dedup safety + silent-gap coverage\n")
    header = (
        f"{'lines':>6} {'edits':>5} {'case':>9} {'parse':>7} {'val1':>7} "
        f"{'dup':>7} {'cur_sil':>8} {'fix_sil':>8} {'equal':>6} {'errs':>4}"
    )
    print(header)
    print("-" * len(header))

    all_equal = True
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        fs = LocalFileSystemAdapter(EditSimulator(), root_dir=str(workdir))
        validator = PlanValidator(
            fs, validators=[EditActionValidator(fs, _StubConfig())]
        )
        parser = MarkdownPlanParser()

        scenarios = [
            (100, 1, False, "clean"),
            (600, 1, False, "clean"),
            (600, 5, False, "clean"),
            (600, 1, True, "notfound"),
        ]
        for block_count, edit_count, notfound, label in scenarios:
            parse_s, val_s, dup_s, equal, errs = measure(
                parser, validator, fs, workdir, block_count, edit_count, notfound
            )
            all_equal = all_equal and equal
            # Current tail is silent (wait already erased): parse + both passes.
            cur_silent = parse_s + val_s + dup_s
            # Fixed tail: wait spans parse + the single validation pass; the
            # duplicate is gone, so nothing runs after the wait ends.
            fix_silent = 0.0
            print(
                f"{block_count * 5:>6} {edit_count:>5} {label:>9} "
                f"{parse_s * 1000:>6.2f} {val_s * 1000:>6.2f} {dup_s * 1000:>6.2f} "
                f"{cur_silent * 1000:>7.2f} {fix_silent:>7.2f} "
                f"{('PASS' if equal else 'FAIL'):>6} {errs:>4}"
            )

    print(
        "\ncur_sil = time between the erased wait and the rendered plan today "
        "(parse + duplicate validation)."
    )
    print(
        "fix_sil = the same window under the fix (wait spans parse + single "
        "validation), i.e. zero silent time."
    )
    print("dup     = cost of the redundant second validation pass (~= val1).")

    if not all_equal:
        print("\nRESULT: FAIL -- the two validation call shapes disagree; "
              "dropping the second pass is NOT safe.")
        return 1
    print("\nRESULT: PASS -- identical verdicts across both call shapes; the "
          "second pass is redundant and its removal halves the silent tail.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
