"""Sandbox replica of ``WebScraperAdapter`` with the extraction-recall retry.

The real adapter lives at
``src/teddy_executor/adapters/outbound/web_scraper_adapter.py``. This replica
reproduces only the method under change — ``_render_html_content`` — plus the
small ``_extract_markdown`` helper it delegates to, and inherits everything
else unchanged from the real class.

Delta under test:

- ``include_comments=True`` (trafilatura's own default) on every extraction
  pass, so comment/discussion sections reach the model instead of being
  dropped.
- A single ``favor_recall=True`` retry when the first ``favor_recall=False``
  pass yields nothing, recovering pages the strict heuristics reject.

Every dependency resolves from the real ``src/`` package; only the class's
method body is swapped in by the proof script.
"""

from teddy_executor.adapters.outbound.web_scraper_adapter import (
    WebScraperAdapter as _RealWebScraperAdapter,
)


class WebScraperAdapter(_RealWebScraperAdapter):
    """Replica of the real adapter with the extraction-recall retry applied."""

    def _render_html_content(self, url: str, html_content: str) -> str:
        """Converts fetched HTML to markdown, retrying once for recall."""
        is_github_domain = (
            "github.com" in url or "localhost" in url or "127.0.0.1" in url
        )
        if is_github_domain and ("/issues/" in url or "/pull/" in url):
            github_content = self._extract_github_conversation(html_content)
            if github_content:
                return github_content

        trafilatura = self._get_trafilatura()
        markdown_content = self._extract_markdown(
            trafilatura, url, html_content, favor_recall=False
        )
        if not markdown_content:
            markdown_content = self._extract_markdown(
                trafilatura, url, html_content, favor_recall=True
            )
        return markdown_content or ""

    @staticmethod
    def _extract_markdown(
        trafilatura, url: str, html_content: str, *, favor_recall: bool
    ) -> str | None:
        """Runs trafilatura markdown extraction with the shared option set."""
        return trafilatura.extract(
            html_content,
            url=url,
            output_format="markdown",
            include_links=True,
            include_formatting=True,
            favor_recall=favor_recall,
            include_comments=True,
            include_tables=True,
        )
