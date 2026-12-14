"""Tracer-bullet acceptance test: the empty-content retry loop is bounded.

A provider that answers every completion with empty content drives the real
``PlanningService`` retry loop through the real ``LiteLLMAdapter``. The default
``plan.max_retries: 3`` counts retries after the first attempt, so the turn
issues four provider requests, prints the ``1/4``, ``2/4`` and ``3/4`` notices,
and fails naming four attempts — never persisting a ``plan.md``.

This is the wiring proof: it drives the real planning service and the real
adapter together over the empty-completion provider, so the retry boundary is
exercised as one end-to-end path rather than in isolation.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.domain.models.project_context import ProjectContext
from teddy_executor.core.ports.outbound.llm_client import LlmApiError
from teddy_executor.core.services.planning_service import PlanningService
from tests.harness.setup.litellm_doubles import EmptyContentLitellmProvider

TURN_DIR = ".teddy/sessions/20260101_120000-demo/02"
MODEL = "openai/empty-model"
AGENT = "developer"


def test_an_empty_completion_streak_is_bounded_by_plan_max_retries(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
    mock_config,
    mock_session_manager,
):
    mock_context_service.get_context.return_value = ProjectContext(
        header="HEADER", content="CONTENT"
    )
    meta: Dict[str, Any] = {"cumulative_cost": 0.0}
    mock_prompt_manager.resolve_agent_metadata.return_value = (
        AGENT,
        meta,
        "meta.yaml",
    )
    mock_prompt_manager.resolve_message.return_value = "trigger empty responses"
    mock_prompt_manager.fetch_system_prompt.return_value = ""
    mock_prompt_manager.log_telemetry.return_value = 0.0

    def _get_setting(key: str, default: Any = None) -> Any:
        if key == "llm.model":
            return MODEL
        if key == "llm.api_key":
            return "sk-wiring-key"  # pragma: allowlist secret
        if key == "llm":
            return {}
        if key == "plan.max_retries":
            return 3
        return default

    mock_config.get_setting.side_effect = _get_setting

    provider = EmptyContentLitellmProvider()
    adapter = LiteLLMAdapter(config_service=mock_config, _litellm_provider=provider)
    service = PlanningService(
        ports=PlanningPorts(
            context=mock_context_service,
            llm=adapter,
            fs=mock_fs,
            config=mock_config,
            prompts=mock_prompt_manager,
            ui=mock_user_interactor,
            session_manager=mock_session_manager,
        )
    )

    # Act / Assert: the turn is bounded at four requests and fails loudly.
    with pytest.raises(LlmApiError, match="after 4 attempt"):
        service.generate_plan(
            user_message="trigger empty responses",
            turn_dir=TURN_DIR,
            context_files={"Turn": []},
        )

    # Four provider requests: the opening attempt plus three retries.
    assert len(provider.completion_calls) == 4

    # One retry notice per retry, each naming the four-attempt total.
    notices = [
        call.args[0]
        for call in mock_user_interactor.display_message.call_args_list
        if "Empty response received" in call.args[0]
    ]
    assert len(notices) == 3
    assert "Attempt 1/4" in notices[0]
    assert "Attempt 2/4" in notices[1]
    assert "Attempt 3/4" in notices[2]

    # The failed turn never persists a plan.
    written_paths = [call.args[0] for call in mock_fs.write_file.call_args_list]
    assert not any("plan.md" in path for path in written_paths)
