from teddy_executor.core.domain.models.exceptions import (
    InvalidSessionNameError,
    TeddyError,
)


def test_invalid_session_name_error_is_a_teddy_error():
    assert issubclass(InvalidSessionNameError, TeddyError), (
        "InvalidSessionNameError must inherit TeddyError so the boundary "
        "reports a domain rejection instead of an unhandled defect"
    )


def test_invalid_session_name_error_carries_the_rejected_fragment():
    error = InvalidSessionNameError("../escape", "must not contain a path separator")

    assert error.fragment == "../escape"
    assert error.reason == "must not contain a path separator"


def test_invalid_session_name_error_message_names_fragment_and_reason():
    error = InvalidSessionNameError("   ", "must not be empty or whitespace-only")

    message = str(error)
    assert "'   '" in message
    assert "must not be empty or whitespace-only" in message
