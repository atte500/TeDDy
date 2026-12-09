"""Wiring: the dispatcher forwards the persona into a MESSAGE execution.

The interactive MESSAGE action renders its banner from
``ask_question(agent_name=...)``. ``ActionFactory._handle_message_protocol``
already reads ``kwargs.get("agent_name")``, so the dispatcher must inject the
resolved persona into the prepared MESSAGE params -- and never into any other
action, whose handler would reject the unexpected keyword with a ``TypeError``.
"""

from unittest.mock import Mock

import pytest

from teddy_executor.core.domain.models import ActionData
from teddy_executor.core.services.action_dispatcher import ActionDispatcher


@pytest.fixture
def dispatcher(container, mock_action_factory):
    return container.resolve(ActionDispatcher)


def _handler_returning(result):
    handler = Mock()
    handler.execute.return_value = result
    return handler


def test_message_action_forwards_agent_name(dispatcher, mock_action_factory):
    """A MESSAGE dispatch injects the persona so the ask header can name it."""
    action = ActionData(
        type="MESSAGE", params={"content": "Hello"}, description="Greeting"
    )
    mock_action_factory.create_action.return_value = _handler_returning("ok")

    dispatcher.dispatch_and_execute(action, agent_name="Developer")

    _, kwargs = mock_action_factory.create_action.return_value.execute.call_args
    assert kwargs.get("agent_name") == "Developer"
    assert kwargs.get("content") == "Hello"


def test_message_action_without_agent_name_omits_the_key(
    dispatcher, mock_action_factory
):
    """A MESSAGE dispatch with no persona keeps the handler kwargs unchanged."""
    action = ActionData(type="MESSAGE", params={"content": "Hello"})
    mock_action_factory.create_action.return_value = _handler_returning("ok")

    dispatcher.dispatch_and_execute(action)

    _, kwargs = mock_action_factory.create_action.return_value.execute.call_args
    assert "agent_name" not in kwargs


@pytest.mark.parametrize("blank", ["", "   ", None], ids=["empty", "blank", "none"])
def test_message_action_ignores_blank_agent_name(
    dispatcher, mock_action_factory, blank
):
    """An empty/blank persona never reaches the handler; TeDDy frames instead."""
    action = ActionData(type="MESSAGE", params={"content": "Hello"})
    mock_action_factory.create_action.return_value = _handler_returning("ok")

    dispatcher.dispatch_and_execute(action, agent_name=blank)

    _, kwargs = mock_action_factory.create_action.return_value.execute.call_args
    assert "agent_name" not in kwargs


def test_non_message_action_never_receives_agent_name(dispatcher, mock_action_factory):
    """Non-MESSAGE handlers accept no ``agent_name`` and would raise ``TypeError``."""
    action = ActionData(type="READ", params={"path": "/fake/file.txt"})
    mock_action_factory.create_action.return_value = _handler_returning(
        {"content": "body"}
    )

    dispatcher.dispatch_and_execute(action, agent_name="Developer")

    _, kwargs = mock_action_factory.create_action.return_value.execute.call_args
    assert "agent_name" not in kwargs
