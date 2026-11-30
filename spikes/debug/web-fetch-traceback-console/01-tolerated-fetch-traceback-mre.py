"""MRE: a tolerated web fetch failure stays silent on the console.

Expectation under test: when one URL in a payload cannot be fetched, the
operator console says nothing at all, and a DEBUG run still shows the URL and
the failure reason with no stack trace. WebContentService tolerates the failure,
and the payload is meant to be the surface that explains it.

Run the proof:
    uv run python spikes/debug/web-fetch-traceback-console/01-tolerated-fetch-traceback-mre.py src
    uv run python spikes/debug/web-fetch-traceback-console/01-tolerated-fetch-traceback-mre.py replica

Exit code 0 means the console stayed clean at the default INFO level, no stack
trace was rendered, and the reason is reachable at DEBUG. The script also
reports what two consecutive turns cost in fetch attempts, which is where the
still-open "do not re-fetch" requirement becomes observable.
"""

import io
import logging
import sys
from typing import Any, Mapping, Optional

import requests

SOURCE = sys.argv[1] if len(sys.argv) > 1 else "src"

if SOURCE == "replica":
    from replica_web_content_service import WebContentService
else:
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


class _EmptyCache:
    """No session cache: every URL is a miss and nothing is persisted."""

    def load_entries(self, session_root: Optional[str] = None) -> Mapping[str, str]:
        return {}

    def merge_entries(
        self, session_root: Optional[str], entries: Mapping[str, str]
    ) -> None:
        return None


def _install_console_logging(buffer: io.StringIO, level: int) -> None:
    """Mirror the real console: one stderr handler with the bare message format."""
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(logging.Formatter("%(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)


def main() -> int:
    console = io.StringIO()
    _install_console_logging(console, logging.INFO)
    scraper = _FailingScraper()
    service = WebContentService(web_scraper=scraper, cache=_EmptyCache())

    bodies = service.fetch_many([FAILING_URL], session_root=SESSION_ROOT)
    console_view = console.getvalue()

    debug = io.StringIO()
    _install_console_logging(debug, logging.DEBUG)
    service.fetch_many([FAILING_URL], session_root=SESSION_ROOT)
    debug_view = debug.getvalue()

    traceback_leaked = "Traceback (most recent call last)" in console_view
    reason_at_debug = "405 Client Error" in debug_view

    print(f"source: {SOURCE}")
    print(f"resolved bodies: {bodies}")
    print("--- console at the default INFO level ---")
    print(console_view.rstrip() or "<empty>")
    print("--- the same failure recorded at DEBUG ---")
    print(debug_view.rstrip() or "<empty>")
    print("--- verdict ---")
    print(f"console lines at INFO: {len(console_view.strip().splitlines())}")
    print(f"traceback on console: {traceback_leaked}")
    print(f"failure reason recorded at DEBUG: {reason_at_debug}")
    print(f"fetch attempts across two turns: {scraper.attempts}")

    if console_view.strip():
        print("FAIL: a tolerated fetch failure still speaks to the console")
        return 1
    if traceback_leaked:
        print("FAIL: the tolerated failure rendered a stack trace")
        return 1
    if not reason_at_debug:
        print("FAIL: the failure reason is not reachable at DEBUG")
        return 1
    print("PASS: silent console, reason recorded at DEBUG")
    return 0


if __name__ == "__main__":
    sys.exit(main())
