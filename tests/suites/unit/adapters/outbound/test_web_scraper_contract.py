from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter
from teddy_executor.core.ports.outbound.web_scraper import WebScraper
from teddy_executor.core.ports.outbound import IConfigService
from tests.harness.setup.mocking import POSIXPathMock


def test_web_scraper_contract_accepts_extraction_hints():
    """
    The WebScraper port and adapter should accept optional extraction hints
    to allow the caller (e.g., ContextService) to request specific parsing behavior.
    """
    mock_config = POSIXPathMock(spec=IConfigService)
    scraper = WebScraperAdapter(config_service=mock_config)

    # Mocking internal fetch methods to ensure we don't hit the network and
    # focusing only on the signature validation.
    scraper._fetch_with_rotation = POSIXPathMock(return_value=("<html></html>", b""))

    # Also mock trafilatura since it will attempt to extract from the mock HTML
    mock_trafilatura = POSIXPathMock()
    mock_trafilatura.extract.return_value = "Mocked Markdown"
    scraper._get_trafilatura = POSIXPathMock(return_value=mock_trafilatura)

    # This should NOT raise a TypeError now
    scraper.get_content("https://example.com", include_comments=True)


def test_web_scraper_contract_is_implemented_by_adapter():
    """Verification that the adapter still satisfies the Protocol."""
    mock_config = POSIXPathMock(spec=IConfigService)
    scraper: WebScraper = WebScraperAdapter(config_service=mock_config)
    assert isinstance(scraper, WebScraper)


def test_web_scraper_first_pass_uses_strict_recall_with_comments():
    # Arrange
    adapter = WebScraperAdapter()

    # Mock trafilatura and the internal rotation fetcher
    mock_trafilatura = POSIXPathMock()
    # Generate 5 lines of markdown
    mock_trafilatura.extract.return_value = "Line 1\nLine 2\nLine 3\nLine 4\nLine 5"
    adapter._get_trafilatura = POSIXPathMock(return_value=mock_trafilatura)
    adapter._fetch_with_rotation = POSIXPathMock(
        return_value=("<html>Dummy</html>", b"")
    )

    # Act
    adapter.get_content("http://example.com")

    # Assert: a successful first pass uses strict recall (favor_recall=False, so
    # no retry fires) while still requesting comment sections.
    mock_trafilatura.extract.assert_called_once_with(
        "<html>Dummy</html>",
        url="http://example.com",
        output_format="markdown",
        include_links=True,
        include_formatting=True,
        favor_recall=False,  # Strict first pass; favor_recall=True is the retry only
        include_comments=True,  # Comment sections reach the model
        include_tables=True,
    )


def test_web_scraper_returns_the_extracted_body_verbatim():
    """
    Scenario: the adapter extracts, the coordinator caps.

    Given a remote URL whose extracted markdown exceeds read.max_lines,
    When it is fetched through the scraper,
    Then the full, untruncated content is returned,
    And the announced read cap is the coordinator's alone to apply.
    """
    # Arrange: a 5-line body with the READ cap configured at 3.
    mock_config = POSIXPathMock(spec=IConfigService)
    mock_config.get_setting.return_value = 3

    adapter = WebScraperAdapter(config_service=mock_config)

    full_content = "Line 1\nLine 2\nLine 3\nLine 4\nLine 5"
    mock_trafilatura = POSIXPathMock()
    mock_trafilatura.extract.return_value = full_content
    adapter._get_trafilatura = POSIXPathMock(return_value=mock_trafilatura)
    adapter._fetch_with_rotation = POSIXPathMock(
        return_value=("<html>Dummy</html>", b"")
    )

    # Act
    result = adapter.get_content("http://example.com")

    # Assert: the configured read cap is not applied anywhere in the adapter.
    assert result == full_content


def test_the_scraper_port_requires_the_structured_fetch_outcome():
    """The port now requires the byte-carrying outcome method, not just text."""

    class _TextOnlyScraper:
        def get_content(self, url: str, **_kwargs) -> str:
            return ""

    assert isinstance(_TextOnlyScraper(), WebScraper) is False


def test_fetch_outcome_returns_a_body_outcome_over_the_extracted_text():
    adapter = WebScraperAdapter()
    full_content = "Line 1\nLine 2\nLine 3"
    mock_trafilatura = POSIXPathMock()
    mock_trafilatura.extract.return_value = full_content
    adapter._get_trafilatura = POSIXPathMock(return_value=mock_trafilatura)
    adapter._fetch_with_rotation = POSIXPathMock(
        return_value=("<html>Dummy</html>", b"")
    )

    outcome = adapter.fetch_outcome("http://example.com")

    assert outcome.is_failure is False
    assert outcome.is_image is False
    assert outcome.body == full_content
