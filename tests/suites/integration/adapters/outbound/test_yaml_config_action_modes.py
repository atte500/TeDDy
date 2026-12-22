"""Real-adapter coverage for action-mode configuration parsing and validation."""

from pathlib import Path

import pytest
import yaml

from teddy_executor.adapters.outbound.yaml_config_adapter import YamlConfigAdapter
from teddy_executor.core.domain.models.exceptions import (
    InvalidModeActionError,
    StoredModeUnavailableError,
    TeddyError,
    UnknownModeError,
)
from teddy_executor.core.utils.action_modes import (
    allowed_actions_for,
    resolve_action_mode,
)


def _write_adapter(tmp_path: Path, config: dict) -> YamlConfigAdapter:
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return YamlConfigAdapter(config_path=str(config_path))


def test_bundled_config_ships_default_mode_and_builtin_modes(tmp_path):
    adapter = _write_adapter(tmp_path, {})

    assert adapter.get_setting("default_mode") == "execute"
    modes = adapter.get_setting("modes")
    assert isinstance(modes, dict)
    actions = {
        name: frozenset(entry.get("actions") or [])
        for name, entry in modes.items()
        if name in {"execute", "edit", "read", "chat"}
    }
    assert actions == {
        "execute": frozenset(
            {"CREATE", "READ", "EDIT", "EXECUTE", "RESEARCH", "MOVE", "DELETE"}
        ),
        "edit": frozenset({"CREATE", "READ", "EDIT", "MOVE", "DELETE", "RESEARCH"}),
        "read": frozenset({"READ", "RESEARCH"}),
        "chat": frozenset(),
    }


def test_missing_mode_keys_fall_back_to_builtin_execute(tmp_path):
    adapter = _write_adapter(tmp_path, {"llm": {"model": "gpt-test"}})

    mode = resolve_action_mode(adapter)

    assert mode.name == "execute"
    assert allowed_actions_for(mode) is None


def test_custom_mode_name_resolves_its_own_action_list(tmp_path):
    adapter = _write_adapter(
        tmp_path, {"modes": {"random-name": {"actions": ["READ", "RESEARCH"]}}}
    )

    mode = resolve_action_mode(adapter, explicit_mode="random-name")

    assert mode.name == "random-name"
    assert mode.actions == frozenset({"READ", "RESEARCH"})
    assert allowed_actions_for(mode) == frozenset({"READ", "RESEARCH"})


def test_configured_entry_replaces_matching_builtin_action_list(tmp_path):
    adapter = _write_adapter(tmp_path, {"modes": {"edit": {"actions": ["READ"]}}})

    mode = resolve_action_mode(adapter, explicit_mode="edit")

    assert mode.actions == frozenset({"READ"})


def test_default_mode_applies_when_no_explicit_or_stored_mode(tmp_path):
    adapter = _write_adapter(tmp_path, {"default_mode": "read"})

    mode = resolve_action_mode(adapter)

    assert mode.name == "read"
    assert mode.actions == frozenset({"READ", "RESEARCH"})


def test_unknown_explicit_mode_names_the_valid_modes(tmp_path):
    adapter = _write_adapter(tmp_path, {})

    with pytest.raises(UnknownModeError) as exc_info:
        resolve_action_mode(adapter, explicit_mode="missing")

    assert isinstance(exc_info.value, TeddyError)
    message = str(exc_info.value)
    assert "missing" in message
    for known in ("execute", "edit", "read", "chat"):
        assert known in message


def test_unknown_default_mode_fails_as_teddy_error(tmp_path):
    adapter = _write_adapter(tmp_path, {"default_mode": "missing"})

    with pytest.raises(UnknownModeError, match="missing"):
        resolve_action_mode(adapter)


def test_stored_mode_removed_from_config_fails_as_teddy_error(tmp_path):
    adapter = _write_adapter(tmp_path, {})

    with pytest.raises(StoredModeUnavailableError) as exc_info:
        resolve_action_mode(adapter, stored_mode="review")

    assert isinstance(exc_info.value, TeddyError)
    assert "review" in str(exc_info.value)


def test_disallowed_action_name_fails_as_teddy_error(tmp_path):
    adapter = _write_adapter(tmp_path, {"modes": {"bad": {"actions": ["MESSAGE"]}}})

    with pytest.raises(InvalidModeActionError) as exc_info:
        resolve_action_mode(adapter)

    assert isinstance(exc_info.value, TeddyError)
    assert "MESSAGE" in str(exc_info.value)


def test_non_list_actions_fails_as_teddy_error(tmp_path):
    adapter = _write_adapter(tmp_path, {"modes": {"bad": {"actions": "READ"}}})

    with pytest.raises(InvalidModeActionError):
        resolve_action_mode(adapter)


def test_non_string_action_member_fails_as_teddy_error(tmp_path):
    adapter = _write_adapter(tmp_path, {"modes": {"bad": {"actions": [42]}}})

    with pytest.raises(InvalidModeActionError):
        resolve_action_mode(adapter)


def test_null_actions_yield_message_only_mode(tmp_path):
    adapter = _write_adapter(tmp_path, {"modes": {"chat": {"actions": None}}})

    mode = resolve_action_mode(adapter, explicit_mode="chat")

    assert mode.is_message_only


def test_malformed_yaml_keeps_builtin_modes_available(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("modes: [unclosed\n", encoding="utf-8")
    adapter = YamlConfigAdapter(config_path=str(config_path))

    mode = resolve_action_mode(adapter)

    assert mode.name == "execute"
