"""Play with the marquee reveal: the focused row scrolls inside a fixed width.

    uv run python spikes/prototypes/reviewer-labels/marquee_reveal.py

Keys: up/down move the cursor, p toggles the pinned-type variant, s pauses the
scroll, q quits. --frames prints measured rows at 120, 80 and 60 columns instead
of mounting the UI.

Why the marquee works where a widened canvas failed: the canvas never widens. A
long row is cut to its budget at paint time, so virtual_size stays at the pane
width and no horizontal scrollbar can appear, and the text moves through that
window instead of the window moving over the text.

Three engine facts are measured, not assumed:

* Text.divide([offset]) splits at a cell offset and keeps the spans, so a
  windowed row keeps its status colour.
* render_label runs at both measure and paint time, so one override governs the
  row and the layout together.
* A row whose label is unchanged repaints only when that label is re-assigned.
  Tree.refresh_line, Tree.refresh_lines and Tree.refresh all leave it painted as
  it was.
* Tree.render_label copies the node's own label before styling it, so a cut
  applied there cannot corrupt what the node stores.
* A row has no line until the tree builds them, and move_cursor on a line-less
  node moves nowhere, so the opening cursor move waits for one refresh.
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical

from teddy_executor.adapters.inbound.textual_plan_reviewer_execution import (
    resolve_action_parameters,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
    PANEL_INSET,
    ActionTree,
    DetailItem,
    ParameterDetail,
    build_tui_css,
)
from teddy_executor.core.domain.models.plan import ActionData, ExecutionStatus

SEPARATOR = " – "
MODIFIED_MARKER = " *modified"

# Reserved unconditionally: the vertical scrollbar is two cells, and the canvas
# is sized in one pass, so gating the reserve on a visible scrollbar would let a
# height-only resize leave every row two cells too wide.
SCROLLBAR_RESERVE = 2

DEFAULT_WIDTHS = (120, 80, 60)

LONG_DESCRIPTION = (
    "Create the session-scoped web content cache adapter with an atomic write "
    "and a locked merge so concurrent fetches cannot drop each other's entry"
)
EDIT_DESCRIPTION = (
    "Short-circuit the parameter-selection router on the description row so it "
    "notifies instead of writing the summary into a parameter map"
)


@dataclass(frozen=True)
class Knobs:
    """The scroll's own tuning: how fast, how far, and how long it rests."""

    tick_ms: int = 220
    step: int = 4
    dwell_ticks: int = 8
    pinned: bool = False


def edges_to_root(node: Any) -> int:
    """Number of parent hops from node up to the invisible tree root."""
    depth = 0
    current = node
    while current.parent is not None:
        depth += 1
        current = current.parent
    return depth


def row_label_budget(tree: ActionTree, node: Any) -> int:
    """Cells a row's label may occupy without widening the virtual canvas."""
    guides = max(0, edges_to_root(node) - 1) * tree.guide_depth
    return max(0, tree.content_size.width - guides - SCROLLBAR_RESERVE)


def raw_label_cells(tree: Any, node: Any) -> int:
    """The row's full width, measured with the window and the cut both off.

    Clearing only the offset is not enough: the cut still applies, so a long row
    measures its budget, the scroll length comes out zero, and the marquee sits
    still while appearing correctly wired.
    """
    tree.measuring_raw = True
    try:
        return tree.get_label_width(node)
    finally:
        tree.measuring_raw = False


def identity_text(node: Any) -> str:
    """The row's own leading identity, as it is painted before any scroll."""
    label = node.label
    text = Text.from_markup(label) if isinstance(label, str) else label.copy()
    index = text.plain.find(SEPARATOR)
    if index < 0:
        return text.plain
    return text.plain[: index + len(SEPARATOR)]


def identity_cells(node: Any) -> int:
    """Cells the pinned type prefix spends, so the summary window shrinks by it."""
    identity = identity_text(node)
    if SEPARATOR not in identity:
        return 0
    return Text(identity).cell_len


class MarqueeTree(ActionTree):
    """Window the cursor's row inside its budget; the label itself never moves."""

    def __init__(self, label: str, **kwargs: Any) -> None:
        super().__init__(label, **kwargs)
        # Tree is a ScrollView and already owns scroll_offset, so the marquee
        # carries its own name.
        self.marquee_offset = 0
        self.pinned_type = False
        self.measuring_raw = False

    def render_label(self, node: Any, base_style: Any, style: Any) -> Text:
        drawn = super().render_label(node, base_style, style)
        if self.measuring_raw:
            return drawn
        budget = row_label_budget(self, node)
        if budget <= 0:
            # Zero means the pane has not been laid out yet; a zero-width cut
            # would erase every row.
            return drawn
        if node is self.cursor_node and self.marquee_offset:
            drawn = self._window(drawn, budget)
        if drawn.cell_len > budget:
            drawn.truncate(budget, overflow="ellipsis")
        return drawn

    def _window(self, drawn: Text, budget: int) -> Text:
        """Cut the row at the marquee offset, pinning the type when asked."""
        if not self.pinned_type:
            return self._scroll(drawn, self.marquee_offset)
        index = drawn.plain.find(SEPARATOR)
        if index < 0:
            return self._scroll(drawn, self.marquee_offset)
        split = index + len(SEPARATOR)
        parts = drawn.divide([split]) if 0 < split < drawn.cell_len else [drawn]
        if len(parts) < 2:
            return drawn
        identity, rest = parts[0], parts[-1]
        return identity + self._scroll(rest, self.marquee_offset)

    @staticmethod
    def _scroll(text: Text, offset: int) -> Text:
        """Drop offset cells from the front, keeping the surviving spans."""
        if offset <= 0 or offset >= text.cell_len:
            return text
        return text.divide([offset])[-1]


def build_actions() -> list[ActionData]:
    """The four rows the reviewer shows: long, modified, plain, executed."""
    return [
        ActionData(
            type="CREATE",
            params={
                "path": (
                    "src/teddy_executor/adapters/outbound/"
                    "web_content_cache_adapter.py"
                ),
                "overwrite": False,
            },
            description=LONG_DESCRIPTION,
        ),
        ActionData(
            type="EDIT",
            params={
                "path": (
                    "src/teddy_executor/adapters/inbound/"
                    "textual_plan_reviewer_logic.py"
                ),
                "match_all": False,
            },
            description=EDIT_DESCRIPTION,
            modified=True,
            modified_fields=["path"],
        ),
        ActionData(
            type="READ",
            params={"resource": "docs/project/PROJECT.md"},
            description="Read the project dashboard before planning the slice",
        ),
        ActionData(
            type="EXECUTE",
            params={"command": "make test", "allow_failure": False},
            description="Run the full test suite",
            executed=True,
            state=ExecutionStatus.SUCCESS,
        ),
    ]


def format_row_label(action: ActionData) -> str:
    """The uncapped row, so the marquee has something to scroll."""
    summary = action.description or str(
        action.params.get("path")
        or action.params.get("resource")
        or action.params.get("command", "")
    )
    type_str = action.type.value if hasattr(action.type, "value") else str(action.type)
    if action.executed:
        colour = "green" if action.state.value == "SUCCESS" else "red"
        return f"[{colour}][{action.state.value}] {type_str}{SEPARATOR}{summary}[/]"
    prefix = "[✓]" if action.selected else "[ ]"
    label = f"{prefix} {type_str}{SEPARATOR}{summary}"
    if action.modified:
        label += MODIFIED_MARKER
    return label


class MarqueeApp(App[None]):
    """The reviewer's two panes, with the focused row scrolling in place."""

    CSS = build_tui_css(PANEL_INSET)

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("p", "toggle_pinned", "Pin type"),
        Binding("s", "toggle_scroll", "Pause"),
    ]

    def __init__(self, actions: list[ActionData], knobs: Knobs) -> None:
        super().__init__()
        self.actions = actions
        self.knobs = knobs
        self.paused = False
        self._direction = 1
        self._hold = knobs.dwell_ticks
        self._scrolled_node: Any = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="main-container"):
            with Vertical(id="left-pane"):
                yield MarqueeTree("Plan", id="left-tree")
            with Vertical(id="right-pane"):
                yield ParameterDetail()

    def on_mount(self) -> None:
        tree = self.query_one(MarqueeTree)
        tree.show_root = False
        tree.root.expand()
        tree.pinned_type = self.knobs.pinned
        section = tree.root.add("[bold]Action Plan[/]")
        for action in self.actions:
            section.add_leaf(format_row_label(action), data=action)
        section.expand()
        tree.focus()
        self.set_interval(self.knobs.tick_ms / 1000, self._tick)
        # A row has no line until the tree builds them, and move_cursor on a
        # line-less node moves nowhere: moving here leaves the cursor on the
        # section row, whose 13 cells are "Action Plan" plus the expand icon, so
        # every tick measures a row that cannot scroll.
        self.call_after_refresh(self._focus_action, section.children[0])

    def _focus_action(self, node: Any) -> None:
        """Park the cursor on an action once its row exists."""
        tree = self.query_one(MarqueeTree)
        tree.move_cursor(node)
        self._update_detail(node)
        self._reset_marquee(repaint=False)

    def on_tree_node_highlighted(self, event: Any) -> None:
        if getattr(event.node.tree, "id", None) != "left-tree":
            return
        self._update_detail(event.node)
        self._reset_marquee(repaint=True)

    def _update_detail(self, node: Any) -> None:
        action = getattr(node, "data", None)
        try:
            pane = self.query_one(ParameterDetail)
        except Exception:
            return
        pane.clear()
        if not isinstance(action, ActionData):
            return
        for key, value in resolve_action_parameters(action).items():
            pane.append(DetailItem(key, str(value)))

    def _reset_marquee(self, repaint: bool) -> None:
        tree = self.query_one(MarqueeTree)
        previous, self._scrolled_node = self._scrolled_node, tree.cursor_node
        tree.marquee_offset = 0
        self._direction = 1
        self._hold = self.knobs.dwell_ticks
        if repaint:
            for node in (previous, tree.cursor_node):
                self._repaint(tree, node)

    def _tick(self) -> None:
        if self.paused:
            return
        tree = self.query_one(MarqueeTree)
        node = tree.cursor_node
        if node is None:
            return

        limit = row_label_budget(tree, node)
        if limit <= 0:
            return
        pinned = identity_cells(node) if tree.pinned_type else 0
        available = max(1, limit - pinned)
        max_offset = max(0, raw_label_cells(tree, node) - available)
        if max_offset <= 0:
            return
        if self._hold > 0:
            self._hold -= 1
            return

        target = tree.marquee_offset + self._direction * self.knobs.step
        if target >= max_offset:
            target = max_offset
            self._direction = -1
            self._hold = self.knobs.dwell_ticks
        elif target <= 0:
            target = 0
            self._direction = 1
            self._hold = self.knobs.dwell_ticks
        if target == tree.marquee_offset:
            return
        tree.marquee_offset = target
        self._repaint(tree, node)

    def _repaint(self, tree: Any, node: Any) -> None:
        """Re-assign the unchanged label: the only handle that redraws a row.

        The tree's own line refreshes all leave an unchanged label painted as it
        was, because the line cache only rebuilds on a label assignment.
        """
        if node is None:
            return
        node.set_label(node.label)

    def action_toggle_pinned(self) -> None:
        tree = self.query_one(MarqueeTree)
        tree.pinned_type = not tree.pinned_type
        self._reset_marquee(repaint=True)
        self.notify(
            "type pinned, summary scrolls"
            if tree.pinned_type
            else "whole row scrolls",
            timeout=2,
        )

    def action_toggle_scroll(self) -> None:
        self.paused = not self.paused
        self.notify("paused" if self.paused else "scrolling", timeout=2)


def painted(app: Any) -> list[str]:
    """The screen as the terminal receives it, one string per row."""
    return [strip.text for strip in app.screen._compositor.render_strips()]


def row_index_for(rows: list[str], needle: str) -> int:
    """Index of the painted row carrying ``needle``, or -1 when none does."""
    return next((index for index, row in enumerate(rows) if needle in row), -1)


async def render_frames(knobs: Knobs, widths: tuple[int, ...], height: int) -> None:
    """Print measured rows per variant and width, for the record."""
    for pinned in (False, True):
        for width in widths:
            app = MarqueeApp(build_actions(), knobs)
            async with app.run_test(size=(width, height)) as pilot:
                await pilot.pause()
                await pilot.pause()
                app.paused = True
                tree = app.query_one(MarqueeTree)
                tree.pinned_type = pinned
                node = tree.cursor_node
                limit = row_label_budget(tree, node)
                pinned_cells = identity_cells(node) if pinned else 0
                available = max(1, limit - pinned_cells)
                max_offset = max(0, raw_label_cells(tree, node) - available)

                print(
                    "== "
                    f"{'pinned-type' if pinned else 'whole-row'} {width}x{height} =="
                )
                print(
                    f"   content {tree.content_size.width} | budget {limit}"
                    f" | pinned {pinned_cells} | raw {raw_label_cells(tree, node)}"
                    f" | max offset {max_offset}"
                )
                print(f"   focus {type(getattr(node, 'data', None)).__name__}")
                identity = identity_text(node)
                row_index: int | None = None
                for offset in sorted({0, max_offset // 2, max_offset}):
                    tree.marquee_offset = offset
                    app._repaint(tree, node)
                    await pilot.pause()
                    await pilot.pause()
                    rows = painted(app)
                    if row_index is None:
                        # Resolved once, at rest: a whole-row scroll past the
                        # separator leaves no separator on the row, so matching
                        # content at every offset reports the next action.
                        row_index = row_index_for(rows, identity)
                    row = (
                        rows[row_index].strip()
                        if 0 <= row_index < len(rows)
                        else "<row not painted>"
                    )
                    print(
                        f"   offset {offset:>3} | virtual {tree.virtual_size.width}"
                        f" | hscroll {tree.show_horizontal_scrollbar}"
                        f" | {row[:118]}"
                    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--frames",
        action="store_true",
        help="print measured rows at the chosen widths instead of mounting",
    )
    parser.add_argument(
        "--width",
        type=int,
        action="append",
        help="frame-mode width, repeatable (default 120, 80, 60)",
    )
    parser.add_argument("--height", type=int, default=26)
    parser.add_argument("--tick", type=int, default=220, help="milliseconds per step")
    parser.add_argument("--step", type=int, default=4, help="cells per step")
    parser.add_argument(
        "--dwell", type=int, default=8, help="ticks resting at each end"
    )
    parser.add_argument(
        "--pinned", action="store_true", help="start with the type prefix pinned"
    )
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    knobs = Knobs(
        tick_ms=args.tick,
        step=args.step,
        dwell_ticks=args.dwell,
        pinned=args.pinned,
    )
    if args.frames:
        await render_frames(knobs, tuple(args.width or DEFAULT_WIDTHS), args.height)
        return
    await MarqueeApp(build_actions(), knobs).run_async()


if __name__ == "__main__":
    asyncio.run(main())
