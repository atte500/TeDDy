from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    MODIFIED_MARKER,
    format_node_label,
)
from teddy_executor.core.domain.models.plan import ActionData, ActionType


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
