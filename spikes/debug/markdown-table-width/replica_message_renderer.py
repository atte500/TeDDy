"""Sandbox replica: Message renderer with a terminal-fitted Markdown table.

Identical to ``src/teddy_executor/core/utils/message_renderer.py`` except that
prose is laid out by ``TerminalFittedMarkdown``, whose ``table`` element bounds a
table to the terminal width instead of the pinned prose width. The prose pin, the
thematic-break collapse, and fenced-block emission are copied verbatim so a probe
compares only the table handling.
"""

from rich.console import Console, ConsoleOptions, RenderResult
from rich.default_styles import DEFAULT_STYLES
from rich.markdown import Markdown, TableElement
from rich.segment import Segment, Segments
from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from rich.theme import Theme

from teddy_executor.core.utils.markdown import MessageSegment, split_fenced_segments

PROSE_RENDER_WIDTH = 10_000

THEMATIC_BREAK = "---"

THEMATIC_BREAK_RUN = PROSE_RENDER_WIDTH // 2


class TerminalFittedTableElement(TableElement):
    """Render a Markdown table at the terminal width, not the pinned prose width.

    Rich builds the table itself and measures every column against the
    ``options.max_width`` it is rendered with. Under the prose pin that budget is
    10,000 columns, so a table sizes to its content and a narrow terminal
    soft-wraps the emitted border and cell lines mid-cell. This element reuses
    Rich's own construction and hands it the terminal width instead, so the table
    is fitted at print time and its geometry survives.
    """

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        fitted = options.update_width(min(options.max_width, console.width))
        for renderable in super().__rich_console__(console, fitted):
            yield from console.render(renderable, fitted)


class TerminalFittedMarkdown(Markdown):
    """Markdown whose tables are fitted to the terminal width.

    Rich dispatches an element by its raw ``markdown_it`` token type, so the
    table is keyed as ``table_open``; a ``"table"`` key would be silently ignored
    and the whole table would keep the pinned prose width.
    """

    elements = {**Markdown.elements, "table_open": TerminalFittedTableElement}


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


def _emit_prose(content: str, console: Console) -> None:
    """Emit one prose block as logical lines the terminal can reflow."""
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    lines = console.render_lines(TerminalFittedMarkdown(content), options=options, pad=False)
    lines = [_collapse_thematic_break(line) for line in lines]
    while lines and not _trim_trailing_blanks(lines[-1]):
        lines.pop()
    stream: list[Segment] = []
    for index, line in enumerate(lines):
        if index:
            stream.append(Segment("\n"))
        stream.extend(_trim_trailing_blanks(line))
    stream.append(Segment("\n"))
    console.print(Segments(stream), soft_wrap=True)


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
    """Rebuild ``line`` replacing the text range ``[start, end)`` in place."""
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
    """Collapse an over-wide thematic break to the three dashes the author typed."""
    start, end = _longest_dash_run("".join(segment.text for segment in line))
    if end - start < THEMATIC_BREAK_RUN:
        return line
    return _replace_text_range(line, start, end, THEMATIC_BREAK)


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
