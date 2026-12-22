"""Action-mode domain value object.

An action mode is a named allow-list drawn from the seven actionable plan
actions. A mode with an empty allow-list is message-only: only a ``## Message``
plan is valid because ``MESSAGE`` is always available and never part of an
allow-list.
"""

from __future__ import annotations

from dataclasses import dataclass

from teddy_executor.core.domain.models.exceptions import InvalidModeActionError
from teddy_executor.core.domain.models.plan import ActionType

ACTIONABLE_ACTION_NAMES: frozenset[str] = frozenset(
    action.value for action in ActionType if action != ActionType.MESSAGE
)


@dataclass(frozen=True)
class ActionMode:
    """A named allow-list of actionable plan actions."""

    name: str
    actions: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        normalized = frozenset(self.actions)
        object.__setattr__(self, "actions", normalized)
        invalid = normalized - ACTIONABLE_ACTION_NAMES
        if invalid:
            raise InvalidModeActionError(self.name, sorted(invalid))

    @property
    def is_message_only(self) -> bool:
        """True when the mode permits no actions, so only ``## Message`` is valid."""
        return not self.actions
