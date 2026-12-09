"""Regression tests for the extraction-recall retry in ``WebScraperAdapter``.

Contract under test: when the strict ``favor_recall=False`` extraction pass
yields nothing, the adapter retries exactly once with ``favor_recall=True`` so
pages the strict heuristics reject are still recovered. Every pass must request
comment sections (``include_comments=True``) so discussion content reaches the
model, and the retry must be bounded — two empty passes yield an empty string
and cost exactly two attempts, never an unbounded loop.
"""

from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter

ARTICLE_URL = "https://example.com/article"
HTML = "<html><body><p>content</p></body></html>"


class FakeTrafilatura:
    """Hand-written stand-in for the trafilatura module recording each pass."""

    def __init__(self, results: list[str | None]):
        self._results = list(results)
        self.calls: list[dict] = []

    def extract(self, filecontent, **kwargs):
        self.calls.append(kwargs)
        return self._results.pop(0) if self._results else None


class ScraperWithFakeTrafilatura(WebScraperAdapter):
    """Adapter whose extraction dependency is the injected fake."""

    def __init__(self, fake: FakeTrafilatura):
        super().__init__(config_service=None)
        self._fake = fake

    def _get_trafilatura(self):
        return self._fake


def _render(results: list[str | None]):
    fake = FakeTrafilatura(results)
    scraper = ScraperWithFakeTrafilatura(fake)
    output = scraper._render_html_content(ARTICLE_URL, HTML)
    return output, fake.calls


def test_empty_strict_pass_is_retried_once_for_recall():
    output, calls = _render([None, "recovered text"])
    assert output == "recovered text"
    assert len(calls) == 2
    assert calls[0]["favor_recall"] is False
    assert calls[1]["favor_recall"] is True


def test_successful_strict_pass_does_not_retry():
    output, calls = _render(["content"])
    assert output == "content"
    assert len(calls) == 1
    assert calls[0]["favor_recall"] is False


def test_two_empty_passes_return_empty_and_stay_bounded():
    output, calls = _render([None, None])
    assert output == ""
    assert len(calls) == 2


def test_every_extraction_pass_requests_comments():
    _, calls = _render([None, "recovered text"])
    assert calls
    assert all(call["include_comments"] is True for call in calls)
