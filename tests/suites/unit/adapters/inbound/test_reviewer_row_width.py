"""The reviewer's row-width contract: every row ends inside its own pane.

A row is cut at the width the pane actually offers, so a long summary never
widens the tree's canvas or raises a horizontal scrollbar, and the cut never
rubs out the marker that says an action was edited.
"""

import pytest
from rich.style import Style
from textual.geometry import Size

from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    MODIFIED_MARKER,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
    row_label_budget,
)
from teddy_executor.core.domain.models.plan import ActionData, ActionType, Plan
from tests.harness.drivers.tui_driver import TuiDriver

LONG_DESCRIPTION = (
    "Create the session-scoped web content cache adapter with an atomic write "
    "and a locked merge so concurrent fetches cannot drop each other's entry"
)


class _SizingTree:
    """A tree-shaped stand-in stating only what the budget arithmetic reads."""

    def __init__(self, width: int, guide_depth: int = 4) -> None:
        self.content_size = Size(width, 10)
        self.guide_depth = guide_depth


class _ChainedNode:
    """A node-shaped stand-in carrying only its ancestor chain."""

    def __init__(self, parent: "_ChainedNode | None" = None) -> None:
        self.parent = parent


def _leaf(hops: int) -> _ChainedNode:
    """A node ``hops`` parent links below the invisible tree root.

    ``edges_to_root`` counts those links, so a depth-2 action leaf carries two
    of them: the action row, its Action Plan section, and the invisible root.
    """
    node = _ChainedNode()
    for _ in range(hops):
        node = _ChainedNode(node)
    return node


def _plan(description: str = LONG_DESCRIPTION, modified: bool = False) -> Plan:
    action = ActionData(
        type=ActionType.CREATE, params={"path": "src/a.py"}, description=description
    )
    action.modified = modified
    return Plan(
        title="Row width",
        rationale="### Summary\nCut rows at the pane.",
        actions=[action],
    )


def _driver(mock_env, mock_fs, **plan_options) -> TuiDriver:
    return TuiDriver(
        plan=_plan(**plan_options), system_env=mock_env, file_system=mock_fs
    )


def _action_node(driver: TuiDriver, pilot) -> object:
    return driver.find_node(pilot, lambda data: isinstance(data, ActionData))


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("terminal_width", "expected_budget"),
    [(120, 68), (80, 42), (60, 29)],
)
async def test_row_budget_matches_the_measured_pane(
    mock_env, mock_fs, terminal_width, expected_budget
):
    """The budget a row is cut at is the pane's own measured arithmetic."""
    driver = _driver(mock_env, mock_fs)

    async with driver.interaction(size=(terminal_width, 40)) as pilot:
        tree = driver.tree(pilot)
        node = _action_node(driver, pilot)

        assert row_label_budget(tree, node) == expected_budget


def test_row_budget_reserves_one_guide_level_per_depth():
    """A deeper row spends one guide_depth per level on its prefix."""
    tree = _SizingTree(74)

    assert row_label_budget(tree, _leaf(2)) == 68
    assert row_label_budget(tree, _leaf(3)) == 64


def test_row_budget_is_zero_rather_than_negative():
    """A pane narrower than its own guides offers no cells, not negative ones."""
    assert row_label_budget(_SizingTree(4), _leaf(2)) == 0


@pytest.mark.anyio
async def test_unmeasured_budget_returns_the_whole_label(mock_env, mock_fs):
    """A budget of zero means "no cells measured yet", so nothing is cut."""
    driver = _driver(mock_env, mock_fs, description="Read the config")

    async with driver.interaction(size=(10, 40)) as pilot:
        tree = driver.tree(pilot)
        node = _action_node(driver, pilot)

        assert row_label_budget(tree, node) == 0
        assert tree.render_label(node, Style(), Style()).plain.endswith(
            "Read the config"
        )


@pytest.mark.anyio
async def test_long_row_ends_inside_the_pane(mock_env, mock_fs):
    """An over-wide row fills its budget exactly and never widens the canvas."""
    driver = _driver(mock_env, mock_fs)

    async with driver.interaction(size=(80, 40)) as pilot:
        tree = driver.tree(pilot)
        node = _action_node(driver, pilot)
        budget = row_label_budget(tree, node)

        drawn = tree.render_label(node, Style(), Style())

        assert drawn.cell_len == budget
        assert drawn.plain.endswith("…")
        assert tree.show_horizontal_scrollbar is False


@pytest.mark.anyio
async def test_row_that_already_fits_keeps_its_whole_summary(mock_env, mock_fs):
    """A row inside its budget is returned untouched: no ellipsis without a cut."""
    driver = _driver(mock_env, mock_fs, description="Read the config")

    async with driver.interaction(size=(120, 40)) as pilot:
        tree = driver.tree(pilot)
        node = _action_node(driver, pilot)

        drawn = tree.render_label(node, Style(), Style())

        assert drawn.plain.endswith("Read the config")
        assert "…" not in drawn.plain


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("terminal_width", "marker_survives"),
    [(120, True), (80, True), (60, False)],
)
async def test_modified_row_yields_its_marker_below_the_floor(
    mock_env, mock_fs, terminal_width, marker_survives
):
    """The marker keeps its cells only while the summary still names the action."""
    driver = _driver(mock_env, mock_fs, modified=True)

    async with driver.interaction(size=(terminal_width, 40)) as pilot:
        tree = driver.tree(pilot)
        node = _action_node(driver, pilot)
        budget = row_label_budget(tree, node)

        drawn = tree.render_label(node, Style(), Style())

        assert drawn.cell_len == budget
        if marker_survives:
            assert drawn.plain.endswith(MODIFIED_MARKER)
        else:
            assert not drawn.plain.endswith(MODIFIED_MARKER)
            assert drawn.plain.endswith("…")
