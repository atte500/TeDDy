from types import SimpleNamespace

import pytest

from teddy_executor.core.domain.models.execution_report import ActionLog, ActionStatus
from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_execution import (
    format_action_log,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    MAX_INLINE_PARAM_LENGTH,
    format_context_item_label,
    format_system_prompt_label,
    needs_external_editor,
    populate_context_detail,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import DetailItem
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
    pane = []
    data = {"type": "CONTEXT_ROOT"}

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
                path="turn_file.py",
                token_count=50,
                git_status="",
                scope="Turn",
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

    # Act
    populate_context_detail(app, pane, data)

    # Assert
    # Extract DetailItem values from the pane
    detail_map = {
        item.data["key"]: item.data["val"]
        for item in pane
        if isinstance(item, DetailItem)
    }

    # Total Context should be content_tokens + system_prompt_tokens
    # 1000 + 500 = 1500 -> 1.5k / 128k tokens
    assert "Total Context" in detail_map
    assert "1.5k / 128k tokens" in detail_map["Total Context"]

    # System should be (system_prompt_tokens + system_info_tokens)
    # system_info_tokens = content_tokens - sum(selected_item_tokens)
    # = 1000 - (100 + 50 + 25) = 825
    # System = 500 + 825 = 1325 -> 1.3k
    assert "• System" in detail_map
    assert "1.3k" in detail_map["• System"]

    # Session, Turn, History should remain unchanged
    assert "• Session" in detail_map
    assert "• Turn" in detail_map
    assert "• History" in detail_map


def test_populate_context_detail_system_info_tokens_equals_content_tokens_when_no_files_selected():
    """
    Scenario: No files selected
    Tests that when selected_file_tokens == 0, system_info_tokens equals content_tokens
    and System shows all of it plus the system prompt.
    """
    # Arrange
    app = SimpleNamespace()
    pane = []
    data = {"type": "CONTEXT_ROOT"}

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
    populate_context_detail(app, pane, data)

    # Assert
    detail_map = {
        item.data["key"]: item.data["val"]
        for item in pane
        if isinstance(item, DetailItem)
    }

    # Total Context should be content_tokens + system_prompt_tokens
    assert "Total Context" in detail_map
    assert "1.5k / 128k tokens" in detail_map["Total Context"]

    # System should be (system_prompt_tokens + system_info_tokens)
    # system_info_tokens = content_tokens - 0 = 1000
    # System = 500 + 1000 = 1500 -> 1.5k
    assert "• System" in detail_map
    assert "1.5k" in detail_map["• System"]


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


def test_the_context_root_states_the_model_provider_and_session_cost():
    """A reviewer sees who answers and what the session has spent before approving."""
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(
        header="H",
        content="C",
        model_name=COSTED_SESSION.model,
        session_cost=COSTED_SESSION.session_cost,
    )

    populate_context_detail(app, pane, {"type": "CONTEXT_ROOT"})

    detail_map = {
        item.data["key"]: item.data["val"]
        for item in pane
        if isinstance(item, DetailItem)
    }
    assert detail_map["Model"] == "~deepseek/deepseek-flash-latest"
    assert detail_map["Provider"] == "openrouter"
    assert detail_map["Session Cost"] == "$0.4200"


def test_the_context_root_states_placeholders_for_an_unresolved_identity_and_an_unrecorded_cost():
    """An unresolved model and an unmeasured turn render placeholders, never blanks."""
    app = SimpleNamespace()
    pane = []
    app.project_context = ProjectContext(header="H", content="C")

    populate_context_detail(app, pane, {"type": "CONTEXT_ROOT"})

    detail_map = {
        item.data["key"]: item.data["val"]
        for item in pane
        if isinstance(item, DetailItem)
    }
    assert detail_map["Model"] == "Unknown"
    assert detail_map["Provider"] == "unknown"
    assert detail_map["Session Cost"] == "$???"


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
