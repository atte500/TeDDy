import pytest

from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    MODIFIED_MARKER,
    format_node_label,
    get_action_summary,
)
from teddy_executor.core.domain.models.plan import ActionData, ActionType

LONG_SUMMARY = (
    "Create the session-scoped web content cache adapter with an atomic write "
    "and a locked merge so concurrent fetches cannot drop each other's entry"
)


def test_format_node_label_stringifies_enums():
    """A label carries the action type's value, never the enum's own repr.

    ``ActionType`` is a ``str``-backed enum, so a row must read ``CREATE`` and
    not ``ActionType.CREATE``: every reviewer row takes that path.
    """
    action = ActionData(type=ActionType.CREATE, params={}, description="test.txt")

    label = format_node_label(action)

    assert "CREATE – test.txt" in label
    assert "ActionType" not in label


def test_modified_label_appends_the_shared_marker():
    """A modified row's label is the plain label plus the one marker value.

    The tree cuts an over-wide row to its measured budget and re-appends the
    marker's cells, so the producing formatter and the truncating widget must
    speak the same suffix. A divergence would let the cut silently drop the
    reservation, leaving an edited action reading as untouched.
    """
    plain = ActionData(type=ActionType.CREATE, params={}, description="a.py")
    edited = ActionData(type=ActionType.CREATE, params={}, description="a.py")
    edited.modified = True

    assert format_node_label(edited) == format_node_label(plain) + MODIFIED_MARKER
    assert MODIFIED_MARKER == " *modified"


@pytest.mark.parametrize(
    ("params", "description"),
    [({}, LONG_SUMMARY), ({"path": LONG_SUMMARY}, "")],
    ids=["description", "path-fallback"],
)
def test_action_summary_is_returned_whole(params, description):
    """The summary reaches the tree whole, because the tree owns the only budget.

    The row is cut at the pane's measured width, so a character budget here
    would truncate twice: once to a fixed count with no relationship to the
    terminal, and again to the width that actually fits.
    """
    action = ActionData(type=ActionType.CREATE, params=params, description=description)

    assert get_action_summary(action) == LONG_SUMMARY
