"""MRE: a Message thematic break renders at the prose pin, not the terminal width.

Renders one Message body containing a single ``---`` thematic break through the
production renderer at two fixed console widths and reports the longest run of
rule characters actually emitted.
"""

from io import StringIO

from rich.console import Console

from teddy_executor.core.utils.message_renderer import (
    PROSE_RENDER_WIDTH,
    render_message_body,
)

BODY = "Intro paragraph.\n\n---\n\nOutro paragraph.\n"
RULE_CHARS = frozenset("─—–-")


def render(width: int) -> str:
    """Render the Message body to a plain, non-terminal console of ``width``."""
    buffer = StringIO()
    console = Console(
        file=buffer,
        width=width,
        force_terminal=False,
        color_system=None,
        legacy_windows=False,
        _environ={},
    )
    render_message_body(BODY, console)
    return buffer.getvalue()


def longest_rule_run(text: str) -> tuple[int, str]:
    """Return the length and character of the longest uniform rule-character run."""
    best = (0, "")
    current = 0
    current_char = ""
    for char in text:
        if char in RULE_CHARS:
            current = current + 1 if char == current_char else 1
            current_char = char
            if current > best[0]:
                best = (current, char)
        else:
            current = 0
            current_char = ""
    return best


if __name__ == "__main__":
    print(f"prose_render_width={PROSE_RENDER_WIDTH}")
    for width in (60, 100):
        output = render(width)
        run, char = longest_rule_run(output)
        rule_total = sum(output.count(char) for char in RULE_CHARS)
        print(
            f"console_width={width} longest_rule_run={run} run_char={char!r} "
            f"total_rule_chars={rule_total} total_lines={len(output.splitlines())}"
        )
    print("=== raw output at console_width=60 ===")
    print(render(60))
