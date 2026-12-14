"""The scraper recognizes an image response by its bytes, before extraction.

A remote image has no extractable text, so the fetch edge must sniff the raw
response bytes and hand back an image outcome; ``get_content`` keeps its
``str`` signature by rendering that image as its one-line reference. A text
page still extracts to Markdown, a page with nothing to extract still yields an
empty body, and a multi-frame GIF is rejected asking for a still frame, exactly
as the local read path does.
"""

from __future__ import annotations

import pytest
import responses

from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter
from teddy_executor.core.domain.models.exceptions import ImageFormatError
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
)
from tests.harness.setup.gif_fixture import build_gif
from tests.harness.setup.http_image_double import register_image_response
from tests.harness.setup.png_fixture import build_minimal_png

IMAGE_URL = "https://example.com/iu/?file=.jpg"
ARTICLE_URL = "https://example.com/article"
BLANK_URL = "https://example.com/blank"
ANIMATED_GIF_URL = "https://example.com/iu/animation.gif"

ARTICLE_HTML = """
<!DOCTYPE html>
<html>
<body>
    <div id="content">
        <div class="article">
            <h2>Main Article Title</h2>
            <p>This is the main content.</p>
        </div>
    </div>
</body>
</html>
"""

NON_EXTRACTABLE_PAGE = (
    b"<html><head></head><body><script>var a=1;</script></body></html>"
)


@responses.activate
def test_fetch_outcome_recognizes_an_image_by_its_bytes():
    """The URL hides its format in a query string; only the bytes decide."""
    png = build_minimal_png(width=4, height=3)
    register_image_response(IMAGE_URL, payload=png)

    outcome = WebScraperAdapter().fetch_outcome(IMAGE_URL)

    assert outcome.is_image is True
    assert outcome.is_failure is False
    assert outcome.image_media_type == "image/png"
    assert outcome.image_payload == png


@responses.activate
def test_get_content_renders_an_image_as_its_reference_line():
    """``get_content`` stays ``str`` by rendering the image for its two callers."""
    png = build_minimal_png(width=4, height=3)
    register_image_response(IMAGE_URL, payload=png)

    result = WebScraperAdapter().get_content(IMAGE_URL)

    assert result == image_reference_line(build_image_attachment(IMAGE_URL, png))


@responses.activate
def test_fetch_outcome_extracts_a_text_page_as_a_body():
    responses.add(
        responses.GET,
        ARTICLE_URL,
        body=ARTICLE_HTML,
        status=200,
        content_type="text/html",
    )

    outcome = WebScraperAdapter().fetch_outcome(ARTICLE_URL)

    assert outcome.is_image is False
    assert outcome.is_failure is False
    assert "Main Article Title" in outcome.body
    assert "This is the main content." in outcome.body


@responses.activate
def test_fetch_outcome_returns_a_blank_body_for_a_page_with_nothing_to_extract():
    responses.add(
        responses.GET,
        BLANK_URL,
        body=NON_EXTRACTABLE_PAGE,
        status=200,
        content_type="text/html",
    )

    outcome = WebScraperAdapter().fetch_outcome(BLANK_URL)

    assert outcome.is_image is False
    assert outcome.body == ""


@responses.activate
def test_fetch_outcome_rejects_an_animated_gif_asking_for_a_still_frame():
    gif = build_gif(frame_count=2)
    responses.add(
        responses.GET,
        ANIMATED_GIF_URL,
        body=gif,
        status=200,
        content_type="image/gif",
    )

    with pytest.raises(ImageFormatError, match="still frame"):
        WebScraperAdapter().fetch_outcome(ANIMATED_GIF_URL)
