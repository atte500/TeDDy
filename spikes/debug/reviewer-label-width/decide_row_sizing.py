"""Decide how ActionTree should size an action row to its pane.

Settles the one design fork the reviewer row-sizing slice cannot guess:

* How many cells a row may occupy once the pane padding is excluded.
* Whether truncating inside ``render_label`` keeps ``virtual_size`` inside the
  pane, and whether that survives a resize.
* Whether relabelling a node bakes a fitting row and repaints without a manual
  cache clear.
* What Rich's ``Text.truncate`` does to markup spans and to the ellipsis cell.
"""

from __future__ import annotations

import asyncio
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult

from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
    PANEL_INSET,
    ActionTree,
    build_tui_css,
)

SUMMARY = "lorem ipsum dolor sit amet consectetur adipiscing elit sed do eiusmod tempor"

# Selection prefix, action type, and the en dash separator: the cells a row
# spends before its summary starts. Every character here is one cell wide.
ROW_OVERHEAD = len("[ ] CREATE – ")

# The row the reviewer renders today: a 60-character summary cap, ellipsis
# included, plus the overhead the cap never accounted for.
TODAY_ROW = "[ ] CREATE – " + SUMMARY[:57] + "..."

MARKER = " *modified"


def probe_rich_truncate() -> None:
    """Report what Rich's truncate does to markup spans and to the ellipsis."""
    label = Text.from_markup("[blue][RUNNING] CREATE – " + SUMMARY)
    full_cells = label.cell_len
    label.truncate(24, overflow="ellipsis")
    print("== rich Text.truncate ==")
    print(f"from_markup cell_len   {full_cells}")
    print(f"truncated plain        {label.plain!r}")
    print(f"truncated cell_len     {label.cell_len}")
    print(f"span count             {len(label.spans)}")
    print()


def _edges_to_root(node: Any) -> int:
    """Number of parent hops from ``node`` up to the invisible tree root."""
    depth = 0
    current = node
    while current.parent is not None:
        depth += 1
        current = current.parent
    return depth


def available_cells(tree: ActionTree, node: Any) -> int:
    """Cells a row's label may occupy without widening the virtual canvas.

    Layout and paint agree only while ``get_label_width + guides`` stays at or
    below the padding-excluded pane width, so the guide prefix and a visible
    vertical scrollbar are both subtracted here.
    """
    guides = max(0, _edges_to_root(node) - 1) * tree.guide_depth
    scrollbar = tree.scrollbar_size_vertical if tree.show_vertical_scrollbar else 0
    return max(0, tree.content_size.width - guides - scrollbar)


class TruncatingTree(ActionTree):
    """Approach A: truncate at paint and layout time, with no relabel pass."""

    def render_label(self, node: Any, base_style: Any, style: Any) -> Text:
        label = super().render_label(node, base_style, style)
        budget = available_cells(self, node)
        if budget and label.cell_len > budget:
            label.truncate(budget, overflow="ellipsis")
        return label


class GeometryApp(App):
    """Mount one tree under the reviewer's real left-pane stylesheet rule."""

    CSS = build_tui_css(PANEL_INSET)

    def __init__(self, tree_cls: type[ActionTree]) -> None:
        super().__init__()
        self._tree_cls = tree_cls

    def compose(self) -> ComposeResult:
        yield self._tree_cls("Action Plan", id="left-pane")


def report(tree: ActionTree, leaf: Any, title: str) -> None:
    """Print the sizing facts that decide the design."""
    print(f"== {title} ==")
    print(f"tree.size                 {tree.size}")
    print(f"tree.content_size         {tree.content_size}")
    print(f"tree.virtual_size         {tree.virtual_size}")
    print(f"horizontal scrollbar      {tree.show_horizontal_scrollbar}")
    print(
        "vertical scrollbar        "
        f"{tree.show_vertical_scrollbar} ({tree.scrollbar_size_vertical} cells)"
    )
    print(f"available cells           {available_cells(tree, leaf)}")
    if leaf.line < 0:
        print("leaf has no line")
        print()
        return
    print(f"leaf label cells          {tree.get_label_width(leaf)}")
    strip = tree.render_line(leaf.line)
    print(f"strip cells               {strip.cell_length}")
    print(f"strip text                {strip.text.strip()!r}")
    print()


def relabel_preserving_marker(tree: ActionTree, leaf: Any) -> None:
    """Approach B: bake a fitting row, keeping the modified marker intact.

    The summary budget is the pane budget minus the fixed overhead; the marker
    is reserved first, so a long description shortens the summary rather than
    silently dropping the only visual cue that the action was edited.
    """
    budget = available_cells(tree, leaf)
    summary_budget = max(0, budget - ROW_OVERHEAD - len(MARKER))
    summary = SUMMARY[:summary_budget] if summary_budget else ""
    row = f"[ ] CREATE – {summary}{MARKER}"
    print(f"relabel budget            {budget}")
    print(f"relabel summary budget    {summary_budget}")
    print(f"relabel row chars         {len(row)}")
    leaf.label = row
    tree.refresh(layout=True)


async def run(
    tree_cls: type[ActionTree],
    width: int,
    height: int,
    title: str,
    relabel: Any = None,
    resize_to: tuple[int, int] | None = None,
) -> None:
    app = GeometryApp(tree_cls)
    async with app.run_test(size=(width, height)) as pilot:
        tree = app.query_one(ActionTree)
        tree.show_root = False
        section = tree.root.add("Action Plan")
        leaf = section.add_leaf(TODAY_ROW)
        section.expand()
        await pilot.pause()
        await pilot.pause()
        report(tree, leaf, f"{title} @ {width}x{height}")

        if relabel is not None:
            relabel(tree, leaf)
            await pilot.pause()
            await pilot.pause()
            report(tree, leaf, f"{title} after relabel @ {width}x{height}")

        if resize_to is None:
            return
        if not hasattr(pilot, "resize_terminal"):
            print("pilot.resize_terminal unavailable\n")
            return
        await pilot.resize_terminal(*resize_to)
        await pilot.pause()
        await pilot.pause()
        report(tree, leaf, f"{title} after resize to {resize_to}")

        if relabel is not None:
            relabel(tree, leaf)
            await pilot.pause()
            await pilot.pause()
            report(tree, leaf, f"{title} after relabel post-resize")


async def main() -> None:
    probe_rich_truncate()
    for width in (120, 80, 60):
        await run(ActionTree, width, 24, "today's row")
    for width in (120, 80, 60):
        await run(TruncatingTree, width, 24, "approach A: render_label truncation")
    await run(
        ActionTree,
        120,
        24,
        "approach B: relabel",
        relabel=relabel_preserving_marker,
        resize_to=(60, 24),
    )


if __name__ == "__main__":
    asyncio.run(main())
