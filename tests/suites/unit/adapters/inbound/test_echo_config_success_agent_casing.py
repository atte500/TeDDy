"""Unit: the config-success banner renders the CANONICAL agent name.

Item 6 (session-behaviour): the startup banner must display the canonical
agent form (first letter uppercase, remainder lowercase) so ``-a PATHFINDER``
renders as ``Agent: Pathfinder`` -- matching the persisted ``agent_name`` and
naming the persona once per run, because the turn header no longer repeats it.
"""

import pytest

from teddy_executor.adapters.inbound.session_cli_handlers import _echo_config_success
from teddy_executor.core.ports.outbound.config_service import IConfigService


@pytest.mark.parametrize(
    ("raw_agent", "expected_agent"),
    [
        ("PATHFINDER", "Pathfinder"),
        ("pathfinder", "Pathfinder"),
        ("DeVeLoPeR", "Developer"),
    ],
)
def test_echo_config_success_canonicalises_displayed_agent_name(
    env, capsys, raw_agent, expected_agent
):
    """The banner displays the canonical agent form, never the raw input."""
    config_service = env.mock_port(IConfigService)
    config_service.get_setting.return_value = (
        "openrouter/deepseek/deepseek-v4-pro:nitro"
    )

    # Act
    _echo_config_success(env.container, agent=raw_agent)

    # Assert
    captured = capsys.readouterr()
    assert f"Agent: {expected_agent}" in captured.err, (
        f"Expected canonical 'Agent: {expected_agent}' in banner, got: "
        f"{captured.err.strip()!r}"
    )
    assert "API key valid" not in captured.err, (
        "The banner must not claim the API key is valid (it is not verified)."
    )
    assert "| Agent:" not in captured.err, (
        "Agent and model must render on separate lines, not the legacy "
        "'Model: ... | Agent: ...' form."
    )
    assert "Model:" in captured.err, (
        f"Expected a 'Model:' line in the banner, got: {captured.err.strip()!r}"
    )
