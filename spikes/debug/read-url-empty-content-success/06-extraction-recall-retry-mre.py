"""MRE for the extraction-recall retry in ``WebScraperAdapter``.

Proves, without touching ``src/`` or the network, that:

1. An empty first ``favor_recall=False`` pass triggers exactly one
   ``favor_recall=True`` retry that recovers the content.
2. ``include_comments=True`` is present on every extraction pass.
3. A successful first pass does not retry.
4. Two empty passes still yield an empty string (bounded, no loop).
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from replica_web_scraper_adapter import WebScraperAdapter

URL = "https://example.com/article"
HTML = "<html><body><p>content</p></body></html>"


class FakeTrafilatura:
    """Hand-written fake standing in for the trafilatura module."""

    def __init__(self, results):
        self._results = list(results)
        self.calls = []

    def extract(self, html_content, **kwargs):
        self.calls.append(kwargs)
        return self._results.pop(0) if self._results else None


class StubScraper(WebScraperAdapter):
    def __init__(self, fake):
        super().__init__(config_service=None)
        self._fake = fake

    def _get_trafilatura(self):
        return self._fake


def run_case(name, results, expected):
    fake = FakeTrafilatura(results)
    scraper = StubScraper(fake)
    out = scraper._render_html_content(URL, HTML)
    assert out == expected, f"{name}: output {out!r} != {expected!r}"
    for kwargs in fake.calls:
        assert kwargs.get("include_comments") is True, f"{name}: include_comments off"
    return fake.calls


def main():
    # 1. Empty strict pass recovers on the recall retry.
    calls = run_case("retry-recovers", [None, "recovered text"], "recovered text")
    assert len(calls) == 2, f"expected 2 passes, got {len(calls)}"
    assert calls[0]["favor_recall"] is False
    assert calls[1]["favor_recall"] is True

    # 2. A successful first pass does not retry.
    calls = run_case("first-pass-hit", ["content"], "content")
    assert len(calls) == 1, f"expected 1 pass, got {len(calls)}"
    assert calls[0]["favor_recall"] is False

    # 3. Two empty passes yield empty and cost exactly two attempts (bounded).
    calls = run_case("both-empty", [None, None], "")
    assert len(calls) == 2, f"expected 2 passes, got {len(calls)}"

    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
