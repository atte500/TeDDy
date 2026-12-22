"""
This module contains the implementation of the PlanValidator service.
"""

from typing import Dict, List, Optional, Sequence

from teddy_executor.core.domain.models.plan import ActionData, ActionType, Plan
from teddy_executor.core.ports.inbound.plan_validator import IPlanValidator
from teddy_executor.core.services.validation_rules.helpers import (
    IActionValidator,
    ValidationError,
)


from teddy_executor.core.ports.outbound import IFileSystemManager


class PlanValidator(IPlanValidator):
    """
    Implements IPlanValidator using a strategy pattern to run pre-flight checks.
    """

    def __init__(
        self,
        file_system_manager: IFileSystemManager,
        validators: Optional[List[IActionValidator]] = None,
    ):
        self._file_system_manager = file_system_manager
        self._validators = validators or []

    def validate(
        self,
        plan: Plan,
        context_paths: Optional[Dict[str, Sequence[str]]] = None,
        allowed_actions: Optional[frozenset[str]] = None,
    ) -> List[ValidationError]:
        """
        Validates a plan by dispatching each action to a specific validation method.

        When ``allowed_actions`` is supplied, any actionable action outside the
        allow-list produces a structured error and its per-action validators are
        skipped. Omitting it preserves execute-mode behavior, permitting all seven
        actionable actions. ``MESSAGE`` stays available in every mode and is never
        part of an allow-list.

        Returns:
            A list of validation error objects. An empty list signifies success.
        """
        errors: List[ValidationError] = []
        for action in plan.actions:
            if self._is_disallowed(action, allowed_actions):
                errors.append(self._disallowed_action_error(action, allowed_actions))
                continue
            action_type_lower = action.type.lower()
            action_errors: Optional[List[ValidationError]] = None

            # Dispatch to injected action-specific validators
            handled_by_injected = False
            for validator in self._validators:
                if validator.can_validate(action_type_lower):
                    action_errors = validator.validate(
                        action, context_paths=context_paths
                    )
                    handled_by_injected = True
                    break

            if handled_by_injected:
                if action_errors:
                    errors.extend(action_errors)
            elif action_type_lower in [
                "research",
                "prompt",
                "invoke",
                "return",
            ]:
                # These actions have no validation rules currently
                pass
            elif action_type_lower == "message":
                # MESSAGE under ## Action Plan is invalid; mutual exclusivity required
                errors.append(
                    ValidationError(
                        message="MESSAGE action is not allowed under '## Action Plan'. "
                        "Use '## Message' section instead. Mutual exclusivity is required.",
                        file_path=None,
                    )
                )
            else:
                errors.append(
                    ValidationError(
                        message=f"Unknown action type: {action.type}",
                        file_path=action.params.get("path"),
                    )
                )
        return errors

    def _is_disallowed(
        self, action: ActionData, allowed_actions: Optional[frozenset[str]]
    ) -> bool:
        """True when an actionable action sits outside the active mode's allow-list."""
        if allowed_actions is None:
            return False
        action_name = action.type.upper()
        if action_name == ActionType.MESSAGE.value:
            return False
        return action_name not in allowed_actions

    def _disallowed_action_error(
        self, action: ActionData, allowed_actions: Optional[frozenset[str]]
    ) -> ValidationError:
        action_name = action.type.upper()
        allowed_text = ", ".join(sorted(allowed_actions or ())) or "none"
        return ValidationError(
            message=(
                f"Action '{action_name}' is not allowed by the active action mode. "
                f"Allowed actions: {allowed_text}."
            ),
            file_path=action.params.get("path"),
            offending_node=action.node,
        )
