"""MRE: a tolerated web fetch failure stays silent, states its reason, and is not retried.

Expectation under test: when one URL in a payload cannot be fetched, the
operator console says nothing at all, a DEBUG run still shows the URL and the
failure reason with no stack trace, and a second turn in the same session costs
no further network attempt because the session cache holds the outcome.

Run the proof:
    uv run python spikes/debug/web-fetch-traceback-console/01-tolerated-fetch-traceback-mre.py

Exit code 0 means the console stayed clean at the default INFO level, no stack
trace was rendered, the reason is reachable at DEBUG, and two consecutive turns
cost exactly one fetch attempt.
"""

import io
import logging
import sys
from typing import Any, Mapping, Optional

import requests

from teddy_executor.core.services.web_content_service import WebContentService

FAILING_URL = "https://www.modulos.ai/mcp/"
SESSION_ROOT = ".teddy/sessions/mre/01"


class _FailingScraper:
    """Raises the scraper port's documented fetch failure for every URL."""

    def __init__(self) -> None:
        self.attempts = 0

    def get_content(self, url: str, **_kwargs: Any) -> str:
        self.attempts += 1
        raise requests.exceptions.HTTPError(
            f"405 Client Error: Method Not Allowed for url: {url}"
        )


class _MemoryCache:
    """A session cache persisting every merged outcome for its lifetime."""

    def __init__(self) -> None:
        self.entries: dict[str, Any] = {}

    def load_entries(self, session_root: Optional[str] = None) -> dict[str, Any]:
        return dict(self.entries) if session_root is not None else {}

    def merge_entries(
        self, session_root: Optional[str], entries: Mapping[str, Any]
    ) -> None:
        if session_root is None:
            return
        self.entries.update(entries)


def _install_console_logging(buffer: io.StringIO, level: int) -> None:
    """Mirror the real console: one stderr handler with the bare message format."""
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logging.Formatter("%(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


def main() -> int:
    scraper = _FailingScraper()
    service = WebContentService(web_scraper=scraper, cache=_MemoryCache())

    # Turn one runs at DEBUG, so the tolerated failure's own record is
    # observable while the payload stays the surface that explains the gap.
    debug = io.StringIO()
    _install_console_logging(debug, logging.DEBUG)
    first = service.fetch_many([FAILING_URL], session_root=SESSION_ROOT)
    debug_view = debug.getvalue()

    # Turn two runs at the default INFO level: a recorded outcome must cost no
    # network attempt and say nothing on the console.
    console = io.StringIO()
    _install_console_logging(console, logging.INFO)
    second = service.fetch_many([FAILING_URL], session_root=SESSION_ROOT)
    console_view = console.getvalue()

    attempts = scraper.attempts
    traceback_leaked = "Traceback (most recent call last)" in debug_view
    reason_at_debug = "405 Client Error" in debug_view

    print(f"first turn outcomes: {first}")
    print(f"second turn outcomes: {second}")
    print("--- console at the default INFO level ---")
    print(console_view.rstrip() or "<empty>")
    print("--- the same failure recorded at DEBUG ---")
    print(debug_view.rstrip() or "<empty>")
    print("--- verdict ---")
    print(f"console lines at INFO: {len(console_view.strip().splitlines())}")
    print(f"traceback rendered: {traceback_leaked}")
    print(f"failure reason recorded at DEBUG: {reason_at_debug}")
    print(f"fetch attempts across two turns: {attempts}")

    if console_view.strip():
        print("FAIL: a tolerated fetch failure still speaks to the console")
        return 1
    if traceback_leaked:
        print("FAIL: the tolerated failure rendered a stack trace")
        return 1
    if not reason_at_debug:
        print("FAIL: the failure reason is not reachable at DEBUG")
        return 1
    if attempts != 1:
        print(f"FAIL: a dead URL was attempted {attempts} times, expected once")
        return 1
    print("PASS: silent console, reason recorded at DEBUG, one attempt per session")
    return 0


if __name__ == "__main__":
    sys.exit(main())
