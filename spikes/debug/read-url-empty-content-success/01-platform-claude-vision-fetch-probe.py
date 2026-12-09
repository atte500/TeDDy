"""Probe which WebScraperAdapter branch yields nothing for the reported URL."""

from __future__ import annotations

import sys

from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter

URL = "https://platform.claude.com/docs/en/build-with-claude/vision"


def main() -> int:
    adapter = WebScraperAdapter()
    print(f"url: {URL}")

    try:
        html = adapter._fetch_with_rotation(URL)
    except Exception as exc:
        print(f"_fetch_with_rotation raised: {type(exc).__name__}: {exc}")
        return 0

    print(f"_fetch_with_rotation: {type(html).__name__}, length={len(html) if html else 0}")
    if not html:
        print("branch: no HTML fetched -> _get_content_impl returns ''")
        print(f"get_content length: {len(adapter.get_content(URL))}")
        return 0

    print(f"html head: {html[:200]!r}")

    rendered = adapter._render_html_content(URL, html)
    print(f"_render_html_content: length={len(rendered)}")
    if rendered:
        print(f"rendered head: {rendered[:300]!r}")

    trafilatura = adapter._get_trafilatura()
    recall = trafilatura.extract(
        html,
        url=URL,
        output_format="markdown",
        include_links=True,
        include_formatting=True,
        favor_recall=True,
        include_comments=False,
        include_tables=True,
    )
    print(f"favor_recall extraction: length={len(recall) if recall else 0}")

    print(f"get_content length: {len(adapter.get_content(URL))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
