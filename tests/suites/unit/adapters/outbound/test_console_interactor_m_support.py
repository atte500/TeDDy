"""Coverage for the ``m`` (message) branch of ``confirm_action``.

Pressing ``m`` at the approval prompt opens the editor for a free-text
instruction and re-prompts. The captured text rides back with the approval, so
the caller can fold the user's note into the pending action.
"""

from teddy_executor.adapters.outbound.console_interactor import (
    ConsoleInteractorAdapter,
)
from teddy_executor.core.domain.models.plan import ActionData
from tests.harness.setup.mocking import POSIXPathMock


def test_confirm_action_captures_message_on_m_then_approves(mock_env, monkeypatch):
    """Pressing ``m`` captures the editor text, re-prompts, then approves."""
    # The editor seam returns authored text without launching a real editor.
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", "New user instruction")
    config = POSIXPathMock()
    config.get_setting.return_value = None
    interactor = ConsoleInteractorAdapter(system_env=mock_env, config_service=config)
    action = ActionData(type="execute", params={})

    # First the user asks to add a message, then approves the action.
    responses = iter(["m", "y"])
    monkeypatch.setattr("typer.prompt", lambda *_args, **_kwargs: next(responses))

    approved, message = interactor.confirm_action(action, "Approve?")

    assert approved is True
    assert message == "New user instruction"
