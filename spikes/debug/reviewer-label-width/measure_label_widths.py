"""Measure how ActionTree sizes, crops, and scrolls one long action label.

Answers the three questions the reviewer width slice depends on:

1. How many cells a row's guides consume at a given depth.
2. Whether an over-long label widens ``virtual_size`` (raising a horizontal
   scrollbar) or is cropped at the widget edge.
3. Whether ``render_label`` is consulted by ``get_label_width``, so a single
   override keeps layout and painting in agreement.
"""

from __future__ import annotations

import asyncio

from textual.app import App, ComposeResult

from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import ActionTree

LONG_LABEL = "[ ] CREATE – " + "lorem ipsum dolor sit amet " * 12


class Probe(App):
    CSS = "ActionTree { width: 100%; height: 1fr; }"

    def compose(self) -> ComposeResult:
        yield ActionTree("Probe")


async def measure(width: int, height: int) -> None:
    app = Probe()
    async with app.run_test(size=(width, height)) as pilot:
        tree = app.query_one(ActionTree)
        tree.show_root = False
        section = tree.root.add("Action Plan")
        leaf = section.add_leaf(LONG_LABEL)
        # A child is created collapsed, so the leaf only acquires a line once
        # its section is expanded — the same step the reviewer performs on mount.
        section.expand()
        await pilot.pause()
        await pilot.pause()

        print(f"--- terminal {width}x{height} ---")
        index = leaf.line
        if index < 0:
            print("leaf has no rendered line")
            print(f"tree line count            {len(tree._tree_lines)}")
            print()
            return

        lines = tree._tree_lines
        frame = lines[index]
        guide_cells = frame._get_guide_width(tree.guide_depth, tree.show_root)
        strip = tree.render_line(index)

        print(f"tree.size                  {tree.size}")
        print(f"tree.content_size          {tree.content_size}")
        print(f"tree.virtual_size          {tree.virtual_size}")
        print(f"scrollable content region  {tree.scrollable_content_region}")
        print(f"leaf line index            {index}")
        print(f"leaf path length           {len(frame.path)}")
        print(f"guide cells                {guide_cells}")
        print(f"get_label_width(leaf)      {tree.get_label_width(leaf)}")
        print(f"label text chars           {len(LONG_LABEL)}")
        print(f"rendered strip cells       {strip.cell_length}")
        print(f"tree line count            {len(lines)}")
        print(f"scrollbar size horizontal  {tree.scrollbar_size_horizontal}")
        print(
            "scrollbars                 "
            f"x={tree.show_horizontal_scrollbar} y={tree.show_vertical_scrollbar}"
        )
        print(f"max_scroll_x               {tree.max_scroll_x}")
        print(f"max_scroll_y               {tree.max_scroll_y}")
        print()


async def main() -> None:
    for width, height in ((80, 24), (120, 24), (40, 24)):
        await measure(width, height)


if __name__ == "__main__":
    asyncio.run(main())
