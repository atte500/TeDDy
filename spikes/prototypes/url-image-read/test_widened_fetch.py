"""Prototype: prove the fetch edge can classify an image by its bytes.

Run under the automated test runner:
    uv run pytest spikes/prototypes/url-image-read/ -q

Resolves the [Technical] raw-bytes-availability unknown for url-image-read. The
adapter discards `response.content` when `_fetch_with_ua` returns
`_Answered(response.text)`, but the bytes exist at the moment the response is
answered. This probe shows a magic-byte sniff on `response.content` identifies an
image whose URL hides the format, while the suffix rule cannot, and that a text
response is left to the existing extraction path.
"""

import base64

import pytest
import requests
import responses

from teddy_executor.core.domain.models.exceptions import ImageFormatError
from teddy_executor.core.utils.images import (
    build_image_attachment,
    is_image_source,
    sniff_media_type,
)


# A valid 1x1 PNG. Its path is /iu/ with the suffix in the query string, so a
# name rule fails while the bytes are unambiguous.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@responses.activate
def test_bytes_decide_image_where_the_url_hides_the_format():
    url = "https://example.com/iu/?file=.jpg"
    responses.add(responses.GET, url, body=PNG_1X1, content_type="image/jpeg")

    response = requests.get(url)
    response.raise_for_status()

    # The URL's path is /iu/ with the suffix in the query, so a name rule fails.
    assert is_image_source(url) is False
    # The bytes are the authority: the payload is PNG though the header says JPEG.
    assert sniff_media_type(response.content) == "image/png"

    attachment = build_image_attachment(url, response.content)
    assert attachment.media_type == "image/png"
    assert (attachment.width, attachment.height) == (1, 1)
    assert attachment.byte_size == len(PNG_1X1)
    assert attachment.digest.startswith("sha256:")
    assert attachment.path == url


@responses.activate
def test_text_response_is_not_an_image():
    url = "https://example.com/article"
    responses.add(
        responses.GET,
        url,
        body="<html><body><p>Hello</p></body></html>",
        content_type="text/html",
    )

    response = requests.get(url)
    response.raise_for_status()

    # A text response fails the byte sniff, so the image branch is not taken.
    with pytest.raises(ImageFormatError):
        sniff_media_type(response.content)
    # The existing extraction path still has its input.
    assert "<p>Hello</p>" in response.text
