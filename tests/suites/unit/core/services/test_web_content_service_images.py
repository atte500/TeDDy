"""Coordinator tests for a fetched image outcome.

An image response yields no extractable text, so the coordinator must learn the
structured outcome from the scraper: ``fetch_one`` renders it as its one-line
reference for the two ``str`` consumers (``WebReadAction`` and the reviewer
preview), while ``fetch_many`` hands the outcome itself to context assembly.
Only the structured fetch can carry raw bytes, so these tests drive the
coordinator over the scraper double's scripted image outcome.
"""

from __future__ import annotations

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.services.web_content_service import WebContentService
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
)
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper
from tests.harness.setup.png_fixture import build_minimal_png

IMAGE_URL = "https://example.com/iu/?file=.jpg"
SESSION_ROOT = ".teddy/sessions/20260101_120000-demo"


def _service(png: bytes) -> WebContentService:
    return WebContentService(
        web_scraper=FakeWebScraper(images={IMAGE_URL: ("image/png", png)}),
        cache=FakeWebContentCache(),
    )


def test_fetch_one_renders_a_fetched_image_as_its_reference_line():
    png = build_minimal_png(width=4, height=3)
    service = _service(png)

    result = service.fetch_one(IMAGE_URL, session_root=SESSION_ROOT)

    assert result == image_reference_line(build_image_attachment(IMAGE_URL, png))


def test_fetch_many_hands_the_image_outcome_to_context_assembly():
    png = build_minimal_png(width=4, height=3)
    service = _service(png)

    outcomes = service.fetch_many([IMAGE_URL], session_root=SESSION_ROOT)

    outcome = outcomes[IMAGE_URL]
    assert outcome.is_image is True
    assert outcome.is_failure is False
    assert outcome.image_media_type == "image/png"
    assert outcome.image_payload == png


def _cached_image_service(png: bytes) -> tuple[WebContentService, FakeWebScraper]:
    """A service whose cache already holds an image and whose scraper fails loudly.

    ``FakeWebScraper`` with no scripts rejects any URL, so a passing test proves
    the cached image was served rather than re-fetched.
    """
    scraper = FakeWebScraper()
    cache = FakeWebContentCache(
        entries={IMAGE_URL: CachedWebContent.of_image("image/png", png)}
    )
    return WebContentService(web_scraper=scraper, cache=cache), scraper


def test_a_cached_image_is_served_without_a_refetch():
    png = build_minimal_png(width=4, height=3)
    service, scraper = _cached_image_service(png)

    outcomes = service.fetch_many([IMAGE_URL], session_root=SESSION_ROOT)

    assert outcomes[IMAGE_URL].is_image is True
    assert outcomes[IMAGE_URL].image_payload == png
    assert scraper.calls == [], "a cached image must never be re-fetched"


def test_fetch_one_renders_a_cached_image_without_a_refetch():
    png = build_minimal_png(width=4, height=3)
    service, scraper = _cached_image_service(png)

    result = service.fetch_one(IMAGE_URL, session_root=SESSION_ROOT)

    assert result == image_reference_line(build_image_attachment(IMAGE_URL, png))
    assert scraper.calls == [], "a cached image must never be re-fetched"
