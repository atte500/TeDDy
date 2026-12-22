"""Action-mode resolution: named allow-lists over the actionable plan actions.

Built-in modes cover the common cases and keep resolution working when a
configuration service is a mock or predates the ``modes`` key. Configured
``modes`` entries replace matching built-ins; ``default_mode`` supplies the
effective mode when no explicit or stored mode is given.
"""

from __future__ import annotations

from typing import Optional

from teddy_executor.core.domain.models.action_mode import (
    ACTIONABLE_ACTION_NAMES,
    ActionMode,
)
from teddy_executor.core.domain.models.exceptions import (
    InvalidModeActionError,
    StoredModeUnavailableError,
    UnknownModeError,
)
from teddy_executor.core.domain.models.plan import ActionType
from teddy_executor.core.ports.outbound.config_service import IConfigService

_CREATE = ActionType.CREATE.value
_READ = ActionType.READ.value
_EDIT = ActionType.EDIT.value
_EXECUTE = ActionType.EXECUTE.value
_RESEARCH = ActionType.RESEARCH.value
_MOVE = ActionType.MOVE.value
_DELETE = ActionType.DELETE.value

_BUILTIN_ACTIONS: dict[str, frozenset[str]] = {
    "execute": frozenset({_CREATE, _READ, _EDIT, _EXECUTE, _RESEARCH, _MOVE, _DELETE}),
    "edit": frozenset({_CREATE, _READ, _EDIT, _MOVE, _DELETE, _RESEARCH}),
    "read": frozenset({_READ, _RESEARCH}),
    "chat": frozenset(),
}


def builtin_modes() -> dict[str, ActionMode]:
    """Return fresh ``ActionMode`` instances for every built-in mode."""
    return {
        name: ActionMode(name=name, actions=actions)
        for name, actions in _BUILTIN_ACTIONS.items()
    }


def _configured_modes(config_service: IConfigService) -> dict[str, ActionMode]:
    """Read and validate the ``modes`` mapping from configuration, if present."""
    raw = config_service.get_setting("modes", None)
    if not isinstance(raw, dict):
        return {}
    configured: dict[str, ActionMode] = {}
    for name, entry in raw.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        actions = entry.get("actions", [])
        if actions is None:
            actions = []
        if not isinstance(actions, (list, tuple)):
            raise InvalidModeActionError(name, [str(actions)])
        configured[name] = ActionMode(
            name=name, actions=frozenset(str(action) for action in actions)
        )
    return configured


def available_modes(config_service: IConfigService) -> dict[str, ActionMode]:
    """Merge built-ins with configured modes; configured entries replace built-ins."""
    modes = builtin_modes()
    modes.update(_configured_modes(config_service))
    return modes


def resolve_action_mode(
    config_service: IConfigService,
    *,
    explicit_mode: Optional[str] = None,
    stored_mode: Optional[str] = None,
) -> ActionMode:
    """Resolve the effective mode: flag, stored session mode, default, then execute."""
    modes = available_modes(config_service)

    if isinstance(explicit_mode, str) and explicit_mode.strip():
        mode = modes.get(explicit_mode)
        if mode is None:
            raise UnknownModeError(explicit_mode, sorted(modes))
        return mode

    if isinstance(stored_mode, str) and stored_mode.strip():
        mode = modes.get(stored_mode)
        if mode is None:
            raise StoredModeUnavailableError(stored_mode, sorted(modes))
        return mode

    default_mode = config_service.get_setting("default_mode", None)
    if isinstance(default_mode, str) and default_mode.strip():
        mode = modes.get(default_mode)
        if mode is None:
            raise UnknownModeError(default_mode, sorted(modes))
        return mode

    return modes["execute"]


def allowed_actions_for(mode: ActionMode) -> Optional[frozenset[str]]:
    """Return the allow-list to enforce, or ``None`` when unrestricted."""
    if mode.actions == ACTIONABLE_ACTION_NAMES:
        return None
    return mode.actions
