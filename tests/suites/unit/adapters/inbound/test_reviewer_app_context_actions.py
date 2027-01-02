"""Reviewer ``e`` behaviour on context nodes.

The context panel is the surface a reviewer consults before approving a plan, so
``e`` opens the manifest or file a node names instead of doing nothing. The
System row opens the persona picker instead, and the toggle binding must survive
untouched.
"""

import pathlib
from typing import Any

import pytest

from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
    HISTORY_LABEL,
    RESOURCES_LABEL,
    SESSION_LABEL,
    SYSTEM_LABEL,
    is_persona_leaf,
)
from teddy_executor.adapters.outbound.console_tooling import ConsoleToolingHelper
from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)
from teddy_executor.core.ports.outbound import IFileSystemManager, ISystemEnvironment
from teddy_executor.core.services.web_content_service import WebContentService

from tests.harness.drivers.tui_driver import TuiDriver
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper
from tests.harness.setup.mocking import spec_mock

EDITOR_REPLACEMENT = "# opened in place\n"


def _item(path: str, scope: str = "Session") -> ContextItem:
    return ContextItem(path=path, token_count=120, git_status="M", scope=scope)


def _panel(session_root: str, items: list[ContextItem]) -> ProjectContext:
    return ProjectContext(
        header="Test Header",
        content="Test Content",
        items=items,
        agent_name="Developer",
        system_prompt_tokens=4000,
        content_tokens=sum(item.token_count for item in items),
        total_window=200000,
        session_root=session_root,
    )


def _plan(plan_path: str | None = None) -> Plan:
    return Plan(
        title="Context actions",
        rationale="R",
        actions=[ActionData(type="READ", params={"resource": "README.md"})],
        plan_path=plan_path,
    )


def _driver(
    env,
    panel: ProjectContext,
    plan: Plan | None = None,
    *,
    web_content_service: Any = None,
    console_tooling: Any = None,
) -> TuiDriver:
    return TuiDriver(
        plan or _plan(),
        env.get_service(ISystemEnvironment),
        env.get_service(IFileSystemManager),
        console_tooling=console_tooling,
        project_context=panel,
        web_content_service=web_content_service,
    )


async def _press_e_on(driver: TuiDriver, pilot, matches) -> None:
    await driver.park_cursor(pilot, matches)
    await pilot.press("e")
    await pilot.app.workers.wait_for_complete()
    await pilot.pause()


@pytest.mark.anyio
async def test_session_label_opens_the_session_manifest(env, tmp_path, monkeypatch):
    """The Session label opens ``session.context`` in place, without confirming."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    session_root = tmp_path / "session"
    session_root.mkdir()
    manifest = session_root / "session.context"
    manifest.write_text("ORIGINAL\n", encoding="utf-8")
    driver = _driver(env, _panel(session_root.as_posix(), [_item("src/app.py")]))

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: data == SESSION_LABEL)

    assert manifest.read_text(encoding="utf-8") == EDITOR_REPLACEMENT


@pytest.mark.anyio
async def test_file_row_opens_the_named_file(env, tmp_path, monkeypatch):
    """A context file row opens that file in place, in the same turn."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    target = tmp_path / "notes.md"
    target.write_text("ORIGINAL\n", encoding="utf-8")
    driver = _driver(
        env,
        _panel((tmp_path / "session").as_posix(), [_item(target.as_posix())]),
    )

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: isinstance(data, ContextItem))

    assert target.read_text(encoding="utf-8") == EDITOR_REPLACEMENT


@pytest.mark.anyio
async def test_edit_details_is_enabled_only_on_openable_context_nodes(env, tmp_path):
    """Every context node that names a file, a manifest, or a picker accepts ``e``."""
    session_root = tmp_path / ".teddy" / "sessions" / "demo"
    driver = _driver(
        env,
        _panel(
            session_root.as_posix(),
            [
                _item("src/app.py", "Session"),
                _item("docs/project/PROJECT.md", "Resources"),
                _item((session_root / "01" / "plan.md").as_posix(), "History"),
            ],
        ),
    )

    async with driver.interaction() as pilot:
        await driver.park_cursor(pilot, lambda data: isinstance(data, ContextItem))
        assert pilot.app.check_action("edit_details", ()) is True
        assert pilot.app.check_action("toggle_selection", ()) is True

        for payload in (SESSION_LABEL, RESOURCES_LABEL, HISTORY_LABEL):
            await driver.park_cursor(pilot, lambda data, p=payload: data == p)
            assert pilot.app.check_action("edit_details", ()) is True

        await driver.park_cursor(pilot, lambda data: data == SYSTEM_LABEL)
        assert pilot.app.check_action("edit_details", ()) is True

        # The leaf sits beneath the row it shares a payload shape with, and it
        # must keep accepting ``e`` even though only the row opens the picker.
        await driver.park_cursor(pilot, is_persona_leaf)
        assert pilot.app.check_action("edit_details", ()) is True


@pytest.mark.anyio
async def test_persona_leaf_opens_its_session_prompt_file(env, tmp_path, monkeypatch):
    """The leaf opens the prompt file the session holds, in its on-disk casing."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    session_root = tmp_path / "session"
    session_root.mkdir()
    prompt = session_root / "developer.md"
    prompt.write_text("ORIGINAL\n", encoding="utf-8")
    driver = _driver(env, _panel(session_root.as_posix(), [_item("src/app.py")]))

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, is_persona_leaf)

    assert prompt.read_text(encoding="utf-8") == EDITOR_REPLACEMENT


@pytest.mark.anyio
async def test_history_label_opens_the_reviewed_turn_input(env, tmp_path, monkeypatch):
    """The History root opens the ``input.md`` of the turn under review."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    session_root = tmp_path / ".teddy" / "sessions" / "demo"
    turn_dir = session_root / "01"
    turn_dir.mkdir(parents=True)
    turn_input = turn_dir / "input.md"
    turn_input.write_text("ORIGINAL\n", encoding="utf-8")
    driver = _driver(
        env,
        _panel(
            session_root.as_posix(),
            [_item((turn_dir / "plan.md").as_posix(), "History")],
        ),
        plan=_plan(plan_path=(turn_dir / "plan.md").as_posix()),
    )

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: data == HISTORY_LABEL)

    assert turn_input.read_text(encoding="utf-8") == EDITOR_REPLACEMENT


@pytest.mark.anyio
async def test_history_label_notifies_when_the_turn_directory_is_unknown(
    env, tmp_path, monkeypatch
):
    """A ``--plan-content`` run names no turn directory, so ``e`` must say so."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    session_root = tmp_path / ".teddy" / "sessions" / "demo"
    driver = _driver(
        env,
        _panel(
            session_root.as_posix(),
            [_item((session_root / "01" / "plan.md").as_posix(), "History")],
        ),
        plan=_plan(plan_path=None),
    )
    notifications = driver.record_notifications()

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: data == HISTORY_LABEL)

    assert notifications == ["History is unavailable for this plan."]


@pytest.mark.anyio
async def test_missing_session_manifest_notifies_instead_of_opening(
    env, tmp_path, monkeypatch
):
    """A blank editor must not stand in for a manifest that does not exist."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    session_root = tmp_path / "session"
    session_root.mkdir()
    driver = _driver(env, _panel(session_root.as_posix(), [_item("src/app.py")]))
    notifications = driver.record_notifications()

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: data == SESSION_LABEL)

    assert notifications == [
        f"Session manifest not found: {(session_root / 'session.context').as_posix()}"
    ]
    assert not (session_root / "session.context").exists()


@pytest.mark.anyio
async def test_resources_label_notifies_when_the_turn_directory_is_unknown(
    env, tmp_path, monkeypatch
):
    """A ``--plan-content`` run names no turn directory, so ``e`` must say so."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    driver = _driver(
        env,
        _panel((tmp_path / "session").as_posix(), [_item("src/app.py", "Resources")]),
        plan=_plan(plan_path=None),
    )
    notifications = driver.record_notifications()

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: data == RESOURCES_LABEL)

    assert notifications == ["Resources context is unavailable for this plan."]


@pytest.mark.anyio
async def test_pruned_context_file_notifies_with_its_path(env, tmp_path, monkeypatch):
    """A context entry can outlive the file it names, so ``e`` reports the path."""
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    pruned = tmp_path / "pruned.md"
    driver = _driver(
        env,
        _panel((tmp_path / "session").as_posix(), [_item(pruned.as_posix())]),
    )
    notifications = driver.record_notifications()

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: isinstance(data, ContextItem))

    assert notifications == [f"Context file not found: {pruned.as_posix()}"]
    assert not pruned.exists()


def _capture_editor_handovers(env, tmp_path):
    """Route editor handovers through real temp files and record what happens.

    Runs the real launch_editor branch instead of the mock-editor hook. The GUI
    branch defers a fresh temp file's cleanup to the app's submit/cancel exit, so
    the file outlives the asynchronous editor spawn: ``deleted`` stays empty
    until the app closes, letting a caller read the persisted content instead of
    a file that was already removed before the editor read it.
    """
    created: list[str] = []
    deleted: list[str] = []
    system_env = env.get_service(ISystemEnvironment)

    def _create_temp(suffix: str = "", **_port_options: Any) -> str:
        path = tmp_path / f"context-handover-{len(created) + 1}{suffix}"
        path.touch()
        created.append(str(path))
        return str(path)

    def _record_delete(path: str) -> None:
        deleted.append(str(path))
        candidate = pathlib.Path(path)
        if candidate.exists():
            candidate.unlink()

    system_env.create_temp_file.side_effect = _create_temp
    system_env.delete_file.side_effect = _record_delete
    return created, deleted


def _editor_tooling():
    """Tooling whose editor command names no installed binary.

    The name classifies as a GUI editor, so launch_editor takes the
    non-blocking branch and its spawn failure stays tolerated, while the temp
    file it wrote remains the file the editor handover carried.
    """
    tooling = spec_mock(ConsoleToolingHelper)
    tooling.find_editor.return_value = ["teddy-nonexistent-editor"]
    return tooling


@pytest.mark.anyio
async def test_context_url_row_opens_the_cached_body_without_fetching(
    env, tmp_path, monkeypatch
):
    """A remote-URL context row opens its cached body through the coordinator."""
    monkeypatch.delenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", raising=False)
    url = "https://example.com/remote.md"
    cached_body = "# Cached remote body\n"
    session_root = tmp_path / "session"
    scraper = FakeWebScraper()
    cache = FakeWebContentCache(entries={url: CachedWebContent.of_body(cached_body)})
    created, deleted = _capture_editor_handovers(env, tmp_path)
    driver = _driver(
        env,
        _panel(session_root.as_posix(), [_item(url)]),
        web_content_service=WebContentService(web_scraper=scraper, cache=cache),
        console_tooling=_editor_tooling(),
    )

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: isinstance(data, ContextItem))

    assert len(created) == 1
    assert pathlib.Path(created[0]).read_text(encoding="utf-8") == cached_body
    assert created[0] in driver.app._log_preview_files
    assert deleted == []
    assert scraper.calls == []


@pytest.mark.anyio
async def test_context_url_row_fetches_and_caches_an_uncached_url(
    env, tmp_path, monkeypatch
):
    """Previewing an uncached URL fetches once and records the body in the cache."""
    monkeypatch.delenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", raising=False)
    url = "https://example.com/fresh.md"
    fresh_body = "# Fresh remote body\n"
    session_root = tmp_path / "session"
    scraper = FakeWebScraper(contents={url: fresh_body})
    cache = FakeWebContentCache()
    created, deleted = _capture_editor_handovers(env, tmp_path)
    driver = _driver(
        env,
        _panel(session_root.as_posix(), [_item(url)]),
        web_content_service=WebContentService(web_scraper=scraper, cache=cache),
        console_tooling=_editor_tooling(),
    )

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: isinstance(data, ContextItem))

    assert len(created) == 1
    assert pathlib.Path(created[0]).read_text(encoding="utf-8") == fresh_body
    assert created[0] in driver.app._log_preview_files
    assert deleted == []
    assert scraper.calls == [(url, {})]
    assert cache.load_entries(session_root.as_posix())[url].body == fresh_body


@pytest.mark.anyio
async def test_context_url_row_notifies_the_recorded_fetch_failure(
    env, tmp_path, monkeypatch
):
    """A failed fetch reports the recorded reason and opens no empty buffer."""
    monkeypatch.delenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", raising=False)
    url = "https://example.com/dead.md"
    session_root = tmp_path / "session"
    scraper = FakeWebScraper(failures={url: RuntimeError("connection refused")})
    cache = FakeWebContentCache()
    created, deleted = _capture_editor_handovers(env, tmp_path)
    driver = _driver(
        env,
        _panel(session_root.as_posix(), [_item(url)]),
        web_content_service=WebContentService(web_scraper=scraper, cache=cache),
        console_tooling=_editor_tooling(),
    )
    notifications = driver.record_notifications()

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: isinstance(data, ContextItem))

    assert notifications == [f"Failed to fetch context URL: {url} (connection refused)"]
    assert created == []
    assert deleted == []


@pytest.mark.anyio
async def test_context_url_row_refuses_without_a_content_service(env, tmp_path):
    """With no coordinator injected, the row reports rather than opening."""
    url = "https://example.com/remote.md"
    session_root = tmp_path / "session"
    driver = _driver(env, _panel(session_root.as_posix(), [_item(url)]))
    notifications = driver.record_notifications()

    async with driver.interaction() as pilot:
        await _press_e_on(driver, pilot, lambda data: isinstance(data, ContextItem))

    assert notifications == [
        "No web content service configured. Cannot fetch URL content."
    ]
