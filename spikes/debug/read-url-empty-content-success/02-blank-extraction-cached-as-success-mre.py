"""MRE: a blank extraction is reported as a success and served forever.

The reported URL fetches and extracts correctly today (probed in
``01-platform-claude-vision-fetch-probe.py``: 942,029 bytes of HTML yielding
17,443 characters), so the empty READ content cannot be a live extraction
failure. This MRE proves the three routes into the observed symptom with no
network access:

Scenario A - a fresh blank extraction is reported SUCCESS with ``{"content": ""}``
             and persisted as a body record of ``""``.
Scenario B - a session cache already holding ``of_body("")`` serves ``""`` while
             the scraper is never called, even though it would return real content.
Scenario C - a legacy plain-string cache value ``""`` loads as a body record of
             ``""``, so an upgraded session keeps the poisoned outcome without a retry.

Exit 0 when every scenario reproduces, 1 otherwise.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Mapping, Optional

# ``uv run python spikes/.../<file>.py`` puts the script's own directory on
# sys.path, not the project root, so the harness fakes are unreachable without
# this bootstrap.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from teddy_executor.adapters.outbound.web_content_cache_adapter import (
    WebContentCacheAdapter,
)
from teddy_executor.core.domain.models.action_ports import ActionPorts
from teddy_executor.core.domain.models.cached_web_content import CachedWebContent
from teddy_executor.core.domain.models.execution_report import ActionStatus
from teddy_executor.core.services.action_dispatcher import ActionDispatcher
from teddy_executor.core.services.action_factory import ActionFactory
from teddy_executor.core.services.web_content_service import WebContentService
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper

URL = "https://platform.claude.com/docs/en/build-with-claude/vision"


SESSION_ROOT = "/tmp/teddy-mre-session"  # a cache key only; the fake never touches disk


def _coordinator(
    cache: FakeWebContentCache, contents: Mapping[str, str]
) -> tuple[WebContentService, FakeWebScraper]:
    scraper = FakeWebScraper(contents=contents)
    return WebContentService(web_scraper=scraper, cache=cache), scraper


def _dispatcher(coordinator: WebContentService) -> ActionDispatcher:
    ports = ActionPorts(
        shell_executor=None,
        file_system_manager=None,
        user_interactor=None,
        web_searcher=None,
    )
    factory = ActionFactory(ports=ports, web_content_service=coordinator)
    return ActionDispatcher(factory, file_system_manager=None)


def _project(outcomes: Mapping[str, CachedWebContent]) -> tuple[dict, dict]:
    """Mirror ContextService._project_outcomes: body map plus failure-reason map."""
    bodies: dict = {}
    failures: dict = {}
    for url, record in outcomes.items():
        if record.is_failure:
            bodies[url] = None
            failures[url] = record.failure_reason
        else:
            bodies[url] = record.body
    return bodies, failures


def scenario_a_blank_is_cached_as_success() -> bool:
    print("--- Scenario A: fresh blank extraction ---")
    cache = FakeWebContentCache()
    coordinator, scraper = _coordinator(cache, {URL: ""})
    dispatcher = _dispatcher(coordinator)

    result, status = dispatcher._execute_and_process_result(
        "READ", {"path": URL}, session_root=SESSION_ROOT
    )
    print(f"READ result: {result!r}")
    print(f"READ status: {status}")
    print(f"scraper calls: {len(scraper.calls)}")

    merged = cache.merge_calls[0][1] if cache.merge_calls else {}
    record = merged.get(URL)
    print(f"merged record: {record!r}")
    if record is not None:
        print(f"merged record is_failure: {record.is_failure}")
        print(f"merged record body: {record.body!r}")

    blank_success = status == ActionStatus.SUCCESS and result == {"content": ""}
    poisoned = record is not None and not record.is_failure and record.body == ""
    print(f"A blank_success={blank_success} poisoned_cache={poisoned}")
    return blank_success and poisoned


def scenario_b_poison_survives_a_working_scraper() -> bool:
    print("\n--- Scenario B: already-poisoned cache, working scraper ---")
    cache = FakeWebContentCache(entries={URL: CachedWebContent.of_body("")})
    coordinator, scraper = _coordinator(cache, {URL: "REAL CONTENT"})

    read_body = coordinator.fetch_one(URL, session_root=SESSION_ROOT)
    print(f"fetch_one body: {read_body!r}")
    print(f"scraper calls after READ: {len(scraper.calls)}")

    outcomes = coordinator.fetch_many([URL], session_root=SESSION_ROOT)
    bodies, failures = _project(outcomes)
    print(f"assembly bodies: {bodies!r}")
    print(f"assembly failures: {failures!r}")
    print(f"scraper calls after assembly: {len(scraper.calls)}")

    permanent = (
        read_body == ""
        and len(scraper.calls) == 0
        and bodies.get(URL) == ""
        and not failures
    )
    print(f"B permanent_poison={permanent}")
    return permanent


def scenario_c_legacy_blank_string_is_served_as_a_body() -> bool:
    print("\n--- Scenario C: legacy plain-string '' cache entry ---")
    with tempfile.TemporaryDirectory(prefix="teddy-mre-session-") as session_root:
        cache_path = Path(session_root) / WebContentCacheAdapter.CACHE_FILENAME
        cache_path.write_text(json.dumps({URL: ""}), encoding="utf-8")

        adapter = WebContentCacheAdapter()
        record = adapter.load_entries(session_root).get(URL)
        print(f"loaded record: {record!r}")

        scraper = FakeWebScraper(contents={URL: "REAL CONTENT"})
        coordinator = WebContentService(web_scraper=scraper, cache=adapter)
        body = coordinator.fetch_one(URL, session_root=session_root)
        print(f"fetch_one body: {body!r}")
        print(f"scraper calls: {len(scraper.calls)}")

        legacy_blank = record is not None and not record.is_failure and record.body == ""
        permanent = body == "" and len(scraper.calls) == 0
        print(f"C legacy_blank={legacy_blank} permanent_poison={permanent}")
        return legacy_blank and permanent


def main() -> int:
    a = scenario_a_blank_is_cached_as_success()
    b = scenario_b_poison_survives_a_working_scraper()
    c = scenario_c_legacy_blank_string_is_served_as_a_body()
    print(f"\nSYMPTOM reproduced: A={a} B={b} C={c}")
    return 0 if (a and b and c) else 1


if __name__ == "__main__":
    sys.exit(main())
