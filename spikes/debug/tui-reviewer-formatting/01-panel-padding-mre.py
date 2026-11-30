"""MRE: where does the reviewer's right pane actually start its text?

Mounts the real `ReviewerApp` headlessly, parks the cursor on each kind of tree
node, and reports the right pane's gutter. Textual applies a widget's padding
and margin outside `render_line`, so each report carries the style declarations
and the composed rows' leading cells side by side.
"""

from __future__ import annotations

import asyncio

from textual.widgets import ContentSwitcher

from teddy_executor.adapters.inbound.textual_plan_reviewer import ReviewerApp
from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
    CONTEXT_ROOT,
    RATIONALE_ROOT,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
    ActionTree,
    ParameterDetail,
)
from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)

SESSION_ROOT = ".teddy/sessions/20260101_120000-formatting"
SESSION_ITEM = "src/teddy_executor/container.py"
TURN_ITEM = "docs/project/slices/04-07-section-navigation.md"
HISTORY_PLAN = f"{SESSION_ROOT}/01/plan.md"


def build_plan() -> Plan:
    return Plan(
        title="Panel formatting",
        rationale="### Summary\nMeasure the detail pane gutter.\n\n### Workflow\nRead the rows.",
        actions=[ActionData(type="READ", params={"resource": "README.md"})],
    )


def build_context() -> ProjectContext:
    items = [
        ContextItem(
            path=SESSION_ITEM, token_count=1200, git_status="M", scope="Session"
        ),
        ContextItem(path=TURN_ITEM, token_count=800, git_status="M", scope="Turn"),
        ContextItem(path=HISTORY_PLAN, token_count=600, git_status="M", scope="Turn"),
    ]
    return ProjectContext(
        header="Test Context",
        content="Test context content.",
        items=items,
        agent_name="Developer",
        system_prompt_tokens=4000,
        content_tokens=sum(item.token_count for item in items),
        total_window=200000,
        session_root=SESSION_ROOT,
        model_name="openai/gpt-4o",
        session_cost=0.1234,
    )


def style_report(widget) -> None:
    """Print the gutter declarations and regions that place a widget's text."""
    print(f"   {type(widget).__name__}#{widget.id}")
    for attr in ("padding", "margin"):
        print(f"     styles.{attr} = {getattr(widget.styles, attr)!r}")
    for attr in ("region", "content_region"):
        try:
            print(f"     {attr}.x = {getattr(widget, attr).x}")
        except Exception as exc:
            print(f"     {attr}.x unavailable: {exc}")


def row_report(widget, rows: int = 3) -> None:
    """Print the leading cells of the widget's first composed rows."""
    for y in range(rows):
        try:
            text = widget.render_line(y).text
        except Exception as exc:
            print(f"     row {y}: unavailable: {exc}")
            return
        stripped = text.rstrip()
        if not stripped:
            print(f"     row {y}: <blank>")
            continue
        lead = len(text) - len(text.lstrip(" "))
        print(f"     row {y}: lead={lead} text={stripped[:56]!r}")


def find_node(tree, predicate):
    """Return the first node in render order whose payload satisfies predicate."""
    stack = [tree.root]
    while stack:
        node = stack.pop()
        if predicate(node.data):
            return node
        stack.extend(reversed(node.children))
    raise AssertionError("no tree node matched the search")


async def main() -> None:
    app = ReviewerApp(
        plan=build_plan(),
        system_env=object(),
        console_tooling=object(),
        action_dispatcher=object(),
        project_context=build_context(),
    )
    try:
        harness = app.run_test(size=(140, 44))
    except TypeError:
        harness = app.run_test()

    async with harness as pilot:
        tree = app.query_one(ActionTree)
        tree.focus()
        await pilot.pause()
        find_node(tree, lambda data: data == CONTEXT_ROOT).expand()
        await pilot.pause()

        targets = [
            ("Rationale root", find_node(tree, lambda data: data == RATIONALE_ROOT)),
            (
                "Rationale section",
                find_node(
                    tree,
                    lambda data: isinstance(data, dict)
                    and data.get("type") == "RATIONALE_SECTION",
                ),
            ),
            ("Context root", find_node(tree, lambda data: data == CONTEXT_ROOT)),
            (
                "Context item",
                find_node(tree, lambda data: isinstance(data, ContextItem)),
            ),
        ]

        def depth_of(node) -> int:
            """Depth below the invisible root, which Textual does not expose."""
            depth = 0
            current = node
            while current.parent is not None:
                depth += 1
                current = current.parent
            return depth

        print("===== left tree indentation =====")
        for label, node in targets:
            text = tree.render_line(node.line).text
            lead = len(text) - len(text.lstrip(" "))
            print(
                f" {label} (depth={depth_of(node)}): "
                f"lead={lead} text={text.rstrip()[:56]!r}"
            )

        for label, node in targets:
            tree.move_cursor(node)
            await pilot.pause()
            view = app.query_one(ContentSwitcher).current
            print(f"===== {label} -> right view {view!r} =====")
            style_report(app.query_one(ParameterDetail))
            row_report(app.query_one(ParameterDetail))
            style_report(app.query_one("#rationale-view"))
            markdown = app.query_one("#rationale-content")
            style_report(markdown)
            row_report(markdown)


if __name__ == "__main__":
    asyncio.run(main())
