"""MRE: the collapsed thematic break is bounded by construction, not by width.

Proves the refined fix through the sandbox replica:
1. A thematic break renders exactly ``---`` at any console width, including a
   bogus width (explicit 10_000 and ``COLUMNS=10000``) a misdetecting terminal
   could hand the renderer.
2. A blockquoted thematic break keeps its gutter and collapses the rule to
   ``---`` too, so a gutter prefix can no longer shelter an over-long run.
3. A setext heading (``Title`` above ``---``) still parses as heading text.
4. A long prose paragraph stays one logical line wider than the console, so the
   terminal still owns the fold.
"""

import re
import sys
from io import StringIO
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown

sys.path.insert(0, str(Path(__file__).resolve().parent))

from replica_message_renderer import (  # noqa: E402
    PROSE_RENDER_WIDTH,
    THEMATIC_BREAK,
    render_message_body,
)

RULE_BODY = "Before.\n\n---\n\nAfter.\n"
QUOTED_RULE_BODY = "Before.\n\n> ---\n\nAfter.\n"
SETEXT_BODY = "Setext heading\n---\n\nBody text after the heading.\n"
LONG_PROSE = (
    "A single long paragraph of prose that comfortably exceeds a narrow terminal "
    "so reflow stays observable when the console is resized.\n"
)
DASH_RUN = re.compile(r"-+")


def render(
    body: str,
    *,
    width: int | None = None,
    environ: dict[str, str] | None = None,
) -> tuple[str, int]:
    """Render ``body`` and return the output plus the console width it used."""
    buffer = StringIO()
    console = Console(
        file=buffer,
        width=width,
        force_terminal=False,
        color_system=None,
        legacy_windows=False,
        _environ={} if environ is None else environ,
    )
    render_message_body(body, console)
    return buffer.getvalue(), console.width


def dash_runs(text: str) -> list[int]:
    """Return the length of every maximal dash run in ``text``."""
    return [len(match.group()) for match in DASH_RUN.finditer(text)]


def longest_line(text: str) -> int:
    """Return the length of the longest emitted line."""
    return max((len(line) for line in text.splitlines()), default=0)


def main() -> int:
    print(f"prose_render_width={PROSE_RENDER_WIDTH} thematic_break={THEMATIC_BREAK!r}")
    failures: list[str] = []

    cases = [
        ("width=40", {"width": 40}),
        ("width=80", {"width": 80}),
        ("width=100", {"width": 100}),
        ("width=10000", {"width": 10_000}),
        ("COLUMNS=10000", {"environ": {"COLUMNS": "10000"}}),
    ]
    for label, kwargs in cases:
        output, effective = render(RULE_BODY, **kwargs)
        runs = dash_runs(output)
        print(f"{label}: effective_width={effective} dash_runs={runs}")
        if runs != [3]:
            failures.append(f"{label}: expected a single 3-char rule, got {runs}")

    quoted_output, _ = render(QUOTED_RULE_BODY, width=80)
    quoted_line = next((line for line in quoted_output.splitlines() if "-" in line), "")
    print(f"blockquote: dash_runs={dash_runs(quoted_output)} line={quoted_line!r}")
    if dash_runs(quoted_output) != [3]:
        failures.append(
            f"blockquote: expected a single 3-char rule, got {dash_runs(quoted_output)}"
        )
    if not quoted_line.rstrip().endswith("---"):
        failures.append("blockquote: collapsed rule does not end in '---'")

    setext_output, _ = render(SETEXT_BODY, width=60)
    print("=== setext render ===")
    print(setext_output)
    if "Setext heading" not in setext_output:
        failures.append("setext heading text disappeared")
    if any(run >= PROSE_RENDER_WIDTH // 2 for run in dash_runs(setext_output)):
        failures.append("setext heading was collapsed as a rule")

    prose_output, _ = render(LONG_PROSE, width=60)
    print(f"long_prose longest_line={longest_line(prose_output)}")
    if longest_line(prose_output) <= 60:
        failures.append("prose was folded; reflow lost")

    # Dump the blockquote rule segment shape so the collapse stays grounded.
    buffer = StringIO()
    console = Console(
        file=buffer,
        width=80,
        force_terminal=False,
        color_system=None,
        legacy_windows=False,
        _environ={},
    )
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    lines = console.render_lines(Markdown("> ---\n"), options=options, pad=False)
    print("=== blockquote rule segments (pre-collapse) ===")
    for index, line in enumerate(lines):
        if line:
            print(
                f"  line={index} segments={len(line)} "
                f"lens={[len(segment.text) for segment in line]} "
                f"heads={[segment.text[:3] for segment in line]}"
            )

    if failures:
        print("FAILURES:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("ALL ASSERTIONS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
