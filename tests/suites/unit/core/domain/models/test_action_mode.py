"""Contract tests for the ``ActionMode`` value object and its errors.

An action mode is a named allow-list drawn from the seven actionable
(non-``MESSAGE``) plan actions; an empty allow-list marks a message-only mode.
An unsupported action name fails construction under ``TeddyError`` so a bad
config never silently widens the guard. Unknown mode selections likewise raise
``TeddyError`` naming the available modes.
"""

import pytest

from teddy_executor.core.domain.models.action_mode import (
    ACTIONABLE_ACTION_NAMES,
    ActionMode,
)
from teddy_executor.core.domain.models.exceptions import (
    InvalidModeActionError,
    TeddyError,
    UnknownModeError,
)

_SEVEN_ACTIONS = frozenset(
    {"CREATE", "READ", "EDIT", "EXECUTE", "RESEARCH", "MOVE", "DELETE"}
)


def test_actionable_action_names_are_exactly_the_seven_non_message_actions():
    assert ACTIONABLE_ACTION_NAMES == _SEVEN_ACTIONS
    assert "MESSAGE" not in ACTIONABLE_ACTION_NAMES


def test_action_mode_holds_its_name_and_allowed_actions():
    mode = ActionMode(name="read", actions=frozenset({"READ", "RESEARCH"}))

    assert mode.name == "read"
    assert mode.actions == frozenset({"READ", "RESEARCH"})
    assert mode.is_message_only is False


def test_action_mode_is_message_only_when_allow_list_is_empty():
    mode = ActionMode(name="chat", actions=frozenset())

    assert mode.is_message_only is True


@pytest.mark.parametrize("action", sorted(_SEVEN_ACTIONS))
def test_action_mode_accepts_every_actionable_action(action):
    mode = ActionMode(name="custom", actions=frozenset({action}))

    assert mode.actions == frozenset({action})


@pytest.mark.parametrize("forbidden", ["MESSAGE", "PRUNE"])
def test_action_mode_rejects_unsupported_action_name(forbidden):
    with pytest.raises(InvalidModeActionError) as excinfo:
        ActionMode(name="broken", actions=frozenset({forbidden}))

    assert forbidden in str(excinfo.value)
    assert isinstance(excinfo.value, TeddyError)


def test_invalid_mode_action_error_is_a_teddy_error_naming_mode_and_actions():
    error = InvalidModeActionError("my-mode", ["MESSAGE", "PRUNE"])
    message = str(error)

    assert "my-mode" in message
    assert "MESSAGE" in message
    assert "PRUNE" in message
    assert isinstance(error, TeddyError)


def test_unknown_mode_error_names_requested_mode_and_available_modes():
    error = UnknownModeError(
        requested="missing",
        available=["execute", "edit", "read", "chat"],
    )
    message = str(error)

    assert "missing" in message
    for name in ("execute", "edit", "read", "chat"):
        assert name in message
    assert isinstance(error, TeddyError)
