from types import SimpleNamespace

import pytest

from teddy_executor.core.domain.models.execution_report import ActionLog, ActionStatus
from teddy_executor.core.domain.models.plan import ActionData, ActionType, Plan
from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_execution import (
    format_action_log,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    DESCRIPTION_DETAIL_KEY,
    MAX_INLINE_PARAM_LENGTH,
    _apply_param_edit,
    format_context_item_label,
    format_system_prompt_label,
    needs_external_editor,
    populate_context_detail,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
    CONTEXT_ROOT,
    SYSTEM_LABEL,
)
from tests.harness.drivers.tui_driver import TuiDriver
from tests.harness.observers.detail_pane_reader import read_detail_rows
from tests.harness.setup.context_scenarios import COSTED_SESSION


def test_format_action_log_success():
    """Tests formatting of a successful action log."""
    log = ActionLog(
        action_type="CREATE",
        params={"path": "test.txt"},
        status=ActionStatus.SUCCESS,
        details="File created successfully.",
    )

    formatted = format_action_log(log)

    assert "- **Overall Status:** SUCCESS" in formatted
    assert "### `CREATE`: test.txt" in formatted
    assert "- **Status:** SUCCESS" in formatted
    assert "- **Details:** `File created successfully.`" in formatted


def test_format_action_log_failure_with_output():
    """Tests formatting of a failed EXECUTE action with stdout/stderr."""
    log = ActionLog(
        action_type="EXECUTE",
        params={"command": "ls non_existent"},
        status=ActionStatus.FAILURE,
        failed_command="ls non_existent",
        details={
            "return_code": 1,
            "stdout": "out",
            "stderr": "err",
            "diff": "--- a\n+++ b",
            "failed_command": "ls non_existent",
        },
    )

    formatted = format_action_log(log)

    assert "- **Overall Status:** FAILURE" in formatted
    assert "- **Status:** FAILURE" in formatted
    assert "- **Failed Command:** `ls non_existent`" in formatted
    assert "- **Return Code:** `1`" in formatted
    assert "#### `stdout`\n```text\nout\n```" in formatted
    assert "#### `stderr`\n```text\nerr\n```" in formatted
    assert "#### `diff`\n```diff\n--- a\n+++ b\n```" in formatted


def test_populate_context_detail_shows_merged_system_line():
    """
    Scenario: Context Aggregate View with content_tokens
    Tests that populate_context_detail() computes system_info_tokens from
    content_tokens - selected_item_tokens and shows the merged System line.
    """
    # Arrange
    app = SimpleNamespace()

    # Create a ProjectContext with content_tokens and selected items
    app.project_context = ProjectContext(
        header="H",
        content="C",
        items=[
            ContextItem(
                path="session_file.py",
                token_count=100,
                git_status="",
                scope="Session",
                selected=True,
            ),
            ContextItem(
                path="resource_file.py",
                token_count=50,
                git_status="",
                scope="Resources",
                selected=True,
            ),
            ContextItem(
                path="history_file.py",
                token_count=25,
                git_status="",
                scope="Session",
                selected=True,
            ),
        ],
        agent_name="Developer",
        system_prompt_tokens=500,
        content_tokens=1000,
        total_window=128000,
    )

    # Act - the Context root states the total alone; a scope row adds the
    # breakdown.
    root_pane = []
    populate_context_detail(app, root_pane, CONTEXT_ROOT)
    root_map = read_detail_rows(root_pane)

    scope_pane = []
    populate_context_detail(app, scope_pane, SYSTEM_LABEL)
    detail_map = read_detail_rows(scope_pane)

    # Assert - the total is content_tokens + system_prompt_tokens
    # 1000 + 500 = 1500 -> 1.5k / 128k tokens, stated on both payloads
    assert root_map["Context"] == "1.5k / 128k tokens"
    assert "• System" not in root_map
    assert detail_map["Context"] == "1.5k / 128k tokens"

    # System should be (system_prompt_tokens + system_info_tokens)
    # system_info_tokens = content_tokens - sum(selected_item_tokens)
    # = 1000 - (100 + 50 + 25) = 825
    # System = 500 + 825 = 1325 -> 1.3k
    assert detail_map["• System"] == "1.3k"

    # Session, Resources, History remain in the breakdown
    assert "• Session" in detail_map
    assert "• Resources" in detail_map
    assert "• History" in detail_map


def test_populate_context_detail_system_info_tokens_equals_content_tokens_when_no_files_selected():
    """
    Scenario: No files selected
    Tests that when selected_file_tokens == 0, system_info_tokens equals content_tokens
    and System shows all of it plus the system prompt.
    """
    # Arrange
    app = SimpleNamespace()

    # Create a ProjectContext with content_tokens but NO selected items
    app.project_context = ProjectContext(
        header="H",
        content="C",
        items=[
            ContextItem(
                path="session_file.py",
                token_count=100,
                git_status="",
                scope="Session",
                selected=False,  # Not selected
            ),
        ],
        agent_name="Developer",
        system_prompt_tokens=500,
        content_tokens=1000,
        total_window=128000,
    )

    # Act
    scope_pane = []
    populate_context_detail(app, scope_pane, SYSTEM_LABEL)
    detail_map = read_detail_rows(scope_pane)

    # Assert - a scope row states the total plus the breakdown
    assert detail_map["Context"] == "1.5k / 128k tokens"

    # System should be (system_prompt_tokens + system_info_tokens)
    # system_info_tokens = content_tokens - 0 = 1000
    # System = 500 + 1000 = 1500 -> 1.5k
    assert detail_map["• System"] == "1.5k"


def test_inline_param_budget_is_one_hundred_characters():
    """The milestone's Tier 2 Editing requirement fixes the budget at 100."""
    assert MAX_INLINE_PARAM_LENGTH == 100


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param("echo hi", False, id="short-single-line"),
        pytest.param("c" * MAX_INLINE_PARAM_LENGTH, False, id="exactly-at-budget"),
        pytest.param(
            "c" * (MAX_INLINE_PARAM_LENGTH + 1), True, id="one-char-over-budget"
        ),
        pytest.param("echo one\necho two", True, id="multiline"),
        pytest.param("echo one\r\necho two", True, id="crlf-multiline"),
        pytest.param(", ".join(["query"] * 4), False, id="joined-list-within-budget"),
        pytest.param(", ".join(["q" * 30] * 4), True, id="joined-list-over-budget"),
        pytest.param("42", False, id="scalar-rendered-as-text"),
    ],
)
def test_needs_external_editor(value: str, expected: bool):
    """Only a value above the budget or carrying a newline needs the editor."""
    assert needs_external_editor(value) is expected


@pytest.mark.parametrize(
    ("model_name", "expected"),
    [
        pytest.param(
            "openrouter/~deepseek/deepseek-flash-latest",
            "openrouter/~deepseek/deepseek-flash-latest",
            id="known-provider",
        ),
        pytest.param("gpt-4o", "gpt-4o", id="provider-less"),
        pytest.param("Unknown", "Unknown", id="unresolved"),
    ],
)
def test_the_context_root_states_one_combined_model_row(model_name, expected):
    """The provider rides on the model row, and only when one was derived.

    A LiteLLM provider prefix is optional, so a provider-less model states
    its bare name and an unresolved one states ``Unknown`` rather than
    inventing a provider.
    """
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(header="H", content="C", model_name=model_name)

    populate_context_detail(app, pane, CONTEXT_ROOT)

    detail_map = read_detail_rows(pane)
    assert detail_map["Model"] == expected
    assert "Provider" not in detail_map


def test_the_context_root_states_the_session_cost():
    """A reviewer sees what the session has spent before approving."""
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(
        header="H",
        content="C",
        model_name=COSTED_SESSION.model,
        session_cost=COSTED_SESSION.session_cost,
    )

    populate_context_detail(app, pane, CONTEXT_ROOT)

    assert read_detail_rows(pane)["Session Cost"] == "$0.4200"


def test_an_unrecorded_cost_renders_an_honest_placeholder():
    """An unmeasured turn states ``$???`` rather than a fabricated zero."""
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(header="H", content="C")

    populate_context_detail(app, pane, CONTEXT_ROOT)

    assert read_detail_rows(pane)["Session Cost"] == "$???"


class _StubSessionManager:
    """A session manager answering one turn's persisted usage pair."""

    def __init__(self, meta: dict[str, int]) -> None:
        self._meta = dict(meta)

    def load_turn_meta(self, turn_dir: str) -> dict[str, int]:
        return dict(self._meta)


def test_the_context_root_states_the_cached_share_from_the_turn_metadata():
    """The panel states the cache share the console already renders.

    Both surfaces derive it from the reviewed turn's cumulative token
    pair, which the reviewer reads through the session manager it
    already holds.
    """
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(
        header="H", content="C", model_name="openai/gpt-4o", session_cost=0.1234
    )
    app.plan = SimpleNamespace(plan_path=".teddy/sessions/s/01/plan.md")
    app._session_manager = _StubSessionManager(
        {"cumulative_prompt_tokens": 1000, "cumulative_cached_tokens": 250}
    )

    populate_context_detail(app, pane, CONTEXT_ROOT)

    assert read_detail_rows(pane)["Session Cost"] == "$0.1234 (25% cached)"


def test_a_payload_matching_no_branch_states_only_the_total():
    """The total precedes the dispatch, so no unknown payload widens."""
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(
        header="H",
        content="C",
        system_prompt_tokens=500,
        content_tokens=1000,
        total_window=128000,
    )

    populate_context_detail(app, pane, None)

    assert [item.data["key"] for item in pane] == ["Context"]
    assert pane[0].data["val"] == "1.5k / 128k tokens"


def _labelled_item(selected: bool) -> ContextItem:
    return ContextItem(
        path="src/core.py",
        token_count=1200,
        git_status="M",
        scope="Session",
        selected=selected,
    )


@pytest.mark.parametrize(
    "label",
    [
        pytest.param(format_system_prompt_label("Developer", 4000), id="persona-leaf"),
        pytest.param(
            format_context_item_label(_labelled_item(True)), id="selected-item"
        ),
        pytest.param(
            format_context_item_label(_labelled_item(False)), id="unselected-item"
        ),
    ],
)
def test_a_tree_label_reserves_no_gutter_of_its_own(label: str):
    """Every label branch starts on its own first glyph.

    The tree guide commits its cells before a label renders, so only a label
    carrying no leading whitespace can share the gutter of a sibling row at
    equal depth.
    """
    assert not label.startswith(" ")


def test_description_edit_writes_the_field_not_the_parameter_map():
    """A description edit lands where the row label reads it.

    The row states ``action.description``, so a write into the parameter map
    would accept the edit and change nothing a reviewer can see.
    """
    action = ActionData(
        type=ActionType.CREATE,
        params={"path": "a.py"},
        description="Create the cache adapter",
    )

    _apply_param_edit(action, DESCRIPTION_DETAIL_KEY, "Create the cache port")

    assert action.description == "Create the cache port"
    assert DESCRIPTION_DETAIL_KEY not in action.params


@pytest.mark.anyio
async def test_revert_restores_the_description_captured_at_mount(mock_env, mock_fs):
    """Reverting restores the description the action was mounted with.

    The text and the marker travel together: a revert that cleared one while
    leaving the other behind would tell the reviewer the action is pristine
    when it is not. The edit is written by hand here so the case fails only on
    the restore, never on the route that another case already pins.
    """
    action = ActionData(
        type=ActionType.CREATE,
        params={"path": "a.py"},
        description="Create the cache adapter",
    )
    plan = Plan(
        title="Description revert",
        rationale="### Summary\nRestore the description.",
        actions=[action],
    )
    driver = TuiDriver(plan=plan, system_env=mock_env, file_system=mock_fs)

    async with driver.interaction() as pilot:
        node = driver.find_node(pilot, lambda data: isinstance(data, ActionData))
        driver.tree(pilot).move_cursor(node)
        await pilot.pause()

        action.description = "Create the cache port"
        action.modified = True
        action.modified_fields.append(DESCRIPTION_DETAIL_KEY)

        await pilot.press("r")
        await pilot.pause()

        assert action.description == "Create the cache adapter"
        assert action.modified is False
        assert action.modified_fields == []
