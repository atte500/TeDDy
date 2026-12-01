import pytest

from teddy_executor.adapters.inbound.textual_plan_reviewer_execution import (
    resolve_action_parameters,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    DESCRIPTION_DETAIL_KEY,
)
from teddy_executor.core.domain.models.execution_report import (
    ActionLog,
    ActionStatus,
)
from teddy_executor.core.domain.models.plan import ActionData, ActionType


def test_resolve_action_parameters_includes_defaults():
    # Arrange: Action with missing optional parameters
    action = ActionData(type=ActionType.CREATE, params={"path": "test.txt"})

    # Act
    resolved = resolve_action_parameters(action)

    # Assert
    assert resolved["path"] == "test.txt"
    assert resolved["overwrite"] is False  # Default


def test_resolve_action_parameters_respects_provided_values():
    # Arrange: Action with explicit non-default values
    expected_timeout = 100
    action = ActionData(
        type=ActionType.EXECUTE, params={"command": "ls", "timeout": expected_timeout}
    )

    # Act
    resolved = resolve_action_parameters(action)

    # Assert
    assert resolved["command"] == "ls"
    assert resolved["timeout"] == expected_timeout
    assert resolved["allow_failure"] is False  # Other default for EXECUTE


def test_resolve_action_parameters_lists_move_source_then_destination():
    # Arrange: A MOVE carries the plan's own vocabulary, not a single path
    action = ActionData(
        type=ActionType.MOVE,
        params={"source": "a/old.py", "destination": "a/new.py"},
    )

    # Act
    resolved = resolve_action_parameters(action)

    # Assert
    assert list(resolved) == ["source", "destination"]
    assert resolved["source"] == "a/old.py"
    assert resolved["destination"] == "a/new.py"


def test_resolve_action_parameters_renders_absent_recursive_as_false():
    # Arrange: Destructive intent stated by omission must read as False
    action = ActionData(type=ActionType.DELETE, params={"path": "a/legacy"})

    # Act
    resolved = resolve_action_parameters(action)

    # Assert
    assert list(resolved) == ["path", "recursive"]
    assert resolved["recursive"] is False


def test_description_is_the_last_row_when_the_action_carries_one():
    """A described action states its own text as the pane's final row.

    The row carries the action's identity rather than one more parameter, so it
    sits after every parameter and the text a truncated tree row loses stays
    readable before the plan is approved.
    """
    action = ActionData(
        type=ActionType.CREATE,
        params={"path": "a.py"},
        description="Create the web content cache adapter",
    )

    resolved = resolve_action_parameters(action)

    assert list(resolved)[-1] == DESCRIPTION_DETAIL_KEY
    assert resolved[DESCRIPTION_DETAIL_KEY] == "Create the web content cache adapter"


def test_undescribed_action_gains_no_description_row():
    """An action carrying no description renders no blank row."""
    action = ActionData(type=ActionType.CREATE, params={"path": "a.py"})

    resolved = resolve_action_parameters(action)

    assert DESCRIPTION_DETAIL_KEY not in resolved


@pytest.mark.parametrize("executed", [False, True], ids=["pending", "executed"])
def test_description_follows_an_executed_actions_own_status_row(executed):
    """An executed action keeps its own status row above the description.

    The append sits after the resolver has produced the executed-state rows, so
    the description is last in both states instead of being reordered by them.
    """
    action = ActionData(
        type=ActionType.EXECUTE,
        params={"command": "make test", "allow_failure": False},
        description="Run the full test suite",
    )
    if executed:
        action.executed = True
        action.action_log = ActionLog(
            status=ActionStatus.SUCCESS, action_type="EXECUTE", params={}
        )

    resolved = resolve_action_parameters(action)

    assert list(resolved)[-1] == DESCRIPTION_DETAIL_KEY
    if executed:
        assert list(resolved)[-2] == "status"
