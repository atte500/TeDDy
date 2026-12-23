import pytest
from tests.harness.setup.test_environment import TestEnvironment
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.drivers.tui_driver import TuiDriver
from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import ActionTree


def find_node_by_label_substring(tree: ActionTree, substring: str):
    """Helper to find a tree node by partial label match."""

    def _search(node):
        if substring in str(node.label):
            return node
        for child in node.children:
            result = _search(child)
            if result:
                return result
        return None

    return _search(tree.root)


@pytest.mark.anyio
async def test_session_context_node_visibility_and_formatting(env: TestEnvironment):
    # Arrange
    assert env.workspace is not None
    (env.workspace / "src").mkdir(parents=True)
    env.workspace.joinpath("src/logic.py").write_text("print('hello')")  # 14 chars

    from teddy_executor.core.ports.inbound.plan_parser import IPlanParser

    env.setup()

    plan_content = (
        MarkdownPlanBuilder("Test Wiring")
        .with_rationale("Verify context UI.")
        .add_create("out.txt", "content")
        .build()
    )
    # We parse the plan to get a Plan object for the TuiDriver
    plan = env.get_service(IPlanParser).parse(plan_content)

    # Mock project context with items
    from teddy_executor.core.domain.models.project_context import (
        ProjectContext,
        ContextItem,
    )

    items = [
        ContextItem(
            path="src/logic.py",
            token_count=140,
            git_status="M",
            scope="Resources",
            selected=True,
        )
    ]
    context = ProjectContext(
        header="Test Context",
        content="...",
        items=items,
        agent_name="Developer",
        system_prompt_tokens=1000,
        total_window=128000,
    )

    from teddy_executor.core.ports.outbound import (
        ISystemEnvironment,
        IFileSystemManager,
    )

    driver = TuiDriver(
        plan=plan,
        system_env=env.get_service(ISystemEnvironment),
        file_system=env.get_service(IFileSystemManager),
    )
    # Inject project context into the app
    driver.app.project_context = context

    # Act
    async with driver.app.run_test() as pilot:
        # Assert
        tree = pilot.app.query_one(ActionTree)

        # Verify "Context" root exists
        context_node = find_node_by_label_substring(tree, "Context")
        assert context_node is not None

        # Verify file item exists with formatting
        # Guideline: [bold]path[/] [[color]status[/]] [#888888]tokens[/]
        file_node = find_node_by_label_substring(tree, "src/logic.py")
        assert file_node is not None
        # Access .markup if label is a Rich Text object, otherwise use str()
        label_markup = getattr(file_node.label, "markup", str(file_node.label))
        assert "[bold]src/logic.py[/bold]" in label_markup
        assert "[[yellow]M[/yellow]]" in label_markup
        assert "[#888888]0.1k[/#888888]" in label_markup


@pytest.mark.anyio
async def test_auto_pruning_strikes_through_failed_plans(env: TestEnvironment):
    # Arrange
    from teddy_executor.core.ports.inbound.plan_parser import IPlanParser

    env.setup()

    plan_content = MarkdownPlanBuilder("Turn 2").add_read("README.md").build()
    plan = env.get_service(IPlanParser).parse(plan_content)

    from teddy_executor.core.domain.models.project_context import (
        ProjectContext,
        ContextItem,
    )

    items = [
        ContextItem(
            path="turn-01-plan.md",
            token_count=500,
            git_status="",
            scope="Resources",
            selected=False,
            auto_prune_reason="Plan failed validation",
        )
    ]
    context = ProjectContext(
        header="...",
        content="...",
        items=items,
        agent_name="Dev",
        system_prompt_tokens=0,
        total_window=0,
    )

    from teddy_executor.core.ports.outbound import (
        ISystemEnvironment,
        IFileSystemManager,
    )

    driver = TuiDriver(
        plan=plan,
        system_env=env.get_service(ISystemEnvironment),
        file_system=env.get_service(IFileSystemManager),
    )
    driver.app.project_context = context

    # Act
    async with driver.app.run_test() as pilot:
        # Assert
        tree = pilot.app.query_one(ActionTree)

        # Guideline: [s dim]path [[color]status[/]] tokens[/]
        # Note: Rich normalizes [s dim] to [dim strike]
        pruned_node = find_node_by_label_substring(tree, "turn-01-plan.md")
        assert pruned_node is not None
        label_markup = getattr(pruned_node.label, "markup", str(pruned_node.label))
        assert "[dim strike]" in label_markup
        assert "turn-01-plan.md" in label_markup
        assert "0.5k" in label_markup


def _setup_acceptance_session(env, session_dir):
    env.workspace.joinpath(f"{session_dir}/01").mkdir(parents=True)
    env.workspace.joinpath(f"{session_dir}/02").mkdir(parents=True)
    env.workspace.joinpath(f"{session_dir}/03").mkdir(parents=True)

    env.workspace.joinpath(f"{session_dir}/01/plan.md").write_text(
        "# Turn 1\n- **Status:** 🟢"
    )
    env.workspace.joinpath(f"{session_dir}/01/report.md").write_text(
        "# Report 1\n- **Overall Status:** SUCCESS"
    )

    env.workspace.joinpath(f"{session_dir}/02/plan.md").write_text(
        "# Turn 2\n- **Status:** OFF-TRACK 🟡"
    )
    env.workspace.joinpath(f"{session_dir}/02/report.md").write_text(
        "# Report 2\n- **Overall Status:** SUCCESS"
    )

    turn_03_plan = (
        MarkdownPlanBuilder("Turn 3")
        .with_rationale("Final turn.")
        .add_read("README.md")
        .build()
    ).replace("Status: Unresolved", "Status: 🟢")

    env.workspace.joinpath(f"{session_dir}/03/plan.md").write_text(turn_03_plan)
    env.workspace.joinpath(f"{session_dir}/03/report.md").write_text(
        "# Report 3\n- **Overall Status:** Validation Failed"
    )
    env.workspace.joinpath("README.md").write_text("Hello")

    env.workspace.joinpath(f"{session_dir}/03/history.context").write_text(
        f"{session_dir}/01/plan.md\n{session_dir}/01/report.md\n{session_dir}/02/plan.md\n"
        f"{session_dir}/02/report.md\n{session_dir}/03/plan.md\n"
        f"{session_dir}/03/report.md"
    )
    env.workspace.joinpath(f"{session_dir}/03/resources.context").write_text(
        "", encoding="utf-8"
    )
    env.workspace.joinpath(f"{session_dir}/03/meta.yaml").write_text(
        "turn_id: '03'\nagent_name: pf"
    )
    return turn_03_plan


def test_auto_pruning_heuristics_acceptance(env, monkeypatch):
    """An off-track turn survives recovery while a validation failure is pruned."""
    env.setup().with_real_filesystem()
    session_dir = ".teddy/sessions/20260511_120000-regression"
    turn_03_plan = _setup_acceptance_session(env, session_dir)

    from teddy_executor.core.ports.outbound import IConfigService

    mock_config = env.get_service(IConfigService)
    mock_config.get_setting.side_effect = lambda k, d=None: {
        "auto_pruning.enabled": True,
        "auto_pruning.prune_validation_failures": True,
    }.get(k, d)

    from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer

    reviewer = env.mock_port(IPlanReviewer)
    reviewer.review.side_effect = lambda plan, project_context=None: plan

    from teddy_executor.core.services.session_planner import SessionPlanner

    planner, call_count = env.mock_port(SessionPlanner), 0

    def mock_planning(turn_dir, message=None):
        nonlocal call_count
        call_count += 1
        if call_count > 1:
            return "CANCELLED", None
        env.workspace.joinpath(f"{turn_dir}/plan.md").write_text(turn_03_plan)
        return "20260511_120000-regression", None

    planner.trigger_new_plan.side_effect = mock_planning

    from tests.harness.drivers.cli_adapter import CliTestAdapter

    cli = CliTestAdapter(monkeypatch, env.workspace)
    cli.run_resume(path=f"{session_dir}/03/plan.md", input="\n")

    reviewer.review.assert_called_once()
    context = reviewer.review.call_args.kwargs.get("project_context")
    items_map = {item.path: item for item in context.items}

    # Turn 01 was 🟢, so it remains selected.
    assert items_map[f"{session_dir}/01/plan.md"].selected is True

    # Turn 02 was OFF-TRACK 🟡 with a SUCCESS report, so the insight it gathered
    # survives the later recovery and both of its records stay in context.
    assert items_map[f"{session_dir}/02/plan.md"].selected is True
    assert items_map[f"{session_dir}/02/report.md"].selected is True
    assert items_map[f"{session_dir}/02/plan.md"].auto_prune_reason is None

    # Turn 03 failed validation.
    assert items_map[f"{session_dir}/03/plan.md"].selected is False
    assert (
        items_map[f"{session_dir}/03/plan.md"].auto_prune_reason
        == "Plan failed validation"
    )


def _setup_over_budget_session(env, session_dir, current_plan):
    """Write a two-turn session whose newest turn carries history records and a large resource."""
    env.workspace.joinpath(f"{session_dir}/01").mkdir(parents=True)
    env.workspace.joinpath(f"{session_dir}/02").mkdir(parents=True)

    env.workspace.joinpath(f"{session_dir}/01/plan.md").write_text(
        "# Turn 1\n\n- **Status:** ON-TRACK 🟢", encoding="utf-8"
    )
    env.workspace.joinpath(f"{session_dir}/01/report.md").write_text(
        "# Report 1\n\n- **Overall Status:** SUCCESS", encoding="utf-8"
    )
    env.workspace.joinpath(f"{session_dir}/02/plan.md").write_text(
        current_plan, encoding="utf-8"
    )
    env.workspace.joinpath(f"{session_dir}/02/report.md").write_text(
        "# Report 2\n\n- **Overall Status:** SUCCESS", encoding="utf-8"
    )

    env.workspace.joinpath("src").mkdir(exist_ok=True)
    env.workspace.joinpath("src/huge_module.py").write_text(
        "value = 1\n" * 600, encoding="utf-8"
    )
    # The resumed plan reads README.md, so pre-flight validation needs the
    # target present before the CLI runs.
    env.workspace.joinpath("README.md").write_text("Hello", encoding="utf-8")

    env.workspace.joinpath(f"{session_dir}/02/history.context").write_text(
        "\n".join(
            [
                f"{session_dir}/01/plan.md",
                f"{session_dir}/01/report.md",
                f"{session_dir}/02/plan.md",
                f"{session_dir}/02/report.md",
            ]
        ),
        encoding="utf-8",
    )
    env.workspace.joinpath(f"{session_dir}/02/resources.context").write_text(
        "src/huge_module.py",
        encoding="utf-8",
    )
    env.workspace.joinpath(f"{session_dir}/02/meta.yaml").write_text(
        "turn_id: '02'\nagent_name: developer", encoding="utf-8"
    )


def test_budget_prunes_a_large_resource_while_keeping_history_records(env, monkeypatch):
    """An over-budget assembly drops the working-set copy, keeping every history record.

    The harness pins the token counter to zero, which makes an over-budget
    assembly unreachable, so this case supplies a counter proportional to
    content length: the large project file then outweighs the resource budget.
    History records live in ``history.context`` and are immune to the budget, so
    only the oversized resource is evicted under ``resources_context_threshold``.
    """
    env.setup().with_real_filesystem()
    session_dir = ".teddy/sessions/20260511_120000-budget"
    current_plan = (
        MarkdownPlanBuilder("Turn 2")
        .with_rationale("Keep the record.")
        .add_read("README.md")
        .build()
    ).replace("Status: Unresolved", "Status: 🟢")
    _setup_over_budget_session(env, session_dir, current_plan)

    from teddy_executor.core.ports.outbound import IConfigService, ILlmClient

    env.get_service(ILlmClient).get_text_token_count.side_effect = (
        lambda text, model=None: len(text)
    )
    mock_config = env.get_service(IConfigService)
    mock_config.get_setting.side_effect = lambda k, d=None: {
        "auto_pruning.enabled": True,
        "auto_pruning.prune_validation_failures": True,
        "auto_pruning.resources_context_threshold": 3000,
    }.get(k, d)

    from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer
    from teddy_executor.core.services.session_planner import SessionPlanner

    reviewer = env.mock_port(IPlanReviewer)
    reviewer.review.side_effect = lambda plan, project_context=None: plan

    planner, call_count = env.mock_port(SessionPlanner), 0

    def mock_planning(turn_dir, message=None):
        nonlocal call_count
        call_count += 1
        if call_count > 1:
            return "CANCELLED", None
        env.workspace.joinpath(f"{turn_dir}/plan.md").write_text(
            current_plan, encoding="utf-8"
        )
        return "20260511_120000-budget", None

    planner.trigger_new_plan.side_effect = mock_planning

    from tests.harness.drivers.cli_adapter import CliTestAdapter

    cli = CliTestAdapter(monkeypatch, env.workspace)
    result = cli.run_resume(path=f"{session_dir}/02/plan.md", input="\n")

    diagnostics = (
        "reviewer.review was not called.\n"
        f"--- stdout ---\n{result.stdout}\n"
        f"--- stderr ---\n{result.stderr}\n"
        f"--- exception ---\n{result.exception!r}"
    )
    assert reviewer.review.call_count == 1, diagnostics
    context = reviewer.review.call_args.kwargs.get("project_context")
    items_map = {item.path: item for item in context.items}

    # The project file is a restorable copy, so it leaves first.
    copy = items_map["src/huge_module.py"]
    assert copy.selected is False
    assert copy.auto_prune_reason == "Pruned to fit context budget"

    # Every turn record survives, because a copy already covered the overage.
    for record in (
        f"{session_dir}/01/plan.md",
        f"{session_dir}/01/report.md",
        f"{session_dir}/02/plan.md",
        f"{session_dir}/02/report.md",
    ):
        assert items_map[record].selected is True, record
