"""Contract tests: the empty model response failure carries the canonical hint.

An empty or whitespace-only completion raises ``EmptyModelResponseError`` so
the turn can be recorded as a validation failure. The exception's default
message is the single source of the observation-plus-directive hint that the
failure report and the replan context both carry.
"""

from teddy_executor.core.domain.models.exceptions import (
    EmptyModelResponseError,
    TeddyError,
)

CANONICAL_MESSAGE = (
    "Empty model response. **Hint:** This often happens due to exhausting the "
    "model's thinking budget. Focus on the highest-priority item only for this turn."
)


def test_empty_model_response_error_is_a_teddy_error():
    """The empty-response failure belongs to the project error hierarchy."""
    assert issubclass(EmptyModelResponseError, TeddyError)


def test_default_message_is_the_canonical_hint():
    """Raising with no message yields the exact observation-plus-directive hint."""
    assert str(EmptyModelResponseError()) == CANONICAL_MESSAGE


def test_default_message_hedges_the_cause_and_offers_the_directive():
    """The hint states an observation, then the one-item directive."""
    message = str(EmptyModelResponseError())

    assert message.startswith("Empty model response.")
    assert "**Hint:** This often happens due to exhausting" in message
    assert message.endswith("Focus on the highest-priority item only for this turn.")
