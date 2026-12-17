import pytest

from tests.harness.setup.litellm_doubles import EmptyContentLitellmProvider


def test_mock_llm_client_defaults(mock_llm_client):
    """
    Verifies that the LLM client mock provided by the harness has
    sensible defaults aligned with the telemetry requirements.
    """
    # Existing defaults (verified during Orientation)
    assert mock_llm_client.get_token_count([], model="test") == 100
    assert mock_llm_client.get_completion_cost(None) == 0.01

    # New requirement for telemetry
    # This should return 0 (from the base class) or a Mock object (if not set)
    # We want it to return 128000 for realistic tests.
    assert mock_llm_client.get_context_window() == 128000


def test_empty_content_provider_defaults_to_zero_response_cost():
    """An unconfigured provider bills nothing, keeping existing callers honest."""
    provider = EmptyContentLitellmProvider()

    response = provider.completion(model="openai/empty-model")

    assert response._hidden_params["response_cost"] == pytest.approx(0.0)


def test_empty_content_provider_reports_a_configurable_response_cost():
    """A configured cost rides on the response's reported-cost field."""
    provider = EmptyContentLitellmProvider(response_cost=0.0042)

    response = provider.completion(model="openai/empty-model")

    assert response._hidden_params["response_cost"] == pytest.approx(0.0042)
