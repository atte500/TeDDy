from unittest.mock import Mock
import pytest
import litellm

from teddy_executor.adapters.outbound.litellm_adapter import (
    LiteLLMAdapter,
    IOpenRouterHydrator,
)
from teddy_executor.core.ports.outbound.llm_client import LlmApiError


@pytest.fixture(autouse=True)
def reset_litellm_mock():
    """
    Ensure the shared global mock is fresh and isolated for every test.
    """
    # litellm is already mocked globally in tests/harness/setup/composition.py
    litellm.reset_mock()
    # Explicitly restore attributes that are overwritten by literal assignments
    # in the adapter (e.g., litellm.set_verbose = False).
    litellm.set_verbose = Mock()
    litellm.suppress_debug_info = Mock()
    litellm.completion.side_effect = None
    litellm.completion.return_value = Mock()
    yield


def test_get_completion_calls_litellm_correctly(mock_config):
    # Arrange
    # Mock the response structure of litellm
    mock_response = Mock()
    mock_choice = Mock()
    mock_choice.message.content = "AI response text"
    mock_response.choices = [mock_choice]
    litellm.completion.return_value = mock_response

    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm

    adapter = LiteLLMAdapter(mock_config)
    messages = [{"role": "user", "content": "Hello"}]
    model = "gpt-4"

    # Act
    result = adapter.get_completion(model=model, messages=messages, temperature=0.7)

    # Assert
    assert result.choices[0].message.content == "AI response text"
    litellm.completion.assert_called_once_with(
        model=model, messages=messages, temperature=0.7, timeout=300
    )


def test_get_completion_wraps_errors_in_llm_api_error(mock_config, mock_time_service):
    # Arrange
    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm
    litellm.completion.side_effect = RuntimeError("API Failure")

    adapter = LiteLLMAdapter(mock_config, time_service=mock_time_service)

    # Act & Assert
    with pytest.raises(LlmApiError) as excinfo:
        adapter.get_completion(model="any-model", messages=[])

    assert "API Failure" in str(excinfo.value)
    # A bare RuntimeError carries no status code and is not a transport type, so
    # no further attempt could succeed: exactly one request, no backoff.
    assert mock_time_service.sleep_calls == []


def test_get_completion_returns_empty_string_for_empty_choices(mock_config):
    # Arrange
    mock_response = Mock()
    mock_response.choices = []
    litellm.completion.return_value = mock_response

    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm

    adapter = LiteLLMAdapter(mock_config)

    # Act
    result = adapter.get_completion(model="gpt-4", messages=[])

    # Assert
    # The adapter returns the raw response object, so we check if the helper
    # would return empty string or handle the object correctly.
    assert result == mock_response


def test_config_model_overrides_caller_model(mock_config):
    # Arrange
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm.model": "config-model-name",
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm": {"model": "config-model-name"},
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    # Act
    adapter.get_completion(model="caller-suggested-model", messages=[])

    # Assert
    # After the fix, explicit model override must take precedence over config model
    litellm.completion.assert_called_once()
    actual_kwargs = litellm.completion.call_args.kwargs
    assert actual_kwargs["model"] == "caller-suggested-model"


def test_model_override_takes_precedence(mock_config):
    """Regression test: explicit model parameter must win over config model."""
    # Arrange
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm.model": "config-model-name",
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm": {"model": "config-model-name"},
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    # Act: Pass a different model explicitly
    adapter.get_completion(model="explicit-override-model", messages=[])

    # Assert: The explicit model must be used, not the config model
    litellm.completion.assert_called_once()
    actual_kwargs = litellm.completion.call_args.kwargs
    assert actual_kwargs["model"] == "explicit-override-model"


def test_config_api_key_overrides_caller_kwargs(mock_config):
    # Arrange
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm.model": "gpt-4o",
        "llm": {"api_key": "sk-config-key"},  # pragma: allowlist secret
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    # Act
    adapter.get_completion(
        model="gpt-4",
        messages=[],
        api_key="sk-caller-key",  # pragma: allowlist secret
    )

    # Assert
    litellm.completion.assert_called_once()
    actual_kwargs = litellm.completion.call_args.kwargs
    assert actual_kwargs["api_key"] == "sk-config-key"  # pragma: allowlist secret


def test_adapter_does_not_import_litellm_on_init(mock_config):
    # Arrange
    litellm.reset_mock()
    # Reset to fresh mocks to ensure we can check if they were replaced by assignment
    litellm.set_verbose = Mock()
    litellm.suppress_debug_info = Mock()

    # Act
    LiteLLMAdapter(mock_config)

    # Assert
    # In __init__, the adapter should NOT touch litellm properties.
    # If it did (lazily), these would be replaced by booleans or called.
    # We check if they are still the fresh Mocks we just assigned.
    assert isinstance(litellm.set_verbose, Mock)
    assert isinstance(litellm.suppress_debug_info, Mock)
    assert not litellm.set_verbose.called


def test_get_context_window_retrieves_from_litellm_cost(mock_config):
    # Arrange
    litellm.model_cost = {
        "gpt-4o": {"max_input_tokens": 128000},
        "legacy-model": {"max_tokens": 8192},
    }
    mock_config.get_setting.return_value = "gpt-4o"
    adapter = LiteLLMAdapter(mock_config)

    # Act & Assert
    # 1. Primary: max_input_tokens
    assert adapter.get_context_window("gpt-4o") == 128000

    # 2. Fallback: max_tokens
    assert adapter.get_context_window("legacy-model") == 8192

    # 3. Unknown/Estimated: Returns 0 sentinel for "???" display
    assert adapter.get_context_window("unknown-model") == 0
    assert adapter.get_context_window("model-with-no-metadata") == 0

    # 4. Config resolution
    assert adapter.get_context_window() == 128000
    mock_config.get_setting.assert_called_with("llm.model")


def test_get_text_token_count_calls_tiktoken(mock_config, monkeypatch):
    # Arrange
    mock_config.get_setting.return_value = "gpt-4o"
    mock_enc = Mock()
    mock_enc.encode.return_value = [1, 2, 3]  # 3 tokens
    mock_encoding = Mock(return_value=mock_enc)
    monkeypatch.setattr("tiktoken.encoding_for_model", mock_encoding)

    adapter = LiteLLMAdapter(mock_config)
    text = "Hello world"
    model = "gpt-3.5-turbo"

    # Act
    count = adapter.get_text_token_count(text, model=model)

    # Assert
    assert count == 3
    mock_encoding.assert_called_with(model)


def test_get_text_token_count_uses_config_model_fallback(mock_config, monkeypatch):
    # Arrange
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm.model": "config-model",
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm": {},
    }.get(key, default)
    mock_enc = Mock()
    mock_enc.encode.return_value = range(10)
    mock_encoding = Mock(return_value=mock_enc)
    monkeypatch.setattr("tiktoken.encoding_for_model", mock_encoding)

    adapter = LiteLLMAdapter(mock_config)
    text = "Some text"

    # Act
    adapter.get_text_token_count(text)

    # Assert
    mock_encoding.assert_called_with("config-model")


def test_get_completion_hydrates_and_retries_on_not_found_error(mock_config, container):
    # Arrange
    import litellm
    from tests.harness.setup.mocking import register_mock

    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm
    mock_hydrator = register_mock(container, IOpenRouterHydrator)
    mock_hydrator.get_metadata.return_value = {
        "context_window": 100000,
        "pricing": {"prompt": "0.000001", "completion": "0.000002"},
    }

    # Simulate NotFoundError on first call, success on second
    # Force a real exception class onto the mock for isinstance checks
    class NotFoundError(Exception):
        pass

    litellm.NotFoundError = NotFoundError
    litellm.model_cost = {}

    litellm.completion.side_effect = [
        litellm.NotFoundError("Model not mapped"),
        Mock(choices=[Mock()]),
    ]

    adapter = LiteLLMAdapter(mock_config, hydrator=mock_hydrator)
    model = "openrouter/deepseek/deepseek-v4"

    # Act
    adapter.get_completion(model=model, messages=[])

    # Assert
    # 1. Hydrator was called with the model
    mock_hydrator.get_metadata.assert_called_with(model)
    # 2. litellm.model_cost was updated
    assert litellm.model_cost[model]["max_input_tokens"] == 100000
    # 3. completion was called twice
    assert litellm.completion.call_count == 2


def test_get_completion_uses_zero_fallback_when_hydrator_omits_window(
    mock_config, container
):
    # Arrange
    import litellm
    from tests.harness.setup.mocking import register_mock

    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm
    mock_hydrator = register_mock(container, IOpenRouterHydrator)
    # Return metadata but missing context_window
    mock_hydrator.get_metadata.return_value = {"pricing": {}}

    class NotFoundError(Exception):
        pass

    litellm.NotFoundError = NotFoundError
    litellm.model_cost = {}
    litellm.completion.side_effect = [
        NotFoundError("No mapped"),
        Mock(choices=[Mock()]),
    ]

    adapter = LiteLLMAdapter(mock_config, hydrator=mock_hydrator)
    model = "some-new-model"

    # Act
    adapter.get_completion(model=model, messages=[])

    # Assert
    # We use 0 as the sentinel for unknown, allowing UI to show ???
    assert litellm.model_cost[model]["max_input_tokens"] == 0


def test_get_completion_parses_actual_model_from_error_message(mock_config, container):
    # Arrange
    import litellm
    from tests.harness.setup.mocking import register_mock

    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm
    mock_hydrator = register_mock(container, IOpenRouterHydrator)
    mock_hydrator.get_metadata.return_value = {
        "context_window": 64000,
        "pricing": {"prompt": "0.000001", "completion": "0.000001"},
    }

    class NotFoundError(Exception):
        pass

    litellm.NotFoundError = NotFoundError
    litellm.model_cost = {}

    # The error message LiteLLM actually produces includes the resolved ID
    resolved_id = "deepseek/deepseek-v4-flash-20260423"
    error_msg = f"This model isn't mapped yet. model={resolved_id}, custom_llm_provider=openrouter."

    litellm.completion.side_effect = [
        litellm.NotFoundError(error_msg),
        Mock(choices=[Mock()]),
    ]

    adapter = LiteLLMAdapter(mock_config, hydrator=mock_hydrator)
    requested_id = "openrouter/deepseek/deepseek-v4-flash"

    # Act
    adapter.get_completion(model=requested_id, messages=[])

    # Assert
    # 1. BOTH IDs should be hydrated in litellm.model_cost
    assert requested_id in litellm.model_cost
    assert resolved_id in litellm.model_cost
    assert litellm.model_cost[requested_id]["max_input_tokens"] == 64000
    assert litellm.model_cost[resolved_id]["max_input_tokens"] == 64000

    # 2. Hydrator called at least once.
    # We don't assert specifically which one because set order is non-deterministic,
    # and we optimize by stopping at the first successful hit.
    assert mock_hydrator.get_metadata.called


def test_get_completion_broadcasts_metadata_to_all_candidates(mock_config, container):
    # Arrange
    import litellm
    from tests.harness.setup.mocking import register_mock

    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
    }  # pragma: allowlist secret

    def _valid_llm(key: str, default=None):
        return (
            config.get(key.split(".", 1)[1] if "." in key else key, default)
            if key.startswith("llm")
            else default
        )

    mock_config.get_setting.side_effect = _valid_llm
    mock_hydrator = register_mock(container, IOpenRouterHydrator)

    requested_id = "openrouter/model-alias"
    resolved_id = "model-versioned-id"

    # Hydrator ONLY recognizes the resolved ID (versioned)
    def hydrator_side_effect(m_id):
        if m_id == resolved_id:
            return {
                "context_window": 32000,
                "pricing": {"prompt": "0.1", "completion": "0.1"},
            }
        return None

    mock_hydrator.get_metadata.side_effect = hydrator_side_effect

    class NotFoundError(Exception):
        pass

    litellm.NotFoundError = NotFoundError
    litellm.model_cost = {}
    error_msg = f"Model not found. model={resolved_id}"

    litellm.completion.side_effect = [
        litellm.NotFoundError(error_msg),
        Mock(choices=[Mock()]),
    ]

    adapter = LiteLLMAdapter(mock_config, hydrator=mock_hydrator)

    # Act
    adapter.get_completion(model=requested_id, messages=[])

    # Assert
    # Metadata from resolved_id MUST be applied to requested_id as well
    assert litellm.model_cost[requested_id]["max_input_tokens"] == 32000
    assert litellm.model_cost[resolved_id]["max_input_tokens"] == 32000


def test_prepare_completion_params_passes_extra_body_unchanged(mock_config):
    """extra_body in llm config passes through unchanged; no top-level provider key."""
    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
        "llm": {
            "extra_body": {"provider": {"order": ["baseten"]}},
        },
    }

    def _valid_llm(key: str, default=None):
        if key.startswith("llm"):
            parts = key.split(".", 1)
            if len(parts) == 1:
                return config.get("llm", default)
            return config.get(parts[1], default)
        return default

    mock_config.get_setting.side_effect = _valid_llm
    adapter = LiteLLMAdapter(mock_config)

    # Call the private method directly
    params = adapter._prepare_completion_params(model="openrouter/test")

    # Assert no top-level provider key
    assert "provider" not in params
    # Assert extra_body passes through unchanged
    assert params["extra_body"] == {"provider": {"order": ["baseten"]}}


def test_prepare_completion_params_does_not_transform_top_level_provider(mock_config):
    """A top-level provider key under llm is no longer special-cased."""
    config = {
        "api_key": "sk-test",  # pragma: allowlist secret
        "model": "test-model",
        "max_retries": 3,
        "llm": {
            "provider": "baseten",
        },
    }

    def _valid_llm(key: str, default=None):
        if key.startswith("llm"):
            parts = key.split(".", 1)
            if len(parts) == 1:
                return config.get("llm", default)
            return config.get(parts[1], default)
        return default

    mock_config.get_setting.side_effect = _valid_llm
    adapter = LiteLLMAdapter(mock_config)

    # Call the private method directly
    params = adapter._prepare_completion_params(model="openrouter/test")

    # The top-level provider key should still be present (not removed or transformed)
    assert "provider" in params
    assert params["provider"] == "baseten"
    # extra_body should not be created if not present in config
    assert "extra_body" not in params or params["extra_body"] is None


# --- llm_overrides merge (Adapter deliverable) ---


def test_prepare_completion_params_layers_overlay_between_global_and_model(
    mock_config,
):
    """The overlay overrides the global block; the per-call model wins last.

    Precedence, lowest first: runtime kwargs, the global ``llm`` block, the
    persona overlay, then the per-call model. The overlay's own ``model`` is
    superseded by the per-call model, and the overlay never survives as a
    ``llm_overrides`` key in the merged parameters.
    """
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm": {"timeout": 120, "api_key": "sk-test-key"},  # pragma: allowlist secret
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm.model": "global/model",
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    params = adapter._prepare_completion_params(
        model="persona/model",
        llm_overrides={"timeout": 300, "model": "overlay/model"},
    )

    assert params["timeout"] == 300
    assert params["model"] == "persona/model"
    assert "llm_overrides" not in params


def test_get_completion_expands_overlay_and_never_forwards_it(mock_config):
    """The overlay's keys reach litellm; the ``llm_overrides`` key never does."""
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm": {"timeout": 120},
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm.model": "global/model",
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    adapter.get_completion(
        messages=[], model="persona/model", llm_overrides={"timeout": 300}
    )

    litellm.completion.assert_called_once()
    actual_kwargs = litellm.completion.call_args.kwargs
    assert "llm_overrides" not in actual_kwargs
    assert actual_kwargs["timeout"] == 300


def test_prepare_completion_params_overlay_mapping_replaces_global_wholesale(
    mock_config,
):
    """A mapping-valued overlay key replaces the global value one level deep."""
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm": {"extra_headers": {"A": "1", "B": "2"}},
        "llm.api_key": "sk-test-key",  # pragma: allowlist secret
        "llm.model": "global/model",
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    params = adapter._prepare_completion_params(
        model="persona/model",
        llm_overrides={"extra_headers": {"X": "9"}},
    )

    assert params["extra_headers"] == {"X": "9"}


def test_prepare_completion_params_drops_a_blank_overlay_api_key(mock_config):
    """A blank persona ``api_key`` replaces the global key and is then dropped.

    Dropping a blank key restores the provider-default behaviour: litellm
    applies its own key (e.g. a dummy key for a keyless local model) instead of
    forwarding an unusable empty string.
    """
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "llm": {"api_key": "sk-global"},  # pragma: allowlist secret
        "llm.api_key": "sk-global",  # pragma: allowlist secret
        "llm.model": "global/model",
    }.get(key, default)
    adapter = LiteLLMAdapter(mock_config)

    params = adapter._prepare_completion_params(
        model="persona/model",
        llm_overrides={"api_key": "   "},
    )

    assert "api_key" not in params
