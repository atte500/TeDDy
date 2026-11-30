"""Proof: each reported reviewer-formatting defect is fixed by the replicas.

The replicas beside this file are the shipping modules with named anchors
rewritten, so the reviewer's own wiring decides the outcome. They are installed
under the production module names before the app is imported, because the app
resolves its collaborators through per-call imports and a mixed resolution
would prove nothing.

The right-pane gutter is proven as a declaration rather than as a template
string: Textual applies Markdown's own two-cell padding outside any render
line, so the spike mounts the app with one appended selector and measures both
panes in the same run as the unfixed control.
"""

from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
INBOUND = "teddy_executor.adapters.inbound"
PRODUCTION_DIR = HERE.parents[2] / "src" / "teddy_executor" / "adapters" / "inbound"

REPLICAS = (
    ("textual_plan_reviewer_helpers", "replica_textual_plan_reviewer_helpers.py"),
    ("textual_plan_reviewer_logic", "replica_textual_plan_reviewer_logic.py"),
    ("textual_plan_reviewer_previews", "replica_textual_plan_reviewer_previews.py"),
)

SESSION_ROOT = Path(".teddy/sessions/20260101_120000-formatting")
SESSION_ITEM = "src/teddy_executor/container.py"
TURN_ITEM = "docs/project/slices/04-07-section-navigation.md"
META = {"cumulative_prompt_tokens": 1000, "cumulative_cached_tokens": 250}
SESSION_COST = 0.1234
MODEL_NAME = "openai/gpt-4o"

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    """Record one behavioural claim and print its verdict."""
    print(f"{'PASS' if condition else 'FAIL'} {label}" + (f" {detail}" if detail else ""))
    if not condition:
        failures.append(label)


def install_replicas() -> None:
    """Register each replica under its production name, in dependency order."""
    for stem, filename in REPLICAS:
        name = f"{INBOUND}.{stem}"
        spec = importlib.util.spec_from_file_location(name, HERE / filename)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)


def build_workspace() -> None:
    """Create the session tree the routing targets must actually exist in."""
    os.chdir(tempfile.mkdtemp(prefix="teddy-formatting-proof-"))
    turn = SESSION_ROOT / "01"
    turn.mkdir(parents=True)
    (SESSION_ROOT / "session.context").write_text("README.md\n", encoding="utf-8")
    (SESSION_ROOT / "developer.md").write_text("# Developer\n", encoding="utf-8")
    (turn / "plan.md").write_text("# Plan\n", encoding="utf-8")
    (turn / "input.md").write_text("# Input\n", encoding="utf-8")
    (turn / "turn.context").write_text("README.md\n", encoding="utf-8")


class FakeSessionManager:
    """Answer the turn-metadata read the cached share needs."""

    def __init__(self, meta: dict[str, int]) -> None:
        self._meta = dict(meta)

    def load_turn_meta(self, _turn_dir: str) -> dict[str, Any]:
        return dict(self._meta)


def build_plan() -> Any:
    """Build a plan that names the reviewed turn through its plan path."""
    from teddy_executor.core.domain.models.plan import ActionData, Plan

    plan = Plan(
        title="Formatting proof",
        rationale="### Summary\nProve every panel fix.\n\n### Workflow\nWalk the tree.",
        actions=[ActionData(type="READ", params={"resource": "README.md"})],
    )
    plan_path = str(SESSION_ROOT / "01" / "plan.md")
    try:
        plan.plan_path = plan_path
    except Exception:  # frozen dataclass; the attribute still needs the value
        object.__setattr__(plan, "plan_path", plan_path)
    return plan


def build_context() -> Any:
    """Build a context carrying one item per scope plus one history record."""
    from teddy_executor.core.domain.models.project_context import (
        ContextItem,
        ProjectContext,
    )

    items = [
        ContextItem(path=SESSION_ITEM, token_count=1200, git_status="M", scope="Session"),
        ContextItem(path=TURN_ITEM, token_count=800, git_status="M", scope="Turn"),
        ContextItem(
            path=str(SESSION_ROOT / "01" / "plan.md"),
            token_count=600,
            git_status="M",
            scope="Turn",
        ),
    ]
    return ProjectContext(
        header="Test Context",
        content="Test context content.",
        items=items,
        agent_name="Developer",
        system_prompt_tokens=4000,
        content_tokens=sum(item.token_count for item in items),
        total_window=200000,
        session_root=str(SESSION_ROOT),
        model_name=MODEL_NAME,
        session_cost=SESSION_COST,
    )


def control_on_production_sources() -> None:
    """Prove the production modules still carry the reported defects."""
    helpers = (PRODUCTION_DIR / "textual_plan_reviewer_helpers.py").read_text(
        encoding="utf-8"
    )
    logic = (PRODUCTION_DIR / "textual_plan_reviewer_logic.py").read_text(
        encoding="utf-8"
    )
    check(
        "control: production keeps the colon separator in three branches",
        helpers.count("{type_str}: {summary}") == 3,
        f"count={helpers.count('{type_str}: {summary}')}",
    )
    check(
        "control: production keeps the two-space label prefixes",
        helpers.count('f"  [bold]') >= 2 and 'f"  [s dim]' in helpers,
    )
    check(
        "control: production keeps the aggregate 'Total Context' row",
        '"Total Context"' in helpers and '"Provider"' in helpers,
    )
    check(
        "control: production still bundles the leaf into the system node",
        "return data == SYSTEM_LABEL or is_persona_leaf(data)" in logic
        and "is_system_row" not in logic,
    )


def unit_checks() -> None:
    """Assert the label and money rendering the tree and panel depend on."""
    from teddy_executor.adapters.inbound import textual_plan_reviewer_helpers as fixed
    from teddy_executor.core.domain.models.project_context import ContextItem

    item = ContextItem(path=SESSION_ITEM, token_count=1200, git_status="M", scope="Session")
    context_label = fixed.format_context_item_label(item, str(SESSION_ROOT))
    prompt_label = fixed.format_system_prompt_label("Developer", 4000)
    check(
        "label: context row carries no leading space of its own",
        not context_label.startswith(" "),
        repr(context_label[:20]),
    )
    check(
        "label: persona row carries no leading space of its own",
        not prompt_label.startswith(" "),
        repr(prompt_label[:20]),
    )

    from teddy_executor.core.domain.models.plan import ActionData

    action_label = fixed.format_node_label(
        ActionData(type="READ", params={"resource": "README.md"})
    )
    check(
        "label: pending action uses the en dash separator",
        " \u2013 " in action_label and ": " not in action_label,
        action_label,
    )
    source = (HERE / "replica_textual_plan_reviewer_helpers.py").read_text(
        encoding="utf-8"
    )
    check(
        "label: all three action branches use the en dash",
        source.count("{type_str} \u2013 {summary}") == 3,
        f"count={source.count('{type_str} \u2013 {summary}')}",
    )

    check(
        "money: cached share renders 25 percent",
        fixed.format_cached_share(SESSION_COST, 1000, 250) == " (25% cached)",
    )
    check(
        "money: unrecorded cost renders no share",
        fixed.format_cached_share(None, 1000, 250) == "",
    )
    check(
        "money: a zero token pair renders no share",
        fixed.format_cached_share(SESSION_COST, 0, 0) == "",
    )
    check(
        "money: a recorded zero cost renders no share",
        fixed.format_cached_share(0.0, 1000, 250) == "",
    )


def find_node(tree: Any, predicate: Callable[[Any], bool]) -> Any:
    """Return the first node in render order whose payload satisfies predicate."""
    stack = [tree.root]
    while stack:
        node = stack.pop()
        if predicate(node.data):
            return node
        stack.extend(reversed(node.children))
    raise AssertionError("no tree node matched the search")


async def park(pilot: Any, predicate: Callable[[Any], bool]) -> Any:
    """Focus the tree, reveal the matching node, then park the cursor on it.

    Expanding a parent shifts every later line index, so the ancestor chain is
    expanded outermost first and the layout settles before the cursor moves.
    Moving in the same step lands on the stale index rather than the row.
    """
    tree = pilot.app.query_one(ActionTree)
    tree.focus()
    await pilot.pause()
    node = find_node(tree, predicate)
    ancestors: list[Any] = []
    ancestor = node.parent
    while ancestor is not None:
        ancestors.append(ancestor)
        ancestor = ancestor.parent
    for ancestor in reversed(ancestors):
        ancestor.expand()
    await pilot.pause()
    tree.move_cursor(node)
    await pilot.pause()
    await pilot.pause()
    assert tree.cursor_node is node, "cursor did not land on the row"
    return node


def detail_rows(app: Any) -> list[tuple[str, str]]:
    """Read the parameter rows the right pane currently shows."""
    pane = app.query_one(ParameterDetail)
    rows: list[tuple[str, str]] = []
    for child in pane.children:
        data = getattr(child, "data", None)
        if isinstance(data, dict) and "key" in data:
            rows.append((str(data["key"]), str(data["val"])))
    return rows


def build_app(cls: Any, plan: Any, context: Any) -> Any:
    return cls(
        plan=plan,
        system_env=object(),
        console_tooling=object(),
        action_dispatcher=object(),
        project_context=context,
        session_manager=FakeSessionManager(META),
    )


def left_padding(widget: Any) -> int:
    """Read a widget's resolved left padding, whatever scalar shape it carries."""
    left = getattr(widget.styles.padding, "left", widget.styles.padding)
    for candidate in (left, getattr(left, "value", left)):
        try:
            return int(candidate)
        except (TypeError, ValueError):
            continue
    return -1


async def gutter_check(cls: Any, expect_offset: int) -> None:
    """Assert both right-pane views start their text at the same gutter.

    Textual applies Markdown's padding outside any render line, so the declared
    padding is the fix and the offset is its consequence. Each gutter is read
    while its own view is the active one, because a hidden pane reports the
    screen origin and that says nothing about where its text would start.
    """
    from textual.widgets import ContentSwitcher

    plan = build_plan()
    context = build_context()
    app = build_app(cls, plan, context)
    try:
        harness = app.run_test(size=(140, 44))
    except TypeError:
        harness = app.run_test()

    async with harness as pilot:
        from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
            CONTEXT_ROOT,
        )

        switcher = app.query_one(ContentSwitcher)
        await park(pilot, lambda data: data == CONTEXT_ROOT)
        check(
            "gutter: a context node switches the right pane to the parameter view",
            switcher.current == "params-view",
            f"view={switcher.current!r}",
        )
        detail_x = app.query_one(ParameterDetail).content_region.x

        await park(
            pilot,
            lambda data: isinstance(data, dict)
            and data.get("type") == "RATIONALE_SECTION",
        )
        markdown = app.query_one("#rationale-content")
        padding_left = left_padding(markdown)
        check(
            f"gutter: rationale pane declares {expect_offset} cell(s) of left padding",
            padding_left == expect_offset,
            f"padding_left={padding_left} view={switcher.current!r}",
        )
        check(
            "gutter: a rationale section switches the right pane to its own view",
            switcher.current == "rationale-view",
            f"view={switcher.current!r}",
        )
        if switcher.current == "rationale-view":
            markdown_x = markdown.content_region.x
            check(
                f"gutter: rationale text starts {expect_offset} cell(s) right of the rows",
                markdown_x - detail_x == expect_offset,
                f"detail={detail_x} markdown={markdown_x}",
            )


async def panel_and_routing_checks() -> None:
    """Walk the tree and assert the panel rows plus both edit routes."""
    from teddy_executor.adapters.inbound import textual_plan_reviewer_logic as logic
    from teddy_executor.adapters.inbound import textual_plan_reviewer_previews as previews
    from teddy_executor.adapters.inbound.textual_plan_reviewer import ReviewerApp

    plan = build_plan()
    context = build_context()
    app = build_app(ReviewerApp, plan, context)
    notifications: list[str] = []
    editor_calls: list[Any] = []
    picker_calls: list[Any] = []

    async def fake_launch(
        _app: Any, _content: str, persistent_path: str | None = None, **_options: Any
    ) -> None:
        editor_calls.append(persistent_path)

    previews.launch_editor = fake_launch
    previews._open_agent_selector = lambda target: picker_calls.append(target)
    app.notify = lambda message, **_options: notifications.append(str(message))

    try:
        harness = app.run_test(size=(140, 44))
    except TypeError:
        harness = app.run_test()

    async with harness as pilot:
        await park(pilot, lambda data: data == logic.CONTEXT_ROOT)
        rows = detail_rows(app)
        keys = [key for key, _val in rows]
        check("panel: context root renders the total alone", keys == ["Context", "Model", "Session Cost"], str(keys))
        check(
            "panel: context total is labelled Context, not Total Context",
            "Total Context" not in keys,
        )
        check(
            "panel: model row combines provider and name",
            dict(rows).get("Model") == MODEL_NAME,
            str(dict(rows).get("Model")),
        )
        check(
            "panel: provider row is gone",
            "Provider" not in keys,
        )
        check(
            "panel: session cost carries the cached share",
            dict(rows).get("Session Cost") == "$0.1234 (25% cached)",
            str(dict(rows).get("Session Cost")),
        )

        breakdown_keys = [
            "\u2022 System",
            "\u2022 Session",
            "\u2022 Turn",
            "\u2022 History",
        ]

        await park(pilot, lambda data: data == logic.SYSTEM_LABEL)
        system_keys = [key for key, _val in detail_rows(app)]
        check(
            "panel: system root renders the total plus the breakdown",
            system_keys == ["Context", *breakdown_keys],
            str(system_keys),
        )
        check(
            "panel: system root renders no model or cost",
            "Model" not in system_keys and "Session Cost" not in system_keys,
            str(system_keys),
        )
        check(
            "gate: system row enables the edit binding",
            logic.check_action_logic(app, "edit_details") is True,
        )
        system_node = pilot.app.query_one(ActionTree).cursor_node
        editor_calls.clear()
        picker_calls.clear()
        await previews.open_context_node(app, system_node)
        check(
            "route: system row still opens the persona picker",
            picker_calls != [] and editor_calls == [],
            f"editor={editor_calls} picker={picker_calls}",
        )

        await park(pilot, lambda data: data == logic.HISTORY_LABEL)
        history_keys = [key for key, _val in detail_rows(app)]
        check(
            "panel: history root renders the total plus the breakdown",
            history_keys == ["Context", *breakdown_keys],
            str(history_keys),
        )

        leaf = await park(
            pilot, lambda data: logic.is_persona_leaf(data)
        )
        check(
            "gate: persona leaf enables the edit binding",
            logic.check_action_logic(app, "edit_details") is True,
        )
        editor_calls.clear()
        picker_calls.clear()
        await previews.open_context_node(app, leaf)
        check(
            "route: persona leaf opens its session prompt file",
            editor_calls == [str(SESSION_ROOT / "developer.md")],
            str(editor_calls),
        )
        check(
            "route: persona leaf does not reopen the picker",
            picker_calls == [],
            str(picker_calls),
        )

        history = await park(pilot, lambda data: data == logic.HISTORY_LABEL)
        check(
            "gate: history root enables the edit binding",
            logic.check_action_logic(app, "edit_details") is True,
        )
        editor_calls.clear()
        await previews.open_context_node(app, history)
        check(
            "route: history root opens the reviewed turn input",
            editor_calls == [str(SESSION_ROOT / "01" / "input.md")],
            str(editor_calls),
        )

        check(
            "route: no unresolved target notified the user",
            notifications == [],
            str(notifications),
        )


async def main() -> None:
    install_replicas()
    from teddy_executor.adapters.inbound.textual_plan_reviewer import ReviewerApp
    from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
        ActionTree,
        ParameterDetail,
    )

    globals()["ActionTree"] = ActionTree
    globals()["ParameterDetail"] = ParameterDetail

    control_on_production_sources()
    build_workspace()
    unit_checks()

    class ProofReviewerApp(ReviewerApp):
        CSS = ReviewerApp.CSS + "\n#rationale-content { padding: 0; }\n"

    await gutter_check(ReviewerApp, expect_offset=2)
    await gutter_check(ProofReviewerApp, expect_offset=0)
    await panel_and_routing_checks()

    print(f"\n{'all checks passed' if not failures else 'failing: ' + str(failures)}")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    asyncio.run(main())
