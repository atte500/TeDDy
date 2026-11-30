from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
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
