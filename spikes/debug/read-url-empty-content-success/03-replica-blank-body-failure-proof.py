"""Prove the blank-body fix in a sandbox replica of WebContentService.

Imports ``replica_web_content_service.py`` (the proposed fix) and drives it with
the real ``FakeWebScraper`` / ``FakeWebContentCache`` plus the real
``WebContentCacheAdapter``, ``ActionFactory`` and ``ActionDispatcher``:

A  - a fresh blank extraction raises ``WebContentFetchError`` naming the reason
     and records ``of_failure``.
A2 - ``fetch_many`` records ``of_failure`` so the payload renders the marker.
A3 - the unchanged READ path now yields informative content, not ``""``
     (status stays SUCCESS, documenting the separate status decision).
B  - a cached ``of_body("")`` re-fetches once and heals to real content.
C  - a legacy plain-string ``""`` heals the same way.
D  - a still-blank page becomes a recorded failure after one fetch, not retried.

Exit 0 when every scenario holds, 1 otherwise.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from teddy_executor.adapters.outbound.web_content_cache_adapter import (
    WebContentCacheAdapter,
)
from teddy_executor.core.domain.models.action_ports import ActionPorts
from teddy_executor.core.domain.models.cached_web_content import CachedWebContent
from teddy_executor.core.domain.models.exceptions import WebContentFetchError
from teddy_executor.core.domain.models.execution_report import ActionStatus
from teddy_executor.core.services.action_dispatcher import ActionDispatcher
from teddy_executor.core.services.action_factory import ActionFactory
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper

_REPLICA_PATH = Path(__file__).with_name("replica_web_content_service.py")
_spec = importlib.util.spec_from_file_location(
    "replica_web_content_service", _REPLICA_PATH
)
_replica = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_replica)
WebContentService = _replica.WebContentService

URL = "https://platform.claude.com/docs/en/build-with-claude/vision"
SESSION_ROOT = "/tmp/teddy-replica-session"


def scenario_a_fresh_blank_raises_and_records_failure() -> bool:
    print("--- Scenario A: fresh blank via fetch_one ---")
    cache = FakeWebContentCache()
    scraper = FakeWebScraper(contents={URL: ""})
    coordinator = WebContentService(web_scraper=scraper, cache=cache)

    raised = None
    try:
        coordinator.fetch_one(URL, session_root=SESSION_ROOT)
    except WebContentFetchError as exc:
        raised = exc

    merged = cache.merge_calls[0][1] if cache.merge_calls else {}
    record = merged.get(URL)
    print(f"raised: {raised!r}")
    print(f"merged record: {record!r}")
    print(f"scraper calls: {len(scraper.calls)}")

    ok = (
        raised is not None
        and "no extractable text" in str(raised)
        and record is not None
        and record.is_failure
        and "no extractable text" in record.failure_reason
        and len(scraper.calls) == 1
    )
    print(f"A ok={ok}")
    return ok


def scenario_a2_assembly_records_failure() -> bool:
    print("\n--- Scenario A2: fresh blank via fetch_many ---")
    cache = FakeWebContentCache()
    scraper = FakeWebScraper(contents={URL: ""})
    coordinator = WebContentService(web_scraper=scraper, cache=cache)

    outcomes = coordinator.fetch_many([URL], session_root=SESSION_ROOT)
    record = outcomes.get(URL)
    print(f"assembly record: {record!r}")

    ok = (
        record is not None
        and record.is_failure
        and "no extractable text" in record.failure_reason
    )
    print(f"A2 ok={ok}")
    return ok


def scenario_a3_read_report_is_informative() -> bool:
    print("\n--- Scenario A3: unchanged READ path yields informative content ---")
    cache = FakeWebContentCache()
    scraper = FakeWebScraper(contents={URL: ""})
    coordinator = WebContentService(web_scraper=scraper, cache=cache)
    ports = ActionPorts(
        shell_executor=None,
        file_system_manager=None,
        user_interactor=None,
        web_searcher=None,
    )
    factory = ActionFactory(ports=ports, web_content_service=coordinator)
    dispatcher = ActionDispatcher(factory, file_system_manager=None)

    result, status = dispatcher._execute_and_process_result(
        "READ", {"path": URL}, session_root=SESSION_ROOT
    )
    print(f"READ result: {result!r}")
    print(f"READ status: {status}")
    content = result.get("content", "") if isinstance(result, dict) else ""
    informative = "no extractable text" in content and content != ""
    print(f"A3 informative={informative} status_unchanged={status == ActionStatus.SUCCESS}")
    return informative


def scenario_b_poisoned_cache_heals() -> bool:
    print("\n--- Scenario B: cached of_body(''), working scraper ---")
    cache = FakeWebContentCache(entries={URL: CachedWebContent.of_body("")})
    scraper = FakeWebScraper(contents={URL: "REAL CONTENT"})
    coordinator = WebContentService(web_scraper=scraper, cache=cache)

    body = coordinator.fetch_one(URL, session_root=SESSION_ROOT)
    print(f"fetch_one body: {body.strip()!r}")
    print(f"scraper calls: {len(scraper.calls)}")

    ok = body.strip() == "REAL CONTENT" and len(scraper.calls) == 1
    print(f"B ok={ok}")
    return ok


def scenario_c_legacy_blank_heals() -> bool:
    print("\n--- Scenario C: legacy plain-string '' via real adapter ---")
    with tempfile.TemporaryDirectory(prefix="teddy-replica-") as session_root:
        cache_path = Path(session_root) / WebContentCacheAdapter.CACHE_FILENAME
        cache_path.write_text(json.dumps({URL: ""}), encoding="utf-8")

        adapter = WebContentCacheAdapter()
        scraper = FakeWebScraper(contents={URL: "REAL CONTENT"})
        coordinator = WebContentService(web_scraper=scraper, cache=adapter)

        body = coordinator.fetch_one(URL, session_root=session_root)
        print(f"fetch_one body: {body.strip()!r}")
        print(f"scraper calls: {len(scraper.calls)}")

        ok = body.strip() == "REAL CONTENT" and len(scraper.calls) == 1
        print(f"C ok={ok}")
        return ok


def scenario_d_still_blank_becomes_failure() -> bool:
    print("\n--- Scenario D: cached blank, still-blank scraper ---")
    cache = FakeWebContentCache(entries={URL: CachedWebContent.of_body("")})
    scraper = FakeWebScraper(contents={URL: ""})
    coordinator = WebContentService(web_scraper=scraper, cache=cache)

    raised = None
    try:
        coordinator.fetch_one(URL, session_root=SESSION_ROOT)
    except WebContentFetchError as exc:
        raised = exc

    merged = cache.merge_calls[-1][1] if cache.merge_calls else {}
    record = merged.get(URL)
    print(f"raised: {raised!r}")
    print(f"record after: {record!r}")
    print(f"scraper calls: {len(scraper.calls)}")

    ok = (
        raised is not None
        and record is not None
        and record.is_failure
        and "no extractable text" in record.failure_reason
        and len(scraper.calls) == 1
    )
    print(f"D ok={ok}")
    return ok


def main() -> int:
    results = {
        "A": scenario_a_fresh_blank_raises_and_records_failure(),
        "A2": scenario_a2_assembly_records_failure(),
        "A3": scenario_a3_read_report_is_informative(),
        "B": scenario_b_poisoned_cache_heals(),
        "C": scenario_c_legacy_blank_heals(),
        "D": scenario_d_still_blank_becomes_failure(),
    }
    print(f"\nFIX proven: {results}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
