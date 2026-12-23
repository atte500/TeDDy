"""Reviewer split-scope coverage: the context panel accepts History and Resources.

The per-turn manifest split moves this session's own turn records into a
``History`` scope and the current working set into a ``Resources`` scope. The
reviewer groups both beside the retained ``Turn`` scope, reports a Resources
token row, and opens ``resources.context`` from the Resources root.
"""

from types import SimpleNamespace

import pytest

from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    populate_context_detail,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
    CONTEXT_ROOT,
    HISTORY_LABEL,
    RESOURCES_LABEL,
    SESSION_LABEL,
    SYSTEM_LABEL,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import DetailItem
from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)
from teddy_executor.core.ports.outbound import IFileSystemManager, ISystemEnvironment
from tests.harness.drivers.tui_driver import TuiDriver
from tests.harness.observers.detail_pane_reader import read_detail_rows
from tests.harness.setup.reviewer_context_scenarios import (
    RESOURCE_ITEM_PATH,
    reviewer_plan,
    reviewer_project_context,
)

EDITOR_REPLACEMENT = "# opened in place\n"


def _split_driver(mock_env, mock_fs) -> TuiDriver:
    return TuiDriver(
        plan=reviewer_plan(),
        system_env=mock_env,
        file_system=mock_fs,
        project_context=reviewer_project_context("split"),
    )


def _context_children(tree):
    root_children = tree.root.children
    assert root_children[0].data == CONTEXT_ROOT
    return root_children[0].children


def _group_sentinels(tree) -> list[str]:
    return [
        child.data for child in _context_children(tree) if isinstance(child.data, str)
    ]


@pytest.mark.anyio
async def test_resources_root_is_grouped_with_the_split_scopes(mock_env, mock_fs):
    driver = _split_driver(mock_env, mock_fs)

    async with driver.interaction() as pilot:
        sentinels = _group_sentinels(driver.tree(pilot))
        assert RESOURCES_LABEL in sentinels
        assert HISTORY_LABEL in sentinels
        assert SESSION_LABEL in sentinels


@pytest.mark.anyio
async def test_resources_scope_item_renders_in_the_context_tree(mock_env, mock_fs):
    driver = _split_driver(mock_env, mock_fs)

    async with driver.interaction() as pilot:
        row = driver.find_node(
            pilot, lambda data: getattr(data, "path", None) == RESOURCE_ITEM_PATH
        )
        assert row.data.path == RESOURCE_ITEM_PATH


def test_the_scope_breakdown_reports_a_resources_row():
    app = SimpleNamespace()
    app.project_context = ProjectContext(
        header="H",
        content="C",
        items=[
            ContextItem(
                path="src/resource.py",
                token_count=300,
                git_status="",
                scope="Resources",
                selected=True,
            )
        ],
        agent_name="Developer",
        system_prompt_tokens=500,
        content_tokens=1000,
        total_window=128000,
    )
    pane = []
    populate_context_detail(app, pane, SYSTEM_LABEL)
    detail_map = read_detail_rows(pane)
    assert detail_map["• Resources"] == "0.3k"


@pytest.mark.anyio
async def test_resources_scope_row_states_the_scope_breakdown(mock_env, mock_fs):
    driver = _split_driver(mock_env, mock_fs)

    async with driver.interaction() as pilot:
        await driver.park_cursor(pilot, lambda data: data == RESOURCES_LABEL)
        await pilot.pause()
        detail_map = read_detail_rows(pilot.app.query(DetailItem))
        assert "• Resources" in detail_map


@pytest.mark.anyio
async def test_resources_label_opens_the_resources_manifest(env, tmp_path, monkeypatch):
    monkeypatch.setenv("TEDDY_TEST_MOCK_EDITOR_OUTPUT", EDITOR_REPLACEMENT)
    session_root = tmp_path / ".teddy" / "sessions" / "demo"
    turn_dir = session_root / "01"
    turn_dir.mkdir(parents=True)
    manifest = turn_dir / "resources.context"
    manifest.write_text("ORIGINAL\n", encoding="utf-8")
    plan = Plan(
        title="Resources preview",
        rationale="### Summary\nOpen the resources manifest.",
        actions=[ActionData(type="READ", params={"resource": "README.md"})],
        plan_path=(turn_dir / "plan.md").as_posix(),
    )
    panel = ProjectContext(
        header="Test Header",
        content="Test Content",
        items=[
            ContextItem(
                path="src/app.py",
                token_count=120,
                git_status="M",
                scope="Resources",
            )
        ],
        agent_name="Developer",
        system_prompt_tokens=4000,
        content_tokens=120,
        total_window=200000,
        session_root=session_root.as_posix(),
    )
    driver = TuiDriver(
        plan=plan,
        system_env=env.get_service(ISystemEnvironment),
        file_system=env.get_service(IFileSystemManager),
        project_context=panel,
    )

    async with driver.interaction() as pilot:
        await driver.park_cursor(pilot, lambda data: data == RESOURCES_LABEL)
        await pilot.press("e")
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()

    assert manifest.read_text(encoding="utf-8") == EDITOR_REPLACEMENT
