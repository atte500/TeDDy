"""MRE: prove the terminal-fitted table element removes the mid-cell soft-wrap.

Renders the same wide-table body through production and through the sandbox
replica at several terminal widths. Production is expected to emit lines wider
than the viewport (the bug); the replica must fit every line while keeping the
table present, keeping prose width-invariant so it still reflows, still
collapsing a thematic break to three dashes, and leaving Rich's global element
registry untouched.
"""

from __future__ import annotations

import re
import sys
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from rich.console import Console
from rich.markdown import Markdown, TableElement

from replica_message_renderer import (
    TerminalFittedMarkdown,
    TerminalFittedTableElement,
    render_message_body as replica_render,
)
from teddy_executor.core.utils.message_renderer import (
    render_message_body as production_render,
)

BOX_RULE = "\u2500"

TABLE_BODY = """\
The table below is wider than a narrow terminal.

| Surface | Behaviour | Owner | Notes |
| --- | --- | --- | --- |
| message-renderer | Lays every prose block out at the pinned width so the terminal owns the fold and reflows it on resize | core-utils | reflow invariant |
| console-interactor | Prints the interactive ask header for a communicating turn and waits for the user reply | adapters-outbound | tty gated |
| session-orchestrator | Prints the pipeline Message body and exits | core-services | pipeline |

Trailing prose after the table.
"""

TABLE_ONLY_BODY = """\
| Surface | Behaviour | Owner | Notes |
| --- | --- | --- | --- |
| message-renderer | Lays every prose block out at the pinned width so the terminal owns the fold and reflows it on resize | core-utils | reflow invariant |
| console-interactor | Prints the interactive ask header for a communicating turn and waits for the user reply | adapters-outbound | tty gated |
| session-orchestrator | Prints the pipeline Message body and exits | core-services | pipeline |
"""

PROSE_BODY = (
    "This paragraph is deliberately long enough to exceed a narrow console "
    "width, so a renderer that folds it at print time would leave hard "
    "newlines that no later resize could undo.\n"
)

RULE_BODY = "Before.\n\n---\n\nAfter.\n"

FENCE_BODY = "Before.\n```bash\necho hi\n```\nAfter.\n"

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if not condition:
        failures.append(label)
    print(f"[{'PASS' if condition else 'FAIL'}] {label} {detail}".rstrip())


def capture(render, body: str, width: int) -> list[str]:
    buffer = StringIO()
    console = Console(file=buffer, width=width, color_system=None, legacy_windows=False)
    render(body, console)
    return buffer.getvalue().split("\n")


def longest_dash_run(text: str) -> int:
    return max((len(run) for run in re.findall(r"-+", text)), default=0)


def rule_line(lines: list[str]) -> str | None:
    return next((line for line in lines if BOX_RULE in line), None)


# --- production still shows the defect -------------------------------------
production_80 = capture(production_render, TABLE_BODY, 80)
production_over = [line for line in production_80 if len(line) > 80]
check(
    "production emits over-width lines at 80 (documents the bug)",
    bool(production_over) and max(len(line) for line in production_80) > 80,
    f"max_len={max(len(line) for line in production_80)} over={len(production_over)}",
)

# --- replica fits the table at every width ---------------------------------
# A table-only body isolates table geometry: pinned prose is expected to exceed
# a narrow viewport so the terminal can reflow it, so it must not be counted here.
for width in (40, 80, 100):
    table_lines = capture(replica_render, TABLE_ONLY_BODY, width)
    over = [line for line in table_lines if len(line) > width]
    rule = rule_line(table_lines)
    check(
        f"replica fits every table line at width {width}",
        not over,
        f"max_len={max(len(line) for line in table_lines)} over={len(over)}",
    )
    check(
        f"replica keeps the table present at width {width}",
        rule is not None and len(rule) <= width,
        f"rule_len={len(rule) if rule else None}",
    )

# --- the table grows and shrinks with the terminal -------------------------
rule_80 = rule_line(capture(replica_render, TABLE_BODY, 80))
rule_100 = rule_line(capture(replica_render, TABLE_BODY, 100))
check(
    "replica tracks the terminal width rather than the prose pin",
    bool(rule_80) and bool(rule_100) and len(rule_100) > len(rule_80) >= 40,
    f"rule80={len(rule_80) if rule_80 else None} rule100={len(rule_100) if rule_100 else None}",
)

# --- table content survives the fit ---------------------------------------
replica_80_text = "\n".join(capture(replica_render, TABLE_BODY, 80))
for cell in ("message-renderer", "console-interactor", "core-utils", "pipeline"):
    check(f"replica keeps cell text {cell!r} at width 80", cell in replica_80_text)

check(
    "replica keeps the trailing prose after the table",
    "Trailing prose after the table." in replica_80_text,
)

# --- prose stays reflowable ------------------------------------------------
prose_80 = capture(replica_render, PROSE_BODY, 80)
prose_40 = capture(replica_render, PROSE_BODY, 40)
check(
    "replica prose stays width-invariant so a resize reflows it",
    prose_80 == prose_40,
    f"max_len80={max(len(line) for line in prose_80)}",
)
check(
    "replica prose keeps the paragraph as one logical line",
    PROSE_BODY.strip() in "\n".join(prose_80),
)

# --- the thematic-break collapse still holds ------------------------------
for width in (40, 80, 100):
    replica = capture(replica_render, RULE_BODY, width)
    check(
        f"replica still collapses the thematic break at width {width}",
        longest_dash_run("\n".join(replica)) == 3,
        f"run={longest_dash_run(chr(10).join(replica))}",
    )

# --- fences are unchanged -------------------------------------------------
fence = "\n".join(capture(replica_render, FENCE_BODY, 40))
check("replica keeps fenced content", "echo hi" in fence)
check("replica keeps both fence delimiters", fence.count("```") == 2)
check("replica keeps a single blank line around the fence", "\n\n\n" not in fence)

# --- the subclass is wired to the real table token ----------------------
check(
    "replica subclass wires the fitted table element",
    TerminalFittedMarkdown.elements.get("table_open") is TerminalFittedTableElement,
)
check(
    "replica leaves the global table element untouched",
    Markdown.elements.get("table_open") is TableElement,
)

print()
if failures:
    print(f"{len(failures)} FAILING CHECKS: {failures}")
    raise SystemExit(1)
print("all replica checks passed")
