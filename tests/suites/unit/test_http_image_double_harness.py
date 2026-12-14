"""Harness test for the ``responses``-driven HTTP image double.

The scraper fetches with ``requests.get``, which the urllib-only
``FakeHTTPResponse`` cannot double. This double registers deterministic image
bytes through ``responses`` so a byte-sniffing path is driven with no network.
"""

import requests
import responses

from tests.harness.setup.http_image_double import register_image_response
from tests.harness.setup.png_fixture import build_minimal_png

IMAGE_URL = "https://example.com/iu/?file=.jpg"


@responses.activate
def test_image_double_serves_the_canonical_png_with_no_network():
    served = register_image_response(IMAGE_URL)

    response = requests.get(IMAGE_URL)

    assert served == build_minimal_png()
    assert response.content == served
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert response.headers["Content-Type"] == "image/png"
    assert len(responses.calls) == 1


@responses.activate
def test_image_double_serves_a_supplied_payload_verbatim():
    custom = build_minimal_png(width=4, height=3)

    served = register_image_response(IMAGE_URL, payload=custom)

    response = requests.get(IMAGE_URL)

    assert served == custom
    assert response.content == custom


@responses.activate
def test_image_double_declares_a_content_type_independently_of_the_bytes():
    """The header may disagree with the bytes, so a sniff must read ``.content``."""
    register_image_response(IMAGE_URL, content_type="image/jpeg")

    response = requests.get(IMAGE_URL)

    assert response.headers["Content-Type"] == "image/jpeg"
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
