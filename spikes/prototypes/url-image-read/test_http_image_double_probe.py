"""Harness probe: can `responses` serve raw image bytes offline through requests?

Run under the automated test runner:
    uv run pytest spikes/prototypes/url-image-read/ -q

Proves the [Harness] unknown for url-image-read: a deterministic offline HTTP
double can return an image body (exact bytes) plus a declared media type, so the
scraper path can sniff magic bytes without network.
"""

import base64
import responses
import requests


# A valid 1x1 PNG (67 bytes). Its magic bytes are PNG, but the URL below hides the
# format and the response declares image/jpeg, so only byte sniffing can tell.
PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


@responses.activate
def test_responses_serves_raw_image_bytes_offline():
    url = "https://example.com/iu/?file=.jpg"
    responses.add(
        responses.GET, url, body=PNG_1X1, status=200, content_type="image/jpeg"
    )

    response = requests.get(url)

    assert response.status_code == 200
    # Bytes survive the double byte-for-byte: a magic-byte sniff has its input.
    assert response.content == PNG_1X1
    assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    # The declared media type is independent of the bytes (URL hides the format).
    assert response.headers["Content-Type"] == "image/jpeg"
    # `.text` is a lossy decode, not the bytes; a sniff must read `.content`.
    assert response.text.encode("utf-8", "ignore") != PNG_1X1
    # Only one offline call was made.
    assert len(responses.calls) == 1


@responses.activate
def test_responses_serves_image_with_no_path_suffix():
    url = "https://example.com/iu/12345"
    responses.add(
        responses.GET, url, body=PNG_1X1, content_type="image/png"
    )

    response = requests.get(url)

    assert response.content == PNG_1X1
    assert response.headers["Content-Type"] == "image/png"
