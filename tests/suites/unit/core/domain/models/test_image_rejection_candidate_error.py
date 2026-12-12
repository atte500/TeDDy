from teddy_executor.core.domain.models.exceptions import (
    ImageRejectionCandidateError,
    TeddyError,
)


def test_image_rejection_candidate_error_is_a_teddy_error():
    assert issubclass(ImageRejectionCandidateError, TeddyError), (
        "ImageRejectionCandidateError must inherit TeddyError so the boundary "
        "reports a domain signal instead of an unhandled defect"
    )


def test_image_rejection_candidate_error_carries_model_and_digests():
    error = ImageRejectionCandidateError(
        model="openrouter/deepseek/deepseek-chat-v3.1",
        digests=["sha256:aaa", "sha256:bbb"],
        cause=RuntimeError("provider said no"),
    )

    assert error.model == "openrouter/deepseek/deepseek-chat-v3.1"
    assert error.digests == ("sha256:aaa", "sha256:bbb")


def test_image_rejection_candidate_error_carries_the_original_cause():
    cause = RuntimeError("provider said no")

    error = ImageRejectionCandidateError("some-model", ["sha256:aaa"], cause)

    assert error.cause is cause


def test_image_rejection_candidate_error_message_names_the_model():
    error = ImageRejectionCandidateError(
        "vision-less-model", ["sha256:aaa"], RuntimeError("boom")
    )

    assert "vision-less-model" in str(error)
