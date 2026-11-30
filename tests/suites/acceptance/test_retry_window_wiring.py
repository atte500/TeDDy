"""Acceptance coverage for the completion retry window.

A turn that wakes from idle sleep holds a socket the machine's suspend killed:
the first completion attempt fails at the transport level while the interface is
still reassociating, and the run dies even though the network returns seconds
later. The window bounds when an attempt may start over elapsed monotonic time
and retries transient failures only, so this tracer bullet drives the outer
``get_completion`` entry point over the shared litellm double and asserts both
outcomes plus the pass-through of the merged ``llm:`` block on every attempt.
"""

from typing import Any, Dict, List

import pytest

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.llm_client import LlmApiError
from tests.harness.setup.composition import mock_litellm
from tests.harness.setup.fake_clock import FakeClock, sleep_advancing_clock
from tests.harness.setup.mocking import register_mock

# The window the adapter bounds its retries by, mirrored here so the assertion
# states the budget it holds the adapter to instead of reading that value back.
RETRY_WINDOW_SECONDS = 30.0
# The smallest delay the adapter may sleep, so a retry is never a tight loop.
MINIMUM_USEFUL_DELAY_SECONDS = 0.5

LLM_BLOCK: Dict[str, Any] = {
    "model": "openai/gpt-4o-mini",
    "api_key": "sk-wiring-key",  # pragma: allowlist secret
    "max_retries": 3,
    "timeout": 60,
}

MESSAGES: List[Dict[str, str]] = [{"role": "user", "content": "hello"}]


def _config_service(container: Any) -> Any:
    """Registers a config double answering the merged ``llm`` block per key."""
    config = register_mock(container, IConfigService)

    def _get_setting(key: str, default: Any = None) -> Any:
        if key == "llm":
            return dict(LLM_BLOCK)
        if key.startswith("llm."):
            return LLM_BLOCK.get(key.split(".", 1)[1], default)
        return default

    config.get_setting.side_effect = _get_setting
    return config


def _adapter(container: Any, clock: FakeClock, mock_time_service: Any) -> Any:
    """Builds the real adapter over the injected clock and the shared double."""
    mock_time_service.sleep.side_effect = sleep_advancing_clock(
        clock, mock_time_service.sleep_calls
    )
    return LiteLLMAdapter(
        config_service=_config_service(container),
        time_service=mock_time_service,
        monotonic=clock,
    )


def _forwarded_params(call: Any) -> Dict[str, Any]:
    """Returns a recorded call's completion parameters, excluding the messages."""
    return {key: value for key, value in call.kwargs.items() if key != "messages"}


def _always_timed_out(**_kwargs: Any) -> Any:
    """Raises the transient failure a post-wake dead socket produces."""
    raise TimeoutError("connection reset after idle suspend")


def _rejected_as_a_client_error(**_kwargs: Any) -> Any:
    """Raises a failure that can never succeed however often it is retried."""
    raise ValueError("This model's maximum context length is 128000 tokens")


def test_a_transient_failure_is_retried_until_the_window_is_spent(
    container: Any, mock_time_service: Any
) -> None:
    """
    Given a completion that keeps failing with a connection timeout
    When ``get_completion`` retries
    Then it keeps retrying until the monotonic window is spent
    And every sleep is at least the minimum useful delay
    And the failure names the attempts it made and the window it used
    And every attempt forwards the merged ``llm:`` block untouched
    """
    # Arrange
    clock = FakeClock()
    adapter = _adapter(container, clock, mock_time_service)
    mock_litellm.completion.side_effect = _always_timed_out

    # Act
    with pytest.raises(LlmApiError) as failure:
        adapter.get_completion(messages=MESSAGES)

    # Assert: the loop retried, and stopped only once the window was spent.
    attempts = mock_litellm.completion.call_count
    sleeps = mock_time_service.sleep_calls
    assert attempts > 1, f"expected retries, but only {attempts} attempt was made"
    assert len(sleeps) == attempts - 1, "every attempt but the last must sleep first"
    assert all(delay >= MINIMUM_USEFUL_DELAY_SECONDS for delay in sleeps), (
        f"a retry slept less than the minimum useful delay: {sleeps}"
    )
    assert sum(sleeps) <= RETRY_WINDOW_SECONDS + MINIMUM_USEFUL_DELAY_SECONDS, (
        f"retrying idled past its own deadline: {sleeps}"
    )
    assert sum(sleeps) >= RETRY_WINDOW_SECONDS, (
        f"the loop gave up before the window was spent: {sleeps}"
    )
    message = str(failure.value)
    assert "attempt" in message.lower(), (
        f"the failure must name its attempts: {message}"
    )
    assert "30" in message, f"the failure must name the window it used: {message}"

    # Assert: the pass-through contract survived every attempt.
    for call in mock_litellm.completion.call_args_list:
        assert _forwarded_params(call) == LLM_BLOCK


def test_a_permanent_failure_costs_exactly_one_request(
    container: Any, mock_time_service: Any
) -> None:
    """
    Given a completion rejected as a permanent client error
    When ``get_completion`` classifies it
    Then exactly one request is made
    And no backoff sleep is taken
    And the merged ``llm:`` block was forwarded untouched
    """
    # Arrange
    clock = FakeClock()
    adapter = _adapter(container, clock, mock_time_service)
    mock_litellm.completion.side_effect = _rejected_as_a_client_error

    # Act
    with pytest.raises(LlmApiError):
        adapter.get_completion(messages=MESSAGES)

    # Assert
    assert mock_litellm.completion.call_count == 1, (
        f"a permanent failure was retried {mock_litellm.completion.call_count} times"
    )
    assert mock_time_service.sleep_calls == [], (
        f"a permanent failure slept before failing: {mock_time_service.sleep_calls}"
    )
    assert _forwarded_params(mock_litellm.completion.call_args) == LLM_BLOCK
