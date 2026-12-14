"""Offline HTTP double serving image responses through ``responses``.

The scraper fetches with ``requests.get``, which the urllib-only
``FakeHTTPResponse`` cannot intercept. This helper registers an image endpoint
with the ``responses`` library so a byte-sniffing path is driven with exact
bytes and a declared media type, and with no network access.
"""

from __future__ import annotations

from typing import Optional

import responses

from tests.harness.setup.png_fixture import build_minimal_png

DEFAULT_IMAGE_CONTENT_TYPE = "image/png"
DEFAULT_HTTP_STATUS = 200


def register_image_response(
    url: str,
    payload: Optional[bytes] = None,
    content_type: str = DEFAULT_IMAGE_CONTENT_TYPE,
) -> bytes:
    """Register an image response for ``url`` and return the bytes it serves.

    Must run inside a ``responses``-activated scope (a test decorated with
    ``@responses.activate``); this helper registers only and does not activate.
    ``payload`` defaults to the canonical minimal PNG. ``content_type`` may
    deliberately disagree with the bytes, so a caller can prove only a
    magic-byte sniff identifies the format when the header lies.
    """
    served = build_minimal_png() if payload is None else payload
    responses.add(
        responses.GET,
        url,
        body=served,
        status=DEFAULT_HTTP_STATUS,
        content_type=content_type,
    )
    return served
