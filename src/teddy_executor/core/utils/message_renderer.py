"""Render a communicating turn's Message body for a terminal."""

from rich.console import Console, ConsoleOptions, RenderResult
from rich.default_styles import DEFAULT_STYLES
from rich.markdown import Markdown, TableElement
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


class TerminalFittedTableElement(TableElement):
    """Render a Markdown table at the terminal width, not the pinned prose width.

    Rich measures every table column against the ``options.max_width`` it is
    rendered with. Under the prose pin that budget is 10,000 columns, so a table
    sizes to its content and a narrow terminal soft-wraps the emitted border and
    cell lines mid-cell. The fit has to happen here, at render time, because a
    table cannot be reflowed after print the way prose can: its borders and
    aligned columns carry its meaning.

    A container (blockquote, list item) hands its children a budget reduced by
    its own gutter, so ``PROSE_RENDER_WIDTH - options.max_width`` is exactly the
    width already spent in front of the table. Subtracting that from the terminal
    width keeps the emitted line inside the viewport; taking the bare minimum of
    the table's budget and the terminal width would ignore the gutter and
    overflow by it.
    """

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        consumed = PROSE_RENDER_WIDTH - options.max_width
        fitted_width = max(1, console.width - consumed)
        fitted = options.update_width(min(options.max_width, fitted_width))
        for renderable in super().__rich_console__(console, fitted):
            yield from console.render(renderable, fitted)


class TerminalFittedMarkdown(Markdown):
    """Markdown whose tables are fitted to the terminal width.

    Rich dispatches an element by its raw ``markdown_it`` token type, so the
    table override is keyed as ``table_open``; a ``"table"`` key is silently
    ignored and the table keeps the pinned prose width.
    """

    elements = {**Markdown.elements, "table_open": TerminalFittedTableElement}


def inline_code_theme() -> Theme:
    """Return a theme whose inline code drops the fill but keeps its styling.

    Rich's default ``markdown.code`` style paints a background behind inline
    code. This derives that style with every attribute except ``bgcolor``, so a
    code span stays coloured and bold on the terminal's own background. The
    ``Theme`` keeps ``inherit=True`` so every other Markdown style survives.
    """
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
    """Emit a Message body to ``console`` as prose and copy-pasteable fences.

    Prose renders through ``TerminalFittedMarkdown`` so its syntax markers
    disappear, and is laid out at an unbounded width so the terminal owns the
    fold: resizing the terminal reflows the text instead of leaving it
    hard-wrapped at its print width. A table is the one block the terminal
    cannot repair after print, so the table element fits it to the terminal
    width at render time. Fenced blocks keep their own delimiter lines, are
    dimmed at the boundary, and keep their bytes so a copied command runs
    unchanged. An empty body prints one blank line, matching the newline the raw
    ``typer.secho`` path emits.
    """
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
    """Emit one prose block as logical lines the terminal can reflow.

    ``render_lines`` returns pre-rendered, styled segments per logical line.
    They are re-emitted as ONE segment stream with explicit newlines: printing
    each line as its own ``Segments`` renderable makes Rich swallow the line
    break and concatenate the block onto one line. One stream keeps every break,
    and ``soft_wrap`` stops Rich from re-folding or cropping, so the terminal
    owns the fold.
    """
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    lines = console.render_lines(
        TerminalFittedMarkdown(content), options=options, pad=False
    )
    lines = [_collapse_thematic_break(line) for line in lines]
    # A trailing blank line would double up with a following fence's lead-in.
    while lines and not _trim_trailing_blanks(lines[-1]):
        lines.pop()
    stream: list[Segment] = []
    for index, line in enumerate(lines):
        if index:
            stream.append(Segment("\n"))
        stream.extend(_trim_trailing_blanks(line))
    # A bare ``Segments`` renderable emits no trailing newline, so the break
    # that separates this block from the next one must be part of the stream.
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

    Drawing the rule from a custom ``hr`` element instead is not an option: the
    installed Rich constructs that element without its token, so the authored
    markup is unreachable. Rewriting the rendered run keeps every segment's own
    style, so the emitted rule keeps Rich's dim ``markdown.hr`` appearance.
    """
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
    """Emit one fenced block between blank lines, with dim verbatim delimiters.

    ``soft_wrap=True`` keeps an over-long line whole: rich wraps or crops at the
    console width otherwise, and a folded command cannot be copied.
    """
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
