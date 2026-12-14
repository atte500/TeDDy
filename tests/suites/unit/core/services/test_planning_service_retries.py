from typing import Any

import pytest

from teddy_executor.core.services.planning_service import PlanningService
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.llm_client import ILlmClient, LlmApiError
from tests.harness.setup.mocking import POSIXPathMock, register_mock


def test_planning_service_uses_configured_retries(container: Any) -> None:
    # Arrange
    mock_config = register_mock(container, IConfigService)
    mock_llm = register_mock(container, ILlmClient)

    # Configure the mock before resolving the graph, because graph
    # construction builds the tree generator, which reads the config.
    def mock_get_setting(key: str, default: Any = None) -> Any:
        if key in ("llm.max_retries", "plan.max_retries"):
            return 5
        return default

    mock_config.get_setting.side_effect = mock_get_setting

    ports = container.resolve(PlanningPorts)

    # Mock LLM to return empty responses
    # Use POSIXPathMock directly for non-port objects to allow arbitrary attributes
    mock_response = POSIXPathMock()
    mock_response.choices = []
    mock_llm.get_completion.return_value = mock_response

    service = PlanningService(ports)

    # Act / Assert: five configured retries make six attempts, then the
    # exhausted streak raises instead of returning the last empty response as
    # though it were a plan.
    with pytest.raises(LlmApiError):
        service._perform_generation_with_retry(
            messages=[], model="test-model", agent_name="pathfinder"
        )

    assert mock_llm.get_completion.call_count == 6


def test_retry_loop_accumulates_cost_across_billed_attempts(container: Any) -> None:
    """A billed empty attempt that triggers a retry stays in the turn total."""
    # Arrange
    mock_config = register_mock(container, IConfigService)
    mock_llm = register_mock(container, ILlmClient)

    mock_config.get_setting.side_effect = lambda key, default=None: (
        3 if key in ("llm.max_retries", "plan.max_retries") else default
    )

    ports = container.resolve(PlanningPorts)

    empty_response = POSIXPathMock()
    empty_response.choices = []

    success_choice = POSIXPathMock()
    success_choice.message.content = "# Plan\nContent"
    success_response = POSIXPathMock()
    success_response.choices = [success_choice]

    mock_llm.get_completion.side_effect = [empty_response, success_response]
    mock_llm.get_completion_cost.side_effect = [0.1, 0.2]

    service = PlanningService(ports)

    # Act
    _, plan_content, turn_cost = service._perform_generation_with_retry(
        messages=[], model="test-model", agent_name="pathfinder"
    )

    # Assert: both billed attempts contribute; the retry does not discard the first
    assert mock_llm.get_completion.call_count == 2
    assert plan_content == "# Plan\nContent"
    assert turn_cost == pytest.approx(0.3)


def test_single_successful_attempt_is_billed_exactly_once(container: Any) -> None:
    """A successful first attempt is counted exactly once (no double-counting)."""
    # Arrange
    mock_config = register_mock(container, IConfigService)
    mock_llm = register_mock(container, ILlmClient)

    mock_config.get_setting.side_effect = lambda key, default=None: (
        3 if key in ("llm.max_retries", "plan.max_retries") else default
    )

    ports = container.resolve(PlanningPorts)

    success_choice = POSIXPathMock()
    success_choice.message.content = "# Plan\nContent"
    success_response = POSIXPathMock()
    success_response.choices = [success_choice]

    mock_llm.get_completion.return_value = success_response
    mock_llm.get_completion_cost.return_value = 0.25

    service = PlanningService(ports)

    # Act
    _, _, turn_cost = service._perform_generation_with_retry(
        messages=[], model="test-model", agent_name="pathfinder"
    )

    # Assert
    assert mock_llm.get_completion.call_count == 1
    assert mock_llm.get_completion_cost.call_count == 1
    assert turn_cost == pytest.approx(0.25)


def test_an_exhausted_empty_streak_raises_instead_of_returning_an_empty_plan(
    container: Any,
) -> None:
    """An unrecoverable empty streak fails loudly, never persisting an empty plan.

    A reasoning-class model can return reasoning-only output (an empty
    ``message.content``) on every attempt. Returning the last empty string would
    write a zero-byte ``plan.md`` that the parser then rejects as a
    plan-quality failure, so the exhausted generation raises instead.
    """
    # Arrange
    mock_config = register_mock(container, IConfigService)
    mock_llm = register_mock(container, ILlmClient)

    # Three retries (the schema default) are exhausted without a plan.
    mock_config.get_setting.side_effect = lambda key, default=None: (
        3 if key in ("llm.max_retries", "plan.max_retries") else default
    )

    ports = container.resolve(PlanningPorts)

    empty_response = POSIXPathMock()
    empty_response.choices = []
    mock_llm.get_completion.return_value = empty_response
    mock_llm.get_completion_cost.return_value = 0.0

    service = PlanningService(ports)

    # Act / Assert: three configured retries make four attempts.
    with pytest.raises(LlmApiError, match="empty plan content after 4"):
        service._perform_generation_with_retry(
            messages=[], model="test-model", agent_name="pathfinder"
        )

    assert mock_llm.get_completion.call_count == 4


def test_zero_retry_bound_issues_exactly_one_attempt(container: Any) -> None:
    """A zero bound forbids regeneration: one attempt runs, then the turn fails.

    The bound counts retries after the first attempt, so zero still makes the
    opening attempt and the terminal message names exactly one attempt.
    """
    # Arrange
    mock_config = register_mock(container, IConfigService)
    mock_llm = register_mock(container, ILlmClient)
    mock_config.get_setting.side_effect = lambda key, default=None: (
        0 if key == "plan.max_retries" else default
    )

    ports = container.resolve(PlanningPorts)

    empty_response = POSIXPathMock()
    empty_response.choices = []
    mock_llm.get_completion.return_value = empty_response
    mock_llm.get_completion_cost.return_value = 0.0

    service = PlanningService(ports)

    # Act / Assert
    with pytest.raises(LlmApiError, match="empty plan content after 1 attempt"):
        service._perform_generation_with_retry(
            messages=[], model="test-model", agent_name="pathfinder"
        )

    assert mock_llm.get_completion.call_count == 1
