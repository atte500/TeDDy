"""Unit contract for action-mode resolution and allow-list projection.

Pins the resolution Edge Cases of the action-modes slice at the callable
boundary (``core/utils/action_modes.py``): precedence, built-in override,
legacy/empty-config fallbacks, the error taxonomy, and the projection the
validator and prompt renderer consume.
"""

from __future__ import annotations

from typing import Any, Optional

import pytest

from teddy_executor.core.domain.models.action_mode import ACTIONABLE_ACTION_NAMES
from teddy_executor.core.domain.models.exceptions import (
    InvalidModeActionError,
    StoredModeUnavailableError,
    TeddyError,
    UnknownModeError,
)
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.utils.action_modes import (
    allowed_actions_for,
    available_modes,
    builtin_modes,
    resolve_action_mode,
)

_BUILTIN_ACTION_SETS = {
    "execute": ACTIONABLE_ACTION_NAMES,
    "edit": frozenset({"CREATE", "READ", "EDIT", "MOVE", "DELETE", "RESEARCH"}),
    "read": frozenset({"READ", "RESEARCH"}),
    "chat": frozenset(),
}


class _ModeConfigService(IConfigService):
    """In-memory config double; only ``get_setting`` is exercised."""

    def __init__(self, settings: Optional[dict[str, Any]] = None):
        self._settings = dict(settings or {})

    def get_config_path(self) -> str:
        return ".teddy/config.yaml"

    def get_setting(self, key: str, default: Optional[Any] = None) -> Optional[Any]:
        return self._settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        self._settings[key] = value

    def set_env_variable(self, name: str, value: str) -> None:
        raise AssertionError("set_env_variable is not used by mode resolution")


def test_builtin_modes_match_the_documented_action_sets():
    modes = builtin_modes()

    actual = {name: mode.actions for name, mode in modes.items()}
    assert actual == _BUILTIN_ACTION_SETS
    assert modes["chat"].is_message_only is True
    assert modes["execute"].is_message_only is False


@pytest.mark.parametrize(
    "settings, expected",
    [
        ({}, "execute"),
        ({"default_mode": None}, "execute"),
        ({"default_mode": ""}, "execute"),
        ({"modes": "not-a-mapping"}, "execute"),
        ({"default_mode": 42}, "execute"),
    ],
)
def test_missing_or_malformed_config_falls_back_to_execute(settings, expected):
    mode = resolve_action_mode(_ModeConfigService(settings))

    assert mode.name == expected


def test_explicit_mode_wins_over_stored_and_default():
    config = _ModeConfigService({"default_mode": "read"})

    mode = resolve_action_mode(config, explicit_mode="chat", stored_mode="edit")

    assert mode.name == "chat"


def test_stored_mode_wins_over_default_mode():
    config = _ModeConfigService({"default_mode": "read"})

    mode = resolve_action_mode(config, stored_mode="edit")

    assert mode.name == "edit"


def test_default_mode_applies_when_no_explicit_or_stored_mode():
    config = _ModeConfigService({"default_mode": "edit"})

    mode = resolve_action_mode(config)

    assert mode.name == "edit"
    assert mode.actions == _BUILTIN_ACTION_SETS["edit"]


def test_whitespace_explicit_and_stored_modes_continue_down_the_precedence():
    config = _ModeConfigService({"default_mode": "read"})

    mode = resolve_action_mode(config, explicit_mode="  ", stored_mode="")

    assert mode.name == "read"


def test_non_string_stored_mode_falls_through_to_default_mode():
    config = _ModeConfigService({"default_mode": "edit"})
    stored_mode: Any = 123

    mode = resolve_action_mode(config, stored_mode=stored_mode)

    assert mode.name == "edit"


def test_unknown_explicit_mode_is_a_teddy_error_naming_valid_choices():
    config = _ModeConfigService({})

    with pytest.raises(UnknownModeError) as excinfo:
        resolve_action_mode(config, explicit_mode="missing")

    message = str(excinfo.value)
    assert "missing" in message
    for name in ("execute", "edit", "read", "chat"):
        assert name in message
    assert isinstance(excinfo.value, TeddyError)


def test_stored_mode_removed_from_config_is_a_teddy_error_naming_the_mode():
    config = _ModeConfigService({"modes": {}, "default_mode": "execute"})

    with pytest.raises(StoredModeUnavailableError) as excinfo:
        resolve_action_mode(config, stored_mode="ghost")

    assert "ghost" in str(excinfo.value)
    assert isinstance(excinfo.value, TeddyError)


def test_unknown_default_mode_is_a_teddy_error():
    config = _ModeConfigService({"default_mode": "missing"})

    with pytest.raises(UnknownModeError) as excinfo:
        resolve_action_mode(config)

    assert "missing" in str(excinfo.value)


def test_configured_mode_with_arbitrary_name_resolves_its_action_list():
    config = _ModeConfigService(
        {"modes": {"random-name": {"actions": ["READ", "RESEARCH"]}}}
    )

    mode = resolve_action_mode(config, explicit_mode="random-name")

    assert mode.name == "random-name"
    assert mode.actions == frozenset({"READ", "RESEARCH"})


def test_configured_mode_replaces_the_matching_builtin_instead_of_merging():
    config = _ModeConfigService({"modes": {"edit": {"actions": ["READ"]}}})

    modes = available_modes(config)

    assert modes["edit"].actions == frozenset({"READ"})
    assert modes["execute"].actions == _BUILTIN_ACTION_SETS["execute"]


def test_configured_mode_with_forbidden_action_name_raises_invalid_mode_action_error():
    config = _ModeConfigService({"modes": {"broken": {"actions": ["MESSAGE"]}}})

    with pytest.raises(InvalidModeActionError) as excinfo:
        available_modes(config)

    message = str(excinfo.value)
    assert "broken" in message
    assert "MESSAGE" in message
    assert isinstance(excinfo.value, TeddyError)


def test_configured_mode_with_non_list_actions_raises_invalid_mode_action_error():
    config = _ModeConfigService({"modes": {"broken": {"actions": "READ"}}})

    with pytest.raises(InvalidModeActionError):
        available_modes(config)


def test_malformed_mode_entries_are_skipped_and_builtins_survive():
    settings: dict[Any, Any] = {123: {"actions": ["READ"]}, "broken": "READ"}
    config = _ModeConfigService({"modes": settings})

    modes = available_modes(config)

    assert set(modes) == set(_BUILTIN_ACTION_SETS)


def test_allowed_actions_for_execute_is_unrestricted_and_chat_is_message_only():
    modes = builtin_modes()

    assert allowed_actions_for(modes["execute"]) is None
    assert allowed_actions_for(modes["chat"]) == frozenset()


def test_allowed_actions_for_restricted_mode_returns_its_allow_list():
    modes = builtin_modes()

    assert allowed_actions_for(modes["read"]) == frozenset({"READ", "RESEARCH"})
    assert allowed_actions_for(modes["edit"]) == _BUILTIN_ACTION_SETS["edit"]


def test_custom_mode_listing_all_seven_actions_is_unrestricted():
    config = _ModeConfigService(
        {"modes": {"everything": {"actions": sorted(ACTIONABLE_ACTION_NAMES)}}}
    )

    mode = resolve_action_mode(config, explicit_mode="everything")

    assert allowed_actions_for(mode) is None
