import ssl

import pytest
import litellm
from tests.harness.setup.fake_clock import FakeClock, sleep_advancing_clock
from tests.harness.setup.mocking import POSIXPathMock
from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.ports.outbound.llm_client import LlmApiError


def _adapter_with_advancing_clock(mock_config, mock_time_service):
    """Builds the adapter over a scripted clock its own retry sleeps advance.

    The retry budget ends on elapsed monotonic time, so a suite scripting a
    recurring transport failure must move that clock; otherwise the loop never
    reaches its deadline and the test hangs instead of failing.
    """
    clock = FakeClock()
    mock_time_service.sleep.side_effect = sleep_advancing_clock(
        clock, mock_time_service.sleep_calls
    )
    return LiteLLMAdapter(
        config_service=mock_config,
        time_service=mock_time_service,
        monotonic=clock,
    )


def test_litellm_adapter_retries_on_ssl_error(
    monkeypatch, mock_time_service, mock_config
):
    """
    Test that the adapter retries the completion call on specific SSL errors.
    """
    # Arrange: the shared config double answers per key. A blanket dict return
    # value would answer ``llm.stream`` with the model name, which preflight
    # reads as a truthy flag and rejects.
    adapter = _adapter_with_advancing_clock(mock_config, mock_time_service)

    # Setup the success response using POSIXPathMock for external library consistency
    mock_response = POSIXPathMock()
    mock_choice = POSIXPathMock()
    mock_choice.message.content = "Success"
    mock_response.choices = [mock_choice]

    # Track calls manually since we are using monkeypatch
    call_count = 0
    error_msg = "SSLV3_ALERT_BAD_RECORD_MAC"

    def mock_completion(**kwargs):
        nonlocal call_count
        call_count += 1
        if call_count < 3:
            # A real SSLError is an OSError, so it is a transport failure that
            # another attempt can fix.
            raise ssl.SSLError(error_msg)
        return mock_response

    monkeypatch.setattr(litellm, "completion", mock_completion)

    # Act
    result = adapter.get_completion(
        messages=[{"role": "user", "content": "hello"}], model="gpt-4o"
    )

    # Assert
    assert result == mock_response
    assert result.choices[0].message.content == "Success"
    assert call_count == 3
    assert mock_time_service.sleep_calls == [0.5, 1.0]


def test_litellm_adapter_exhausts_retries(monkeypatch, mock_time_service, mock_config):
    """
    A transport failure that never clears exhausts the window and raises.
    """
    # Arrange: the shared config double answers per key, so ``llm.stream``
    # stays absent and preflight passes.
    adapter = _adapter_with_advancing_clock(mock_config, mock_time_service)

    call_count = 0
    error_msg = "SSLV3_ALERT_BAD_RECORD_MAC"

    def mock_completion(**kwargs):
        nonlocal call_count
        call_count += 1
        raise ssl.SSLError(error_msg)

    monkeypatch.setattr(litellm, "completion", mock_completion)

    # Act / Assert
    with pytest.raises(LlmApiError) as excinfo:
        adapter.get_completion(
            messages=[{"role": "user", "content": "hello"}], model="gpt-4o"
        )

    # The window bounds the retrying, so the loop terminates on its own instead
    # of repeating a transport failure forever.
    assert "LLM Completion failed" in str(excinfo.value)
    assert call_count > 1, "a transport failure was not retried"
    assert len(mock_time_service.sleep_calls) == call_count - 1
    assert "attempt" in str(excinfo.value)
