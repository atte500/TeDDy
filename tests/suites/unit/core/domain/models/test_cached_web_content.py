"""Contract tests for the typed remote fetch outcome record."""

import pytest

from teddy_executor.core.domain.models import CachedWebContent, WebContentFetchError
from teddy_executor.core.domain.models.exceptions import TeddyError
from tests.harness.setup.png_fixture import build_minimal_png

BODY = "alpha body"
URL = "https://www.modulos.ai/mcp/"
REASON = f"405 Client Error: Method Not Allowed for url: {URL}"
PNG = build_minimal_png()


def test_a_body_record_states_its_body():
    record = CachedWebContent.of_body(BODY)

    assert record.body == BODY
    assert record.is_failure is False


def test_a_failure_record_states_the_reason():
    record = CachedWebContent.of_failure(REASON)

    assert record.failure_reason == REASON
    assert record.is_failure is True


def test_an_empty_body_stays_a_body_outcome():
    """A fetched resource may be empty; only an absent value means no body."""
    record = CachedWebContent.of_body("")

    assert record.body == ""
    assert record.is_failure is False


def test_a_failure_record_has_no_body():
    record = CachedWebContent.of_failure(REASON)

    with pytest.raises(AssertionError):
        _ = record.body


def test_a_body_record_states_no_failure_reason():
    record = CachedWebContent.of_body(BODY)

    with pytest.raises(AssertionError):
        _ = record.failure_reason


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"_body": BODY, "_failure_reason": REASON},
        {"_body": BODY, "_image": ("image/png", PNG)},
        {"_failure_reason": REASON, "_image": ("image/png", PNG)},
    ],
    ids=["no-outcome", "body-and-failure", "body-and-image", "failure-and-image"],
)
def test_a_record_holds_exactly_one_outcome(fields):
    with pytest.raises(AssertionError):
        CachedWebContent(**fields)


@pytest.mark.parametrize(
    "reason",
    ["", "   ", " \n\t "],
    ids=["empty", "blank", "whitespace"],
)
def test_a_failure_record_needs_a_stated_reason(reason):
    with pytest.raises(AssertionError):
        CachedWebContent.of_failure(reason)


def test_a_multi_line_reason_collapses_to_a_single_line():
    record = CachedWebContent.of_failure("405 Client Error:\n  Method Not Allowed")

    assert record.failure_reason == "405 Client Error: Method Not Allowed"


def test_the_fetch_error_is_a_teddy_error_naming_the_url():
    error = WebContentFetchError("405 Method Not Allowed", url=URL)

    assert isinstance(error, TeddyError)
    assert error.url == URL
    assert str(error) == "405 Method Not Allowed"


def test_an_image_record_states_its_media_type_and_payload():
    record = CachedWebContent.of_image("image/png", PNG)

    assert record.is_image is True
    assert record.is_failure is False
    assert record.image_media_type == "image/png"
    assert record.image_payload == PNG


def test_body_and_failure_records_are_not_images():
    assert CachedWebContent.of_body(BODY).is_image is False
    assert CachedWebContent.of_failure(REASON).is_image is False


def test_an_image_record_has_no_body():
    record = CachedWebContent.of_image("image/png", PNG)

    with pytest.raises(AssertionError):
        _ = record.body


def test_an_image_record_states_no_failure_reason():
    record = CachedWebContent.of_image("image/png", PNG)

    with pytest.raises(AssertionError):
        _ = record.failure_reason


@pytest.mark.parametrize("media_type", ["", "   ", "\n\t"])
def test_an_image_record_needs_a_stated_media_type(media_type):
    with pytest.raises(AssertionError):
        CachedWebContent.of_image(media_type, PNG)


def test_an_image_record_needs_a_non_empty_payload():
    with pytest.raises(AssertionError):
        CachedWebContent.of_image("image/png", b"")
