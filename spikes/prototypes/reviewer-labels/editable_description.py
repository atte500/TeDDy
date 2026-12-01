"""Play with the description row in the reviewer's right pane.

    uv run python spikes/prototypes/reviewer-labels/editable_description.py
    uv run python spikes/prototypes/reviewer-labels/editable_description.py --frames
    uv run python spikes/prototypes/reviewer-labels/editable_description.py --wiring

Keys: up/down move the cursor, e edit the focused action's description, r
revert it, q quits.

The row is an ordinary keyed entry appended *after* resolve_action_parameters
returns, so it is the last item even for an executed action, whose status rows
the resolver appends itself.

Three wiring facts are measured, not assumed:

* ``_apply_param_edit`` writes ``action.params[key]``, while the row label reads
  ``action.description``, so routing this key through the generic parameter path
  is a silent no-op.
* ``handle_revert`` restores ``action.params`` only, so an edited description
  survives a revert that clears the modified marker.
* ``handle_list_view_selected`` routes a long value through ``launch_editor``,
  which owns its own temp file and returns the edited text, so nothing harvests
  through ``pending_temp_file`` on this route.

One framework rule this file learned the hard way: an ``App`` or widget subclass
may only introduce attribute names Textual does not already claim. ``_nodes`` is
the DOM registry, so shadowing it makes ``query_one`` raise NoMatches and
shutdown crash on ``_clear``; the action-node map here is ``_action_nodes``.
"""

from __future__ import annotations

import argparse
import asyncio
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

DESCRIPTION_KEY = "description"
MODIFIED_MARKER = " *modified"
SEPARATOR = " – "

# Reserved unconditionally: the vertical scrollbar is two cells and the canvas is
# sized in one pass, so gating the reserve on a visible scrollbar would let a
# height-only resize leave every row two cells too wide.
SCROLLBAR_RESERVE = 2

DEFAULT_WIDTHS = (120, 80, 60)

LONG_DESCRIPTION = (
    "Create the session-scoped web content cache adapter with an atomic write "
    "and a locked merge so concurrent fetches cannot drop each other's entry"
)


def resolve_parameters_with_description(action: ActionData) -> dict[str, Any]:
    """The action's parameters, with its description appended last.

    Appending after the resolver returns is what keeps the row last for an
    executed action, whose ``status`` and ``failed_command`` rows the resolver
    adds itself.
    """
    rows = resolve_action_parameters(action)
    if action.description:
        rows[DESCRIPTION_KEY] = action.description
    return rows


def apply_description_edit(action: ActionData, new_value: str) -> None:
    """Write the description where the row label reads it.

    The generic parameter path would write ``action.params["description"]``,
    which no label reads, so the row would appear to accept an edit and change
    nothing.
    """
    action.description = new_value
    action.modified = True
    if DESCRIPTION_KEY not in action.modified_fields:
        action.modified_fields.append(DESCRIPTION_KEY)


def revert_description(action: ActionData) -> None:
    """Restore the description the action was mounted with.

    ``handle_revert`` restores ``action.params`` only, so the marker would clear
    while the edited text stayed in place, telling the reviewer the action is
    pristine when it is not.
    """
    action.description = getattr(action, "_original_description", action.description)
    if DESCRIPTION_KEY in action.modified_fields:
        action.modified_fields.remove(DESCRIPTION_KEY)
    if not action.modified_fields:
        action.modified = False


def row_label(action: ActionData) -> str:
    """The row's text, uncapped: the tree cuts it at paint time."""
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


def edges_to_root(node: Any) -> int:
    """Number of parent hops from node up to the invisible tree root."""
    depth = 0
    current = node
    while current.parent is not None:
        depth += 1
        current = current.parent
    return depth


def row_budget(tree: ActionTree, node: Any) -> int:
    """Cells a row's label may occupy without widening the virtual canvas."""
    guides = max(0, edges_to_root(node) - 1) * tree.guide_depth
    return max(0, tree.content_size.width - guides - SCROLLBAR_RESERVE)


def identity_cells(drawn: Text) -> int:
    """Cells the type prefix spends before the summary begins."""
    index = drawn.plain.find(SEPARATOR)
    if index < 0:
        return 0
    return Text(drawn.plain[: index + len(SEPARATOR)]).cell_len


class TruncatingTree(ActionTree):
    """Cut every row at its budget, keeping a modified row's marker visible.

    The marker sits at the row's tail, so a plain cut removes it and an edited
    action would read as untouched. It is reserved only while at least one
    summary character survives beside the ellipsis, because below that floor the
    summary is what identifies the action and the cells belong to it.
    """

    def render_label(self, node: Any, base_style: Any, style: Any) -> Text:
        drawn = super().render_label(node, base_style, style)
        budget = row_budget(self, node)
        if not budget or drawn.cell_len <= budget:
            return drawn
        if drawn.plain.endswith(MODIFIED_MARKER):
            reserve = len(MODIFIED_MARKER)
            if budget - reserve >= identity_cells(drawn) + 9:
                head = drawn.divide([drawn.cell_len - reserve])[0]
                head.truncate(budget - reserve, overflow="ellipsis")
                return head.append(MODIFIED_MARKER)
        drawn.truncate(budget, overflow="ellipsis")
        return drawn


def build_actions() -> list[ActionData]:
    """Three rows covering pending, modified, and already-executed states."""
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
                    "textual_plan_reviewer_helpers.py"
                ),
                "match_all": False,
            },
            description="Re-admit the description as the last right-pane row",
        ),
        ActionData(
            type="EXECUTE",
            params={"command": "make test", "allow_failure": False},
            description="Run the full test suite",
            executed=True,
            state=ExecutionStatus.SUCCESS,
        ),
    ]


def focused_action(app: Any) -> ActionData | None:
    """The action whose row the tree cursor rests on, if it rests on one."""
    node = app.query_one(TruncatingTree).cursor_node
    data = getattr(node, "data", None)
    return data if isinstance(data, ActionData) else None


def pane_keys(app: Any) -> list[str]:
    """The right pane's rows, in render order, by their key."""
    pane = app.query_one(ParameterDetail)
    return [str(item.data["key"]) for item in pane.children]


def pane_rows(app: Any) -> list[str]:
    """The right pane's rows as the reviewer reads them."""
    pane = app.query_one(ParameterDetail)
    return [
        f"{item.data['key']}: {item.data['display_val']}" for item in pane.children
    ]


def _focused_row_text(tree: Any) -> str:
    """The focused row as painted, or empty text when it has no line yet."""
    node = tree.cursor_node
    if node is None or node.line < 0:
        return ""
    return tree.render_line(node.line).text.strip()


def _node_label_text(node: Any) -> str:
    """The label the node stores, before the tree cut it to the pane."""
    label = getattr(node, "_label", None)
    if isinstance(label, Text):
        return label.plain
    return str(label)


class EditableDescriptionApp(App[None]):
    """The reviewer's two panes, with the description editable and last."""

    CSS = build_tui_css(PANEL_INSET)

    BINDINGS = [
        Binding("q", "quit", "Quit"),
        Binding("e", "edit_description", "Edit description"),
        Binding("r", "revert", "Revert"),
    ]

    def __init__(self, actions: list[ActionData]) -> None:
        super().__init__()
        self.actions = actions
        # `_nodes` is Textual's own DOM registry: shadowing it makes `query_one`
        # raise NoMatches and shutdown crash on `_clear`.
        self._action_nodes: dict[int, Any] = {}

    def compose(self) -> ComposeResult:
        with Horizontal(id="main-container"):
            with Vertical(id="left-pane"):
                yield TruncatingTree("Plan", id="left-tree")
            with Vertical(id="right-pane"):
                yield ParameterDetail()

    def on_mount(self) -> None:
        tree = self.query_one(TruncatingTree)
        tree.show_root = False
        tree.root.expand()
        section = tree.root.add("[bold]Action Plan[/]")
        for action in self.actions:
            action._original_description = action.description
            if not hasattr(action, "_original_params"):
                action._original_params = action.params.copy()
            self._action_nodes[id(action)] = section.add_leaf(
                row_label(action), data=action
            )
        section.expand()
        tree.focus()
        # A row has no line until the tree builds them, and move_cursor on a
        # line-less node moves nowhere, so the first move waits one refresh.
        self.call_after_refresh(self._focus_first_action, section)

    def _focus_first_action(self, section: Any) -> None:
        if not section.children:
            return
        node = section.children[0]
        self.query_one(TruncatingTree).move_cursor(node)
        self._update_detail(node.data)

    def on_tree_node_highlighted(self, event: Any) -> None:
        if getattr(event.node.tree, "id", None) != "left-tree":
            return
        self._update_detail(event.node.data)

    def _update_detail(self, data: Any) -> None:
        try:
            pane = self.query_one(ParameterDetail)
        except Exception:
            return
        pane.clear()
        if not isinstance(data, ActionData):
            return
        for key, value in resolve_parameters_with_description(data).items():
            pane.append(DetailItem(key, str(value)))

    def _refresh_row(self, action: ActionData) -> None:
        node = self._action_nodes.get(id(action))
        if node is not None:
            node.label = row_label(action)

    def action_edit_description(self) -> None:
        action = focused_action(self)
        if action is None:
            return
        edited = f"{action.description or ''} (edited)".strip()
        apply_description_edit(action, edited)
        self._refresh_row(action)
        self._update_detail(action)
        self.notify("description edited", timeout=3)

    def action_revert(self) -> None:
        action = focused_action(self)
        if action is None:
            return
        revert_description(action)
        self._refresh_row(action)
        self._update_detail(action)
        self.notify("description restored", timeout=3)


def wiring() -> None:
    """Print the generic write and the description write side by side."""

    from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
        _apply_param_edit,
    )

    generic = ActionData(
        type="CREATE", params={"path": "a.py"}, description="Original text"
    )
    generic._original_description = generic.description
    _apply_param_edit(generic, DESCRIPTION_KEY, "Edited text")
    print("== production _apply_param_edit ==")
    print(f"   params[{DESCRIPTION_KEY!r}]   {generic.params.get(DESCRIPTION_KEY)!r}")
    print(f"   description           {generic.description!r}")
    print(f"   label carries edit    {'Edited text' in row_label(generic)}")
    print("   verdict               silent no-op: the map is written, no label reads it")

    fixed = ActionData(
        type="CREATE", params={"path": "a.py"}, description="Original text"
    )
    fixed._original_description = fixed.description
    apply_description_edit(fixed, "Edited text")
    print("== prototype apply_description_edit ==")
    print(f"   description           {fixed.description!r}")
    print(f"   marker in label       {MODIFIED_MARKER in row_label(fixed)}")
    print(f"   label carries edit    {'Edited text' in row_label(fixed)}")
    revert_description(fixed)
    print("== prototype revert_description ==")
    print(f"   description           {fixed.description!r}")
    print(f"   marker in label       {MODIFIED_MARKER in row_label(fixed)}")
    print(f"   modified flag         {fixed.modified}")


async def render_frames(widths: tuple[int, ...], height: int) -> None:
    """Print the pane order and the tree row per width, before and after edits."""
    app = EditableDescriptionApp(build_actions())
    async with app.run_test(size=(widths[0], height)) as pilot:
        await pilot.pause()
        await pilot.pause()
        tree = app.query_one(TruncatingTree)

        for width in widths:
            if width != widths[0]:
                await pilot.resize_terminal(width, height)
                await pilot.pause()
                await pilot.pause()

            action = focused_action(app)
            keys = pane_keys(app)
            rows = pane_rows(app)
            print(f"== {width}x{height} ==")
            print(
                f"   focus {getattr(action, 'type', None)}"
                f" | right-pane rows {len(rows)}"
                f" | content {tree.content_size.width}"
            )
            print(f"   keys  {keys}")
            print(f"   last  {rows[-1][:72]!r}")
            print(f"   description is last {keys[-1] == DESCRIPTION_KEY}")
            if tree.cursor_node is not None and tree.cursor_node.line >= 0:
                line = tree.render_line(tree.cursor_node.line)
                print(f"   tree  {line.text.strip()[:88]}")
            print(
                f"   virtual {tree.virtual_size.width}"
                f" | hscroll {tree.show_horizontal_scrollbar}"
            )

            app.action_edit_description()
            await pilot.pause()
            await pilot.pause()
            edited_rows = pane_rows(app)
            edited_tree = _focused_row_text(tree)
            # The edit lands at the tail of a description far longer than the
            # pane, so asserting on a leading slice would pass whether or not
            # the write reached the mounted surfaces.
            print(f"   edited tail {edited_rows[-1][-32:]!r}")
            print(f"   edit reached pane {'(edited)' in edited_rows[-1]}")
            print(
                "   edit reached label "
                f"{'(edited)' in _node_label_text(tree.cursor_node)}"
            )
            print(f"   marker painted {MODIFIED_MARKER in edited_tree}")

            app.action_revert()
            await pilot.pause()
            await pilot.pause()
            restored_rows = pane_rows(app)
            restored_tree = _focused_row_text(tree)
            print(f"   reverted tail {restored_rows[-1][-32:]!r}")
            print(f"   reverted equals mounted {restored_rows[-1] == rows[-1]}")
            print(
                "   marker cleared "
                f"{MODIFIED_MARKER not in _node_label_text(tree.cursor_node)}"
            )
            print(f"   marker unpainted {MODIFIED_MARKER not in restored_tree}")

        executed = next((action for action in app.actions if action.executed), None)
        if executed is not None:
            node = app._action_nodes.get(id(executed))
            if node is not None:
                tree.move_cursor(node)
                await pilot.pause()
                await pilot.pause()
                executed_keys = pane_keys(app)
                print("== executed action ==")
                print(f"   keys {executed_keys}")
                print(f"   description is last {executed_keys[-1] == DESCRIPTION_KEY}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--frames",
        action="store_true",
        help="print the pane order per width instead of mounting the UI",
    )
    parser.add_argument(
        "--wiring",
        action="store_true",
        help="print the generic write and the description write side by side",
    )
    parser.add_argument(
        "--width",
        type=int,
        action="append",
        help="frame-mode width, repeatable (default 120, 80, 60)",
    )
    parser.add_argument("--height", type=int, default=26)
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    if args.wiring:
        wiring()
        return
    if args.frames:
        await render_frames(tuple(args.width or DEFAULT_WIDTHS), args.height)
        return
    await EditableDescriptionApp(build_actions()).run_async()


if __name__ == "__main__":
    asyncio.run(main())
