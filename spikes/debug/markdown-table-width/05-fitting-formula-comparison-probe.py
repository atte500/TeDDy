"""Probe: compare terminal-width fitting formulas for a Markdown table.

A table nested in a container receives a budget reduced by that container's
gutter, ``PROSE_RENDER_WIDTH - options.max_width``. ``min`` fits the table to
``min(budget, console.width)``, so inside a container the table still consumes
the full console width and the gutter is added on top. ``indent-aware``
subtracts the consumed gutter from the console width first.

Probe 03 crashed inside markdown-it and probe 04's ``min`` variant chained into
the indent-aware implementation, re-fitting the table to one column and raising
NotRenderableError. This probe measures all three strategies from one neutral
recording base on a plain table and on the same table nested in a blockquote and
in a list item, at terminal widths 80 and 40.
"""

from __future__ import annotations

import sys
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from rich.console import Console, ConsoleOptions, RenderResult
from rich.markdown import Markdown, TableElement

import replica_message_renderer as replica
from teddy_executor.core.utils.message_renderer import (
    render_message_body as production_render,
)

PIN = replica.PROSE_RENDER_WIDTH
WIDE_CELL = "x" * 60
TABLE = (
    "| Surface | Behaviour |\n"
    "| --- | --- |\n"
    f"| message-renderer | {WIDE_CELL} |\n"
)

CASES: dict[str, str] = {
    "top-level": TABLE,
    "blockquote": "".join(f"> {line}\n" for line in TABLE.splitlines()),
    "list-item": "- item\n\n" + "".join(f"  {line}\n" for line in TABLE.splitlines()),
}


class RecordingTableElement(TableElement):
    """Record the table's budget and fit it to ``_fitted_width``."""

    last: dict[str, int] | None = None

    def _fitted_width(self, console: Console, options: ConsoleOptions) -> int:
        raise NotImplementedError

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> RenderResult:
        width = self._fitted_width(console, options)
        RecordingTableElement.last = {
            "budget": options.max_width,
            "consumed": PIN - options.max_width,
            "console": console.width,
            "fitted": width,
        }
        fitted = options.update_width(width)
        for renderable in super().__rich_console__(console, fitted):
            yield from console.render(renderable, fitted)


class MinFittingTableElement(RecordingTableElement):
    """Fit to the smaller of the table's own budget and the console width."""

    def _fitted_width(self, console: Console, options: ConsoleOptions) -> int:
        return min(options.max_width, console.width)


class IndentAwareFittingTableElement(RecordingTableElement):
    """Subtract the gutter the enclosing containers already consumed."""

    def _fitted_width(self, console: Console, options: ConsoleOptions) -> int:
        consumed = PIN - options.max_width
        return min(options.max_width, max(1, console.width - consumed))


def render_lines(
    body: str, element: type[TableElement] | None, width: int
) -> list[str]:
    """Lay ``body`` out at the prose pin; return its flattened lines."""
    renderable: type[Markdown]
    if element is None:
        renderable = Markdown
    else:
        renderable = type(
            "Variant",
            (Markdown,),
            {"elements": {**Markdown.elements, "table_open": element}},
        )
    console = Console(
        file=StringIO(), width=width, color_system=None, legacy_windows=False
    )
    lines = console.render_lines(
        renderable(body), options=console.options.update(max_width=PIN), pad=False
    )
    return ["".join(segment.text for segment in line).rstrip() for line in lines]


def measure(
    body: str, element: type[TableElement] | None, width: int
) -> tuple[int, int] | str:
    """Return ``(longest_line, over_width_lines)`` or the rendering failure."""
    try:
        lines = render_lines(body, element, width)
    except Exception as exc:
        return f"{type(exc).__name__}: {exc}"
    return (
        max((len(line) for line in lines), default=0),
        sum(1 for line in lines if len(line) > width),
    )


def production_report(body: str, width: int) -> str:
    buffer = StringIO()
    console = Console(
        file=buffer, width=width, color_system=None, legacy_windows=False
    )
    try:
        production_render(body, console)
    except Exception as exc:
        return f"CRASH {type(exc).__name__}: {exc}"
    return f"max_len={max((len(line) for line in buffer.getvalue().split(chr(10))), default=0)}"


def main() -> None:
    for name, body in CASES.items():
        for width in (80, 40):
            print(f"=== {name} (console {width}, pin {PIN}) ===")
            print(f"  production renderer : {production_report(body, width)}")
            for label, element in (
                ("plain Markdown      ", None),
                ("min formula         ", MinFittingTableElement),
                ("indent-aware formula", IndentAwareFittingTableElement),
            ):
                result = measure(body, element, width)
                if isinstance(result, str):
                    print(f"  {label}: ERROR {result}")
                else:
                    print(f"  {label}: max_len={result[0]} over={result[1]}")
            print(f"  min budget          : {MinFittingTableElement.last}")
            print(f"  indent-aware budget : {IndentAwareFittingTableElement.last}")


if __name__ == "__main__":
    main()
