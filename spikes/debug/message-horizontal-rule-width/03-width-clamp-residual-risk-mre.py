"""Probe: a width-fitting clamp cannot trust the width the console reports.

This probe disproved the first fix attempt, which clamped a thematic break to
``console.width``. Run against that clamp, an explicit width far beyond any
terminal and a ``COLUMNS`` value of the same size both still emitted the
10,000-character rule, and a blockquoted rule escaped the clamp entirely. Run
against the landed collapse it reports a 3-character rule at every one of those
widths, so the emitted line is width-independent by construction.

Also renders a Markdown table, because a table puts rule characters on lines the
renderer does not own as a bare rule, and dumps the segment shape of a bare rule
line so the collapse threshold can be sized against reality.
"""

import re
from io import StringIO

from rich.console import Console
from rich.markdown import Markdown

from teddy_executor.core.utils.message_renderer import (
    PROSE_RENDER_WIDTH,
    render_message_body,
)

RULE_BODY = "Before.\n\n---\n\nAfter.\n"
QUOTED_RULE_BODY = "Before.\n\n> ---\n\nAfter.\n"
TABLE_BODY = "| Name | Age |\n| --- | --- |\n| Ada | 36 |\n"
DASH_RUN = re.compile(r"-+")


def _console(
    buffer: StringIO,
    width: int | None,
    environ: dict[str, str] | None = None,
) -> Console:
    return Console(
        file=buffer,
        width=width,
        force_terminal=False,
        color_system=None,
        legacy_windows=False,
        _environ={} if environ is None else environ,
    )


def render(
    body: str,
    width: int | None,
    environ: dict[str, str] | None = None,
) -> tuple[str, int]:
    """Render ``body`` and return the output plus the console width it used."""
    buffer = StringIO()
    console = _console(buffer, width, environ)
    render_message_body(body, console)
    return buffer.getvalue(), console.width


def dash_runs(text: str) -> list[int]:
    """Return the length of every maximal dash run in ``text``."""
    return [len(match.group()) for match in DASH_RUN.finditer(text)]


def main() -> None:
    print(f"prose_render_width={PROSE_RENDER_WIDTH}")

    for width in (80, 10_000):
        output, effective = render(RULE_BODY, width)
        print(
            f"explicit_width={width} effective_width={effective} "
            f"dash_runs={dash_runs(output)}"
        )

    output, effective = render(RULE_BODY, None, {"COLUMNS": "10000"})
    print(f"COLUMNS=10000 effective_width={effective} dash_runs={dash_runs(output)}")

    output, effective = render(QUOTED_RULE_BODY, 80)
    print(f"quoted_rule effective_width={effective}")
    for line in output.splitlines():
        if "-" in line:
            print(f"  line={line[:70]!r} dash_runs={dash_runs(line)}")

    output, _ = render(TABLE_BODY, 80)
    print("=== table render ===")
    print(output)
    print("table_dash_runs:")
    for line in output.splitlines():
        if "-" in line:
            print(f"  line={line[:70]!r} dash_runs={dash_runs(line)}")

    buffer = StringIO()
    console = _console(buffer, 80)
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    lines = console.render_lines(Markdown("---\n"), options=options, pad=False)
    print("=== bare rule line segments ===")
    for index, line in enumerate(lines):
        print(
            f"  line={index} segments={len(line)} "
            f"lens={[len(segment.text) for segment in line]} "
            f"chars={sorted({char for segment in line for char in segment.text})}"
        )


if __name__ == "__main__":
    main()
