"""Harness tests for ``FakeWebScraper``."""

import pytest

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.ports.outbound import IWebScraper
from tests.harness.setup.fake_web_scraper import FakeWebScraper
from tests.harness.setup.png_fixture import build_minimal_png

PDF_URL = "https://example.com/a.pdf"
OTHER_PDF_URL = "https://example.com/b.pdf"
PNG = build_minimal_png()


def test_get_content_returns_the_scripted_body():
    fake = FakeWebScraper(contents={PDF_URL: "alpha"})

    assert fake.get_content(PDF_URL) == "alpha"
    assert fake.calls == [(PDF_URL, {})]


def test_get_content_records_extraction_hints():
    fake = FakeWebScraper(contents={PDF_URL: "alpha"})

    assert fake.get_content(PDF_URL, include_comments=True) == "alpha"
    assert fake.calls == [(PDF_URL, {"include_comments": True})]


def test_get_content_raises_the_scripted_failure():
    failure = TimeoutError("network unreachable")
    fake = FakeWebScraper(failures={PDF_URL: failure})

    with pytest.raises(TimeoutError):
        fake.get_content(PDF_URL)

    assert fake.calls == [(PDF_URL, {})]


def test_unscripted_url_is_rejected_loudly():
    fake = FakeWebScraper(contents={PDF_URL: "alpha"})

    with pytest.raises(AssertionError, match=OTHER_PDF_URL):
        fake.get_content(OTHER_PDF_URL)


def test_fake_satisfies_the_scraper_port():
    assert isinstance(FakeWebScraper(), IWebScraper)


def test_fake_web_scraper_fixture_registers_in_container(container, fake_web_scraper):
    assert container.resolve(IWebScraper) is fake_web_scraper


def test_fetch_outcome_returns_a_body_outcome_for_scripted_text():
    fake = FakeWebScraper(contents={PDF_URL: "alpha"})

    outcome = fake.fetch_outcome(PDF_URL)

    assert outcome == CachedWebContent.of_body("alpha")
    assert fake.calls == [(PDF_URL, {})]


def test_fetch_outcome_returns_an_image_outcome_when_scripted():
    fake = FakeWebScraper(images={PDF_URL: ("image/png", PNG)})

    outcome = fake.fetch_outcome(PDF_URL)

    assert outcome.is_image is True
    assert outcome.image_media_type == "image/png"
    assert outcome.image_payload == PNG


def test_fetch_outcome_raises_the_scripted_failure():
    failure = TimeoutError("network unreachable")
    fake = FakeWebScraper(failures={PDF_URL: failure})

    with pytest.raises(TimeoutError):
        fake.fetch_outcome(PDF_URL)
