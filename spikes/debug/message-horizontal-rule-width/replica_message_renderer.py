"""Sandbox replica of ``core/utils/message_renderer`` with the thematic-break fix.

A rendered thematic break fills the pinned layout width, so it always arrives as
a long run of ``-`` regardless of the terminal. ``_collapse_thematic_break``
replaces that run with the three dashes the author typed, which is bounded by
construction: it never reads the terminal width, so a bogus ``COLUMNS`` cannot
restore the over-long line, and a blockquote gutter in front of the run is
preserved because the collapse rewrites only the dash run.
"""

from rich.console import Console
from rich.default_styles import DEFAULT_STYLES
from rich.markdown import Markdown
from rich.segment import Segment, Segments
from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from rich.theme import Theme

from teddy_executor.core.utils.markdown import MessageSegment, split_fenced_segments

# Wrap width pinned far beyond any terminal line, so Rich cannot fold or crop
# prose internally; the terminal performs the only fold and can reflow it.
PROSE_RENDER_WIDTH = 10_000

# The literal separation the author typed. A rendered thematic break is collapsed
# to exactly this, so the emitted line never depends on the terminal width.
THEMATIC_BREAK = "---"

# A rendered thematic break fills the pinned layout width, so its dash run is at
# least half that width. No prose line holds a run anywhere near this long, so
# this threshold identifies a rule without ever consulting the terminal width.
THEMATIC_BREAK_RUN = PROSE_RENDER_WIDTH // 2


def inline_code_theme() -> Theme:
    """Return a theme whose inline code drops the fill but keeps its styling."""
    default = DEFAULT_STYLES["markdown.code"]
    stripped = Style(
        color=default.color,
        bold=default.bold,
        dim=default.dim,
        italic=default.italic,
        underline=default.underline,
        strike=default.strike,
    )
    return Theme({"markdown.code": stripped})


def render_message_body(body: str, console: Console) -> None:
    """Emit a Message body to ``console`` as prose and copy-pasteable fences."""
    segments = split_fenced_segments(body)
    if not segments:
        console.print(Text(""))
        return

    for segment in segments:
        if segment.kind == "prose":
            _emit_prose(segment.content, console)
        else:
            _emit_fenced_block(segment, console)


def _longest_dash_run(text: str) -> tuple[int, int]:
    """Return the ``[start, end)`` of the longest run of ``-`` in ``text``."""
    best_start = best_end = 0
    run_start = -1
    for index, char in enumerate(text):
        if char == "-":
            if run_start < 0:
                run_start = index
            if index + 1 - run_start > best_end - best_start:
                best_start, best_end = run_start, index + 1
        else:
            run_start = -1
    return best_start, best_end


def _replace_text_range(
    line: list[Segment], start: int, end: int, replacement: str
) -> list[Segment]:
    """Rebuild ``line`` replacing the text range ``[start, end)`` in place.

    Segments outside the range are kept verbatim, the range becomes one
    ``replacement`` segment carrying the style active at ``start``, and any text
    after the range survives, so a blockquote gutter in front of a rule is
    preserved while the rule itself is collapsed.
    """
    result: list[Segment] = []
    offset = 0
    placed = False
    for segment in line:
        seg_start = offset
        seg_end = offset + len(segment.text)
        offset = seg_end
        if seg_end <= start or seg_start >= end:
            result.append(segment)
            continue
        if not placed:
            prefix = segment.text[: max(0, start - seg_start)]
            if prefix:
                result.append(Segment(prefix, segment.style))
            result.append(Segment(replacement, segment.style))
            placed = True
        if seg_end > end:
            result.append(Segment(segment.text[end - seg_start :], segment.style))
    return result


def _collapse_thematic_break(line: list[Segment]) -> list[Segment]:
    """Collapse an over-wide thematic break to the three dashes the author typed.

    A rendered thematic break fills the pinned layout width, so it always arrives
    as a run of ``-`` at least ``THEMATIC_BREAK_RUN`` long, regardless of the
    terminal (Rich sizes the rule to ``PROSE_RENDER_WIDTH``, not ``console.width``).
    Collapsing that run to ``THEMATIC_BREAK`` is bounded by construction: no
    possible terminal width can lengthen it, so a misdetected width cannot
    restore the over-long line. A prose line never holds a run this long, a
    setext heading is parsed as heading text and never reaches here as a rule,
    and a table header renders box-drawing borders instead of ``-``.
    """
    start, end = _longest_dash_run("".join(segment.text for segment in line))
    if end - start < THEMATIC_BREAK_RUN:
        return line
    return _replace_text_range(line, start, end, THEMATIC_BREAK)


def _emit_prose(content: str, console: Console) -> None:
    """Emit one prose block as logical lines the terminal can reflow."""
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    lines = console.render_lines(Markdown(content), options=options, pad=False)
    lines = [_collapse_thematic_break(line) for line in lines]
    # A trailing blank line would double up with a following fence's lead-in.
    while lines and not _trim_trailing_blanks(lines[-1]):
        lines.pop()
    stream: list[Segment] = []
    for index, line in enumerate(lines):
        if index:
            stream.append(Segment("\n"))
        stream.extend(_trim_trailing_blanks(line))
    stream.append(Segment("\n"))
    console.print(Segments(stream), soft_wrap=True)


def _trim_trailing_blanks(line: list[Segment]) -> list[Segment]:
    """Drop layout padding so a resize cannot reflow invisible trailing spaces."""
    trimmed = list(line)
    while trimmed:
        last = trimmed[-1]
        text = last.text.rstrip()
        if text:
            trimmed[-1] = Segment(text, last.style)
            return trimmed
        trimmed.pop()
    return trimmed


def _emit_fenced_block(segment: MessageSegment, console: Console) -> None:
    """Emit one fenced block between blank lines, with dim verbatim delimiters."""
    console.print()
    console.print(Text(segment.opening, style="dim"))
    console.print(
        Syntax(
            segment.content,
            segment.info or "text",
            word_wrap=False,
            padding=(0, 0),
            background_color="default",
        ),
        soft_wrap=True,
    )
    if segment.closing:
        console.print(Text(segment.closing, style="dim"))
    console.print()
