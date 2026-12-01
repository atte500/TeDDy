"""Looks-like prototype of the reviewer layout slice 00-58 specifies.

The geometry probe measured cells; this renders the appearance. Every frame
mounts the shipping widgets, the shipping stylesheet, and the shipping panel
inset, so the gutters and pane proportions are the real ones.

Three shapes are cloned here because the slice's deliverables do not exist yet:

* ``build_row_label`` mirrors ``format_node_label`` with the 60-cell cap removed
  (the slice's ``[MIGRATE]`` step), so the renderer cuts every row itself.
* ``PrototypeTree.render_label`` mirrors the planned ``ActionTree`` override:
  budget-exact truncation with the modified marker's cells reserved first.
* ``detail_rows`` mirrors ``resolve_action_parameters`` with the description
  re-admitted as the first resolved row.

Each Functional Key Unknown is a set of discrete alternatives rendered against
the same plan at the same width, so the verdict compares appearances:

* ``legibility``  - mid-word cut vs whole-word back-off.
* ``marker``      - marker always reserved vs dropped below a width threshold.
* ``description`` - the description row as a parameter / separator section /
  dimmed key / key-less first line.
* ``readonly``     - notify-only guard vs a text tag on the row vs a dimmed
  inert row vs an inline tag on a key-less row, each with the description row
  selected.
* ``expansion``  - the full description reached in the left pane: transient
  child rows under the focused action, a peek strip below the tree, or an
  uncut focused row that scrolls sideways, plus the rejected right-pane row
  as a baseline.

Run ``--scenario all`` to dump every alternative at 120, 80, and 60 columns, or
pass a single knob flag (``--cut``, ``--marker``, ``--description``, ``--cue``,
``--expansion``) to render one tuned frame of your own. Add ``--interactive`` to
mount that frame as a live terminal UI instead of printing it, which is how the
layout is judged by hand: the cursor moves, the panes resize, the strip re-wraps.
"""

from __future__ import annotations

import argparse
import asyncio
import textwrap
from dataclasses import dataclass, replace
from enum import Enum
from typing import Any

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical
from textual.widgets import ContentSwitcher, Footer, Header, Markdown, Static

from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
    TUI_CSS,
    ActionTree,
    DetailItem,
    ParameterDetail,
    RationaleDetail,
)
from teddy_executor.core.domain.models.plan import ActionData, ExecutionStatus, Plan

ELLIPSIS = "\u2026"
MODIFIED_MARKER = " *modified"
DESCRIPTION_DETAIL_KEY = "Description"
DESCRIPTION_RULE = "\u2500" * 24
INLINE_CUE_TAG = "[#888888](read-only)[/]"

# Payload marker for the transient rows a tree expansion inserts, so a cursor
# move removes exactly those rows and nothing else.
EXPANSION_MARKER = "DESCRIPTION_LINE"

# The peek strip's own rules. The strip lives inside the left pane, so the pane
# keeps its real width and inset and only the tree's height shrinks.
PEEK_CSS = """
#peek {
    height: auto;
    max-height: 12;
    color: $text 55%;
}
"""

# The vertical scrollbar's cells, reserved unconditionally: the canvas is sized
# in one pass, so a height-only resize could introduce a scrollbar without
# invalidating the built lines and leave every row two cells too wide.
SCROLLBAR_RESERVE = 2

DEFAULT_WIDTHS = (120, 80, 60)
DEFAULT_HEIGHT = 16

LONG_DESCRIPTION = (
    "Create the session-scoped web content cache adapter with an atomic write "
    "and a locked merge so concurrent fetches cannot drop each other's entry"
)
MODIFIED_DESCRIPTION = (
    "Short-circuit the parameter-selection router on the description row so it "
    "notifies instead of writing the summary into a parameter map"
)


class CutRule(str, Enum):
    """How a row that overflows its budget is cut."""

    MID_WORD = "mid-word"
    WHOLE_WORD = "whole-word"


class MarkerRule(str, Enum):
    """When the modified marker keeps its cells."""

    ALWAYS = "always"
    DROP_BELOW = "drop-below"


class DescriptionStyle(str, Enum):
    """How the description reads in the detail pane."""

    PARAMETER = "parameter"
    SEPARATOR = "separator"
    DIMMED = "dimmed"
    NO_KEY = "no-key"


class ReadOnlyCue(str, Enum):
    """What tells the reviewer the description row cannot be edited."""

    NOTIFY = "notify"
    TAGGED = "tagged"
    INERT = "inert"
    INLINE = "inline"


class ExpansionStyle(str, Enum):
    """Where the full description becomes readable."""

    RIGHT_PANE = "right-pane"
    CHILD_ROWS = "child-rows"
    PEEK_STRIP = "peek-strip"
    H_SCROLL = "h-scroll"


@dataclass(frozen=True)
class Knobs:
    """The four tunable appearance decisions, one per Functional unknown."""

    cut: CutRule = CutRule.MID_WORD
    marker: MarkerRule = MarkerRule.ALWAYS
    marker_threshold: int = 40
    description: DescriptionStyle = DescriptionStyle.PARAMETER
    cue: ReadOnlyCue = ReadOnlyCue.NOTIFY
    expansion: ExpansionStyle = ExpansionStyle.RIGHT_PANE

    def drops_marker(self, budget: int) -> bool:
        """Whether the marker yields its cells to the summary at this budget."""
        return self.marker is MarkerRule.DROP_BELOW and budget < self.marker_threshold


@dataclass(frozen=True)
class Frame:
    """One rendered alternative, tagged with the unknown family it answers."""

    scenario: str
    title: str
    knobs: Knobs
    select: str | None


def style_at_end(text: Text) -> str | None:
    """The style covering the last character, so an appended cell inherits it."""
    end = len(text.plain)
    for span in reversed(text.spans):
        if span.end >= end:
            return span.style
    return None


def edges_to_root(node: Any) -> int:
    """Number of parent hops from ``node`` up to the invisible tree root."""
    depth = 0
    current = node
    while current.parent is not None:
        depth += 1
        current = current.parent
    return depth


def row_label_budget(tree: ActionTree, node: Any) -> int:
    """Cells a row's label may occupy without widening the virtual canvas.

    ``content_size.width`` already excludes the pane inset, so only the guide
    prefix and the scrollbar reserve are subtracted. A zero width means the pane
    has not been laid out yet, and the caller returns the label untouched.
    """
    guides = max(0, edges_to_root(node) - 1) * tree.guide_depth
    return max(0, tree.content_size.width - guides - SCROLLBAR_RESERVE)


def split_marker(label: Text) -> tuple[Text, Text | None]:
    """Separate a trailing modified marker so its cells can be reserved."""
    plain = label.plain
    if not plain.endswith(MODIFIED_MARKER):
        return label, None
    cut = len(plain) - len(MODIFIED_MARKER)
    return label[:cut], label[cut:]


def back_off_to_whole_word(text: Text, budget: int) -> Text:
    """Cut at the last whole word instead of mid-word, keeping one ellipsis.

    A back-off that would discard more than half the budget is refused: at very
    narrow widths the last space sits near the start of the row, and a one-word
    label identifies nothing.
    """
    plain = text.plain
    if not plain.endswith(ELLIPSIS):
        return text
    head = plain[: -len(ELLIPSIS)]
    space = head.rfind(" ")
    if space <= 0:
        return text
    candidate = head[:space].rstrip()
    if len(candidate) < budget // 2:
        return text
    shortened = text[: len(candidate)]
    shortened.append(ELLIPSIS, style=style_at_end(text))
    return shortened


def wrap_description(description: str, width: int) -> list[str]:
    """The description laid out as lines that each fit ``width`` cells.

    A zero width means the pane has not been laid out yet, so the whole
    description is returned unpainted-but-whole rather than wrapped to nothing.
    """
    if width <= 0:
        return [description]
    return textwrap.wrap(description, width=width) or [description]


def row_summary(action: ActionData) -> str:
    """The whole summary, uncapped: the tree owns the only budget."""
    summary = action.description or ""
    if summary:
        return summary
    params = action.params
    if action.type == "MOVE":
        return f"{params.get('source', '')} -> {params.get('destination', '')}"
    return str(params.get("path") or params.get("resource") or params.get("command", ""))


def build_row_label(action: ActionData) -> str:
    """Mirror ``format_node_label`` with the fixed 60-cell cap removed."""
    summary = row_summary(action)
    type_str = action.type.value if hasattr(action.type, "value") else str(action.type)

    if action.state == ExecutionStatus.RUNNING:
        return f"[blue][RUNNING] {type_str} \u2013 {summary}[/]"
    if action.executed:
        color = "green" if action.state.value == "SUCCESS" else "red"
        return f"[{color}][{action.state.value}] {type_str} \u2013 {summary}[/]"
    prefix = "[\u2713]" if action.selected else "[ ]"
    label = f"{prefix} {type_str} \u2013 {summary}"
    if action.modified:
        label += MODIFIED_MARKER
    return label


_PARAM_KEYS: dict[str, list[str]] = {
    "CREATE": ["path", "overwrite"],
    "EDIT": ["path", "match_all", "similarity_threshold"],
    "EXECUTE": ["command", "allow_failure", "background", "timeout", "tail"],
    "READ": ["resource", "lines"],
    "RESEARCH": ["queries"],
    "MOVE": ["source", "destination"],
    "DELETE": ["path", "recursive"],
}

_PARAM_DEFAULTS: dict[str, Any] = {
    "overwrite": False,
    "match_all": False,
    "allow_failure": False,
    "background": False,
    "recursive": False,
    "timeout": 60.0,
    "similarity_threshold": 0.95,
}


def resolved_parameters(action: ActionData) -> dict[str, Any]:
    """Mirror ``resolve_action_parameters`` with ``description`` out of the map."""
    resolved: dict[str, Any] = {}
    for key in _PARAM_KEYS.get(action.type, []):
        val = action.params.get(key)
        if val is None and key in _PARAM_DEFAULTS:
            val = _PARAM_DEFAULTS[key]
        if isinstance(val, list):
            val = ", ".join(map(str, val))
        resolved[key] = val

    if action.executed:
        for hidden_key in ["content", "queries", "command", "edits"]:
            resolved.pop(hidden_key, None)
        log = action.action_log
        if log:
            resolved["status"] = log.status.value
            if log.failed_command:
                resolved["failed_command"] = log.failed_command
    return resolved


def description_key(knobs: Knobs) -> str:
    """The description row's key, shaped by the two cue-carrying knobs."""
    key = DESCRIPTION_DETAIL_KEY
    if knobs.cue is ReadOnlyCue.TAGGED:
        key = f"{key} (read-only)"
    if knobs.description is DescriptionStyle.DIMMED or knobs.cue is ReadOnlyCue.INERT:
        key = f"[#888888]{key}[/]"
    return key


def detail_rows(action: ActionData, knobs: Knobs) -> list[tuple[str, str]]:
    """The detail pane's rows: the description first, then the parameters."""
    rows: list[tuple[str, str]] = []
    if action.description and knobs.expansion is ExpansionStyle.RIGHT_PANE:
        if knobs.cue is ReadOnlyCue.INLINE:
            rows.append(("", f"{INLINE_CUE_TAG} {action.description}"))
        elif knobs.description is DescriptionStyle.SEPARATOR:
            rows.append(("", action.description))
            rows.append(("", DESCRIPTION_RULE))
        elif knobs.description is DescriptionStyle.NO_KEY:
            rows.append(("", action.description))
        else:
            rows.append((description_key(knobs), action.description))

    for key, val in resolved_parameters(action).items():
        rows.append((key, val.value if hasattr(val, "value") else str(val)))
    return rows


def build_actions() -> dict[str, ActionData]:
    """The four rows every frame shows: long, modified, plain, executed."""
    return {
        "long": ActionData(
            type="CREATE",
            params={
                "path": "src/teddy_executor/adapters/outbound/web_content_cache_adapter.py",
                "overwrite": False,
            },
            description=LONG_DESCRIPTION,
        ),
        "modified": ActionData(
            type="EDIT",
            params={
                "path": "src/teddy_executor/adapters/inbound/textual_plan_reviewer_logic.py",
                "match_all": False,
            },
            description=MODIFIED_DESCRIPTION,
            modified=True,
            modified_fields=["path"],
        ),
        "read": ActionData(
            type="READ",
            params={"resource": "docs/project/PROJECT.md"},
            description="Read the project dashboard before planning the slice",
        ),
        "executed": ActionData(
            type="EXECUTE",
            params={"command": "make test", "allow_failure": False},
            description="Run the full test suite",
            executed=True,
            state=ExecutionStatus.SUCCESS,
        ),
    }


class PrototypeTree(ActionTree):
    """``ActionTree`` with the planned budget-exact ``render_label`` override."""

    def __init__(self, label: str, *, knobs: Knobs, **kwargs: Any) -> None:
        super().__init__(label, **kwargs)
        self.knobs = knobs

    def render_label(self, node: Any, base_style: Any, style: Any) -> Text:
        drawn = super().render_label(node, base_style, style)
        if (
            self.knobs.expansion is ExpansionStyle.H_SCROLL
            and node is self.cursor_node
        ):
            return drawn
        budget = row_label_budget(self, node)
        if budget <= 0:
            return drawn

        body, marker = split_marker(drawn)
        if marker is not None and self.knobs.drops_marker(budget):
            marker = None
        available = budget - (marker.cell_len if marker is not None else 0)
        if available <= 0:
            return drawn

        if body.cell_len > available:
            body.truncate(available, overflow="ellipsis")
            if self.knobs.cut is CutRule.WHOLE_WORD:
                body = back_off_to_whole_word(body, available)
        if marker is not None:
            body.append_text(marker)
        return body


class LooksLikeApp(App[None]):
    """The reviewer's two-pane layout over a fixed four-row plan."""

    CSS = TUI_CSS + PEEK_CSS
    BINDINGS = [
        ("s", "noop", "Submit"),
        ("e", "noop", "Editor"),
        ("d", "noop", "Details"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self, actions: dict[str, ActionData], knobs: Knobs, select: str | None):
        super().__init__()
        self.actions = actions
        self.plan = Plan(
            title="Reviewer label prototype",
            rationale="Rendered to judge row appearance, not plan content.",
            actions=list(actions.values()),
        )
        self.knobs = knobs
        self.select = select
        self.last_notice: str | None = None
        self._action_nodes: dict[str, Any] = {}
        self._selected: ActionData | None = None

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Horizontal(id="main-container"):
            if self.knobs.expansion is ExpansionStyle.PEEK_STRIP:
                with Vertical(id="left-pane"):
                    yield PrototypeTree(
                        "Action Plan", id="action-tree", knobs=self.knobs
                    )
                    yield Static("", id="peek")
            else:
                yield PrototypeTree("Action Plan", id="left-pane", knobs=self.knobs)
            with ContentSwitcher(id="right-pane", initial="params-view"):
                yield ParameterDetail(id="params-view")
                rationale_view = RationaleDetail(id="rationale-view")
                rationale_view.can_focus = True
                with rationale_view:
                    yield Markdown("Rationale")
        yield Footer()

    def on_mount(self) -> None:
        tree = self.query_one(PrototypeTree)
        tree.show_root = False
        tree.root.expand()

        context = tree.root.add("[bold]Context[/]", expand=False)
        context.add_leaf("[#888888 italic]System:[/]")
        context.add_leaf("README.md [#888888]12.4k[/]")

        rationale = tree.root.add("[bold]Rationale[/]", expand=True)
        rationale.add_leaf("Summary")
        rationale.add_leaf("Expectation")

        act_root = tree.root.add("[bold]Action Plan[/]", expand=True)
        for name, action in self.actions.items():
            self._action_nodes[name] = act_root.add_leaf(build_row_label(action), data=action)

        if self.select in self._action_nodes:
            self._selected = self.actions[self.select]
            tree.call_after_refresh(tree.move_cursor, self._action_nodes[self.select])
        tree.focus()
        self._show_detail()
        if self.knobs.expansion is ExpansionStyle.PEEK_STRIP:
            self._update_peek(tree.cursor_node)

    def action_noop(self) -> None:
        """Bindings exist so the footer shows the keys a reviewer would press."""

    def node_for(self, name: str | None) -> Any:
        """The tree node holding ``name``'s action, for width measurement."""
        if name is None:
            return None
        return self._action_nodes.get(name)

    def _show_detail(self) -> None:
        pane = self.query_one(ParameterDetail)
        pane.clear()
        if self._selected is None:
            pane.append(DetailItem("", "Select an action below to view details"))
            return
        for key, val in detail_rows(self._selected, self.knobs):
            pane.append(DetailItem(key, val))

    def on_tree_node_highlighted(self, event: Any) -> None:
        """Reveal the whole description of the row the cursor landed on."""
        if self.knobs.expansion is ExpansionStyle.CHILD_ROWS:
            # The rows cannot be inserted while the highlight event is still in
            # flight: adding a row rebuilds the lines the event's node indexes.
            self.call_after_refresh(self._reveal_child_rows, event.node)
        elif self.knobs.expansion is ExpansionStyle.PEEK_STRIP:
            self._update_peek(event.node)

    def _reveal_child_rows(self, node: Any) -> None:
        """Insert the description under ``node`` as wrapped child rows."""
        self._clear_expansion()
        action = node.data
        if not isinstance(action, ActionData) or not action.description:
            return
        tree = self.query_one(PrototypeTree)
        width = row_label_budget(tree, node) - tree.guide_depth
        for line in wrap_description(action.description, width):
            node.add_leaf(
                f"[#888888]{line}[/]", data={"type": EXPANSION_MARKER}
            )
        node.expand()

    def _clear_expansion(self) -> None:
        """Remove the child rows a previous highlight inserted."""
        for parent in self._action_nodes.values():
            inserted = [
                child
                for child in parent.children
                if isinstance(child.data, dict)
                and child.data.get("type") == EXPANSION_MARKER
            ]
            if inserted:
                parent.remove_children()

    def _update_peek(self, node: Any) -> None:
        """Render the focused row's whole description in the strip below the tree."""
        peek = self.query_one("#peek", Static)
        action = getattr(node, "data", None)
        if not isinstance(action, ActionData) or not action.description:
            peek.update("")
            return
        tree = self.query_one(PrototypeTree)
        peek.update(
            "\n".join(wrap_description(action.description, tree.content_size.width))
        )

    def on_resize(self, event: Any) -> None:
        """Re-wrap the strip: a new pane width makes the previous wrap stale."""
        if self.knobs.expansion is ExpansionStyle.PEEK_STRIP:
            # The pane's new width is only readable once the layout settles.
            self.call_after_refresh(self._refresh_peek)

    def _refresh_peek(self) -> None:
        """Re-render the strip for the pane width now in force."""
        self._update_peek(self.query_one(PrototypeTree).cursor_node)

    def focus_description_row(self) -> None:
        """Emulate the guard: select the description row and state it is inert."""
        switcher = self.query_one(ContentSwitcher)
        switcher.current = "params-view"
        pane = self.query_one(ParameterDetail)
        pane.focus()
        if pane.children:
            pane.index = 0
        message = (
            "Description is read-only: edit it in the plan, not here."
            if self.knobs.cue is ReadOnlyCue.TAGGED
            else "Description is read-only and is not an action parameter."
        )
        self.notify(message)
        self.last_notice = message


def ruler(width: int) -> str:
    """A column scale above each frame, so a cut's column is readable."""
    fives = "".join("|" if col % 5 == 0 else "." for col in range(width))
    tens = "".join(
        str((col // 10) % 10) if col % 10 == 0 else " " for col in range(width)
    )
    return f"   |{fives}\n   |{tens}"


def frame_rows(app: App[None]) -> list[str]:
    """The painted screen as one plain-text row per line."""
    strips = app.screen._compositor.render_strips()  # type: ignore[attr-defined]
    rows = [strip.text.rstrip() for strip in strips]
    while rows and not rows[-1]:
        rows.pop()
    return rows


def print_frame(app: LooksLikeApp, title: str, width: int) -> None:
    """Print one frame with the sizing facts that decide the verdict."""
    tree = app.query_one(PrototypeTree)
    node = app.node_for(app.select)
    budget = row_label_budget(tree, node) if node is not None else 0
    row_cells = tree.get_label_width(node) if node is not None else 0
    strip_text = ""
    if node is not None and node.line >= 0:
        strip_text = tree.render_line(node.line).text.strip()

    print(f"=== {title} @ {width} columns ===")
    print(
        f"pane content {tree.content_size.width}"
        f" | row budget {budget}"
        f" | row cells {row_cells}"
        f" | virtual {tree.virtual_size.width}"
        f" | h-scrollbar {tree.show_horizontal_scrollbar}"
    )
    print(f"focus row     {strip_text!r}")
    print(ruler(width))
    rows = frame_rows(app)
    for index, row in enumerate(rows):
        print(f"{index:02d} |{row}")
    if app.last_notice:
        surface = (
            "in frame"
            if app.last_notice in "\n".join(rows)
            else "toast channel, absent from frame"
        )
        print(f"notice ({surface}): {app.last_notice}")

    action = app.actions.get(app.select) if app.select else None
    if (
        action is not None
        and action.description
        and app.knobs.expansion is not ExpansionStyle.RIGHT_PANE
    ):
        # Each family wraps where it paints: child rows lose the guide level
        # AND the scrollbar reserve that `row_label_budget` subtracts, while the
        # strip wraps at the pane's full content width, exactly as
        # `_reveal_child_rows` and `_update_peek` do.
        if app.knobs.expansion is ExpansionStyle.CHILD_ROWS and node is not None:
            wrap_width = row_label_budget(tree, node) - tree.guide_depth
        else:
            wrap_width = tree.content_size.width
        lines = wrap_description(action.description, wrap_width)
        painted = "\n".join(rows)
        print(
            f"description lines {len(lines)}"
            f" | tail painted {lines[-1] in painted}"
            f" | tree height {tree.content_size.height}"
        )
    print()


async def render_frame(
    title: str,
    knobs: Knobs,
    select: str | None,
    width: int,
    height: int,
    readonly: bool,
) -> None:
    """Mount one frame at one size and dump it."""
    app = LooksLikeApp(build_actions(), knobs, select)
    async with app.run_test(size=(width, height)) as pilot:
        await pilot.pause()
        await pilot.pause()
        await pilot.pause()
        if readonly:
            app.focus_description_row()
            await pilot.pause()
            await pilot.pause()
        print_frame(app, title, width)


SCENARIOS: dict[str, list[tuple[str, Knobs, str | None]]] = {
    "legibility": [
        ("A mid-word cut", Knobs(cut=CutRule.MID_WORD), "long"),
        ("B whole-word cut", Knobs(cut=CutRule.WHOLE_WORD), "long"),
    ],
    "marker": [
        ("A marker always reserved", Knobs(marker=MarkerRule.ALWAYS), "modified"),
        (
            "B marker dropped below threshold",
            Knobs(marker=MarkerRule.DROP_BELOW),
            "modified",
        ),
    ],
    "description": [
        (
            "A description as a parameter",
            Knobs(description=DescriptionStyle.PARAMETER),
            "long",
        ),
        ("B description over a rule", Knobs(description=DescriptionStyle.SEPARATOR), "long"),
        ("C dimmed description key", Knobs(description=DescriptionStyle.DIMMED), "long"),
        ("D description with no key", Knobs(description=DescriptionStyle.NO_KEY), "long"),
    ],
    "readonly": [
        ("A notify only", Knobs(cue=ReadOnlyCue.NOTIFY), "long"),
        ("B text tag on the row", Knobs(cue=ReadOnlyCue.TAGGED), "long"),
        ("C dimmed inert row", Knobs(cue=ReadOnlyCue.INERT), "long"),
        (
            "D inline cue on a key-less row",
            Knobs(cue=ReadOnlyCue.INLINE, description=DescriptionStyle.NO_KEY),
            "long",
        ),
    ],
    "expansion": [
        ("A description as tree child rows", Knobs(expansion=ExpansionStyle.CHILD_ROWS), "long"),
        (
            "B description in a peek strip",
            Knobs(expansion=ExpansionStyle.PEEK_STRIP),
            "long",
        ),
        (
            "C focused row scrolls sideways",
            Knobs(expansion=ExpansionStyle.H_SCROLL),
            "long",
        ),
        (
            "D right-pane row (the rejected baseline)",
            Knobs(expansion=ExpansionStyle.RIGHT_PANE),
            "long",
        ),
    ],
}

READONLY_SCENARIOS = frozenset({"readonly"})


def chosen_scenarios(name: str) -> list[str]:
    """Scenario keys to render, in table order."""
    if name == "all":
        return list(SCENARIOS)
    return [name]


def explicit_knob_overrides(args: argparse.Namespace) -> dict[str, Any]:
    """The knob values the caller set, so a default never masks a choice."""
    overrides: dict[str, Any] = {}
    if args.cut:
        overrides["cut"] = CutRule(args.cut)
    if args.marker:
        overrides["marker"] = MarkerRule(args.marker)
    if args.description:
        overrides["description"] = DescriptionStyle(args.description)
    if args.cue:
        overrides["cue"] = ReadOnlyCue(args.cue)
    if args.expansion:
        overrides["expansion"] = ExpansionStyle(args.expansion)
    return overrides


def interactive_knobs(args: argparse.Namespace) -> Knobs:
    """The live app's knobs: the peek strip unless a flag chooses otherwise."""
    overrides = explicit_knob_overrides(args)
    if not overrides:
        return Knobs(expansion=ExpansionStyle.PEEK_STRIP)
    return replace(Knobs(), **overrides)


def resolve_frames(args: argparse.Namespace) -> list[Frame]:
    """Either the scenario's alternatives or one frame of explicit knob values."""
    explicit = explicit_knob_overrides(args)
    overrides: dict[str, Any] = {
        "marker_threshold": args.marker_threshold,
        **explicit,
    }

    if explicit:
        tuned = replace(Knobs(), **overrides)
        return [Frame("tuned", "tuned", tuned, args.select or "long")]

    frames: list[Frame] = []
    for scenario in chosen_scenarios(args.scenario):
        for title, knobs, select in SCENARIOS[scenario]:
            frames.append(
                Frame(scenario, f"{scenario} / {title}", replace(knobs, **overrides), select)
            )
    return frames


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse the runner's knobs."""
    parser = argparse.ArgumentParser(description="Render reviewer row layouts.")
    parser.add_argument(
        "--scenario",
        choices=[*SCENARIOS, "all"],
        default="all",
        help="which unknown family to render",
    )
    parser.add_argument(
        "--width",
        type=int,
        action="append",
        help="terminal width; repeatable (default 120, 80, 60)",
    )
    parser.add_argument("--height", type=int, default=DEFAULT_HEIGHT)
    parser.add_argument("--cut", choices=[rule.value for rule in CutRule])
    parser.add_argument("--marker", choices=[rule.value for rule in MarkerRule])
    parser.add_argument(
        "--description", choices=[style.value for style in DescriptionStyle]
    )
    parser.add_argument("--cue", choices=[cue.value for cue in ReadOnlyCue])
    parser.add_argument(
        "--expansion", choices=[style.value for style in ExpansionStyle]
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="mount the chosen frame as a live terminal UI instead of printing it",
    )
    parser.add_argument(
        "--marker-threshold",
        type=int,
        default=40,
        help="budget below which a drop-below marker yields its cells",
    )
    parser.add_argument(
        "--select",
        choices=["long", "modified", "read", "executed"],
        help="which row parks the cursor and fills the detail pane",
    )
    return parser.parse_args(argv)


async def main(argv: list[str] | None = None) -> None:
    """Render every requested frame, or mount one as a live terminal UI."""
    args = parse_args(argv)
    if args.interactive:
        app = LooksLikeApp(
            build_actions(), interactive_knobs(args), args.select or "long"
        )
        await app.run_async()
        return
    widths = args.width or list(DEFAULT_WIDTHS)
    for frame in resolve_frames(args):
        readonly = frame.scenario in READONLY_SCENARIOS
        for width in widths:
            await render_frame(
                frame.title, frame.knobs, frame.select, width, args.height, readonly
            )


async def interactive() -> None:
    """Mount the tuned layout on the real terminal, as the reviewer would see it."""
    actions = build_actions()
    app = LooksLikeApp(actions, Knobs(), "long")
    await app.run_async()


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 1:
        asyncio.run(interactive())
    else:
        asyncio.run(main())
