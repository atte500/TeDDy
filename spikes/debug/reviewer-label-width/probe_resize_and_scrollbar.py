"""Confirm width-exact row truncation survives a resize and a visible scrollbar.

get_label_width calls render_label, so truncating there keeps virtual_size
inside the pane at mount. Two cases were never measured:

Resize: virtual_size is only recomputed when the tree's line cache is
invalidated, and the relabel experiment showed a stale wide canvas outliving
the change, so a narrowed terminal may keep a phantom horizontal scrollbar.

Vertical scrollbar: both earlier probes reported zero rows of overflow, so the
one cell a visible vertical scrollbar takes was asserted by formula. A budget
that forgets it puts the horizontal scrollbar back on every row.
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

ROW = "[ ] CREATE – " + SUMMARY


def _edges_to_root(node: Any) -> int:
    """Number of parent hops from node up to the invisible tree root."""
    depth = 0
    current = node
    while current.parent is not None:
        depth += 1
        current = current.parent
    return depth


def row_budget(tree: ActionTree, node: Any) -> int:
    """Cells a row's label may occupy without widening the virtual canvas."""
    guides = max(0, _edges_to_root(node) - 1) * tree.guide_depth
    scrollbar = tree.scrollbar_size_vertical if tree.show_vertical_scrollbar else 0
    return max(0, tree.content_size.width - guides - scrollbar)


class TruncatingTree(ActionTree):
    """Approach A: truncate at paint and layout time, with no relabel pass."""

    def render_label(self, node: Any, base_style: Any, style: Any) -> Text:
        label = super().render_label(node, base_style, style)
        budget = row_budget(self, node)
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
    """Print the sizing facts that decide whether a re-measure is owed."""
    strip_text = ""
    if leaf.line >= 0:
        strip_text = tree.render_line(leaf.line).text.strip()
    print(f"== {title} ==")
    print(f"content_size          {tree.content_size}")
    print(f"virtual_size          {tree.virtual_size}")
    print(f"horizontal scrollbar  {tree.show_horizontal_scrollbar}")
    print(f"max_scroll_x          {tree.max_scroll_x}")
    print(
        "vertical scrollbar    "
        f"{tree.show_vertical_scrollbar} ({tree.scrollbar_size_vertical} cells)"
    )
    print(f"max_scroll_y          {tree.max_scroll_y}")
    print(f"row budget            {row_budget(tree, leaf)}")
    print(f"leaf label cells      {tree.get_label_width(leaf)}")
    print(f"strip text            {strip_text!r}")
    print()


async def resize_run() -> None:
    """Measure whether truncation holds across a narrowed and restored pane."""
    app = GeometryApp(TruncatingTree)
    async with app.run_test(size=(120, 24)) as pilot:
        tree = app.query_one(ActionTree)
        tree.show_root = False
        section = tree.root.add("Action Plan")
        leaf = section.add_leaf(ROW)
        section.expand()
        await pilot.pause()
        await pilot.pause()
        report(tree, leaf, "truncating tree at 120x24")

        await pilot.resize_terminal(60, 24)
        await pilot.pause()
        await pilot.pause()
        report(tree, leaf, "same tree after resize to 60x24")

        await pilot.resize_terminal(120, 24)
        await pilot.pause()
        await pilot.pause()
        report(tree, leaf, "same tree after resize back to 120x24")


async def scrollbar_run() -> None:
    """Measure the row budget while a vertical scrollbar is genuinely visible."""
    app = GeometryApp(TruncatingTree)
    async with app.run_test(size=(60, 12)) as pilot:
        tree = app.query_one(ActionTree)
        tree.show_root = False
        section = tree.root.add("Action Plan")
        leaf = section.add_leaf(ROW)
        for index in range(40):
            section.add_leaf(f"[ ] EXECUTE – filler row {index}")
        section.expand()
        await pilot.pause()
        await pilot.pause()
        report(tree, leaf, "truncating tree, 42 rows at 60x12")


async def main() -> None:
    await resize_run()
    await scrollbar_run()


if __name__ == "__main__":
    asyncio.run(main())
