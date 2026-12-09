"""MRE: a wide Markdown table laid out under the pinned prose width.

Renders a Message body containing a table wider than a narrow terminal through
the production renderer, then reports which emitted lines exceed the viewport
(i.e. which lines the terminal must soft-wrap mid-cell). It also renders the
same Markdown with render_lines at the pinned layout width and at the console
width, isolating whether the pin is what disables table fitting.
"""

from __future__ import annotations

from io import StringIO

from rich.console import Console
from rich.markdown import Markdown

from teddy_executor.core.utils.message_renderer import (
    PROSE_RENDER_WIDTH,
    render_message_body,
)

BOX_CHARS = "\u250c\u2510\u2514\u2518\u251c\u2524\u252c\u2534\u253c\u2502\u2500"

BODY = """\
The table below is wider than a narrow terminal.

| Surface | Behaviour | Owner | Notes |
| --- | --- | --- | --- |
| message-renderer | Lays every prose block out at the pinned width so the terminal owns the fold and reflows it on resize | core-utils | reflow invariant |
| console-interactor | Prints the interactive ask header for a communicating turn and waits for the user reply | adapters-outbound | tty gated |
| session-orchestrator | Prints the pipeline Message body and exits | core-services | pipeline |

Trailing prose after the table.
"""


def capture(width: int) -> list[str]:
    buffer = StringIO()
    console = Console(file=buffer, width=width, color_system=None, legacy_windows=False)
    render_message_body(BODY, console)
    return buffer.getvalue().split("\n")


def report_production(width: int) -> None:
    lines = capture(width)
    print(f"=== production render at console width {width} (pin {PROSE_RENDER_WIDTH}) ===")
    for index, line in enumerate(lines):
        marker = "OVER" if len(line) > width else "    "
        print(f"{index:02d} {marker} len={len(line):5d} {line}")
    over = [len(line) for line in lines if len(line) > width]
    border_lines = [line for line in lines if any(ch in line for ch in BOX_CHARS)]
    border_over = [line for line in border_lines if len(line) > width]
    print(
        f"lines={len(lines)} max_len={max((len(line) for line in lines), default=0)} "
        f"over_width_lines={len(over)} border_lines={len(border_lines)} "
        f"border_lines_over_width={len(border_over)}"
    )


def report_render_lines(width: int, layout: int | None) -> None:
    console = Console(width=width, color_system=None, legacy_windows=False)
    options = console.options
    if layout is not None:
        options = options.update(max_width=layout)
    lines = console.render_lines(Markdown(BODY), options=options, pad=False)
    flattened = ["".join(seg.text for seg in line).rstrip() for line in lines]
    label = "console" if layout is None else str(layout)
    print(f"=== render_lines console={width} layout={label} ===")
    for index, line in enumerate(flattened):
        marker = "OVER" if len(line) > width else "    "
        print(f"{index:02d} {marker} len={len(line):5d} {line}")
    print(f"max_len={max((len(line) for line in flattened), default=0)}")


if __name__ == "__main__":
    for console_width in (80, 40):
        report_production(console_width)
    for console_width in (80, 40):
        report_render_lines(console_width, PROSE_RENDER_WIDTH)
    for console_width in (80, 40):
        report_render_lines(console_width, None)
