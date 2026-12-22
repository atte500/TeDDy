"""Contract tests for the optional active-action allow-list on validation.

Pre-flight validation accepts an optional allow-list of actionable action names.
Omitting it preserves the execute-mode behavior (all seven actionable actions
valid). Supplying it rejects any actionable action outside the list with a
structured error naming the action and the allowed set. ``MESSAGE`` is always
available and never part of an allow-list.
"""

import inspect

from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.ports.inbound.plan_validator import IPlanValidator


def _plan(*actions):
    return Plan(title="Test", rationale="Test", actions=list(actions))


def _research():
    return ActionData(type="RESEARCH", params={"description": "query"})


def _allow_list_errors(errors):
    return [error for error in errors if "not allowed" in error.message.lower()]


def test_disallowed_action_error_names_action_and_allowed_actions(container):
    validator = container.resolve(IPlanValidator)

    errors = validator.validate(_plan(_research()), allowed_actions=frozenset({"READ"}))

    allow_errors = _allow_list_errors(errors)
    assert len(allow_errors) == 1
    message = allow_errors[0].message
    assert "RESEARCH" in message
    assert "READ" in message


def test_edit_is_rejected_under_a_read_only_allow_list(container):
    validator = container.resolve(IPlanValidator)
    plan = _plan(ActionData(type="EDIT", params={"path": "notes.md"}))

    errors = validator.validate(plan, allowed_actions=frozenset({"READ", "RESEARCH"}))

    allow_errors = _allow_list_errors(errors)
    assert len(allow_errors) == 1
    message = allow_errors[0].message
    assert "EDIT" in message
    assert "READ" in message
    assert "RESEARCH" in message


def test_allowed_action_passes_without_allow_list_errors(container):
    validator = container.resolve(IPlanValidator)

    errors = validator.validate(
        _plan(_research()), allowed_actions=frozenset({"READ", "RESEARCH"})
    )

    assert _allow_list_errors(errors) == []


def test_message_only_mode_rejects_actionable_actions(container):
    validator = container.resolve(IPlanValidator)

    errors = validator.validate(_plan(_research()), allowed_actions=frozenset())

    assert len(_allow_list_errors(errors)) == 1


def test_omitting_allowed_actions_preserves_execute_behaviour(container):
    validator = container.resolve(IPlanValidator)

    errors = validator.validate(_plan(_research()))

    assert _allow_list_errors(errors) == []


def test_message_is_not_subject_to_the_action_allow_list(container):
    validator = container.resolve(IPlanValidator)
    plan = _plan(ActionData(type="MESSAGE", params={"content": "Hello"}))

    errors = validator.validate(plan, allowed_actions=frozenset())

    assert _allow_list_errors(errors) == []


def test_plan_validator_port_declares_optional_allowed_actions_parameter():
    parameters = inspect.signature(IPlanValidator.validate).parameters

    assert "allowed_actions" in parameters
    assert parameters["allowed_actions"].default is None
