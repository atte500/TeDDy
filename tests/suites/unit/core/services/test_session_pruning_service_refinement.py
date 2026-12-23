import pytest
from unittest.mock import create_autospec
from teddy_executor.core.services.session_pruning_service import SessionPruningService
from teddy_executor.core.domain.models import ProjectContext
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager


@pytest.fixture
def mock_config():
    service = create_autospec(IConfigService, instance=True)
    service.get_setting.side_effect = lambda key, default=None: {
        "auto_pruning.enabled": True,
        "auto_pruning.resources_context_threshold": 10000,
        "auto_pruning.prune_validation_failures": True,
        "auto_pruning.max_history_retention": 25,
    }.get(key, default)
    return service


@pytest.fixture
def mock_fs():
    mock = create_autospec(IFileSystemManager, instance=True)
    mock.path_exists.return_value = True
    mock.read_file.return_value = ""
    return mock


@pytest.fixture
def service(mock_config, mock_fs):
    return SessionPruningService(
        config_service=mock_config,
        file_system_manager=mock_fs,
    )


def test_prune_accepts_current_status(service):
    """
    Contract: Verify that the prune method accepts the current_status argument.
    """
    # Arrange
    context = ProjectContext(items=[], header="", content="")

    # Act & Assert (Should not raise TypeError)
    service.prune(context, current_status="SUCCESS 🟢")


def test_global_budget_includes_all_selected_tokens_and_system_prompt(
    service, mock_config
):
    """
    Logic: The global token summation covers only selected Resources-scope files
    (system prompt and Session scope excluded). Only Resources-scope files are
    eligible for pruning; Session files are never pruned.
    """
    from teddy_executor.core.domain.models.project_context import ContextItem

    # Override threshold to 5000 for this test to trigger pruning.
    # Resources-scope items: 4000 + 2000 = 6000
    # Session-scope item: 2000 (excluded from the budget)
    # Resources total = 6000 > threshold of 5000 → pruning triggered.
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "auto_pruning.enabled": True,
        "auto_pruning.resources_context_threshold": 5000,
        "auto_pruning.prune_validation_failures": True,
        "auto_pruning.max_history_retention": 25,
    }.get(key, default)
    items = [
        ContextItem(
            path="src/login.py", scope="Session", token_count=2000, git_status=" "
        ),
        ContextItem(
            path=".teddy/sessions/S/01/plan.md",
            scope="Resources",
            token_count=4000,
            git_status=" ",
        ),
        ContextItem(
            path="02/plan.md", scope="Resources", token_count=2000, git_status=" "
        ),
    ]
    context = ProjectContext(
        items=items,
        header="",
        content="",
        system_prompt_tokens=3000,
    )

    # Act
    result = service.prune(context)

    # Assert
    # The largest Resources-scope item (4000 tokens) must be pruned first.
    # This reduces the Resources total from 6000 to 2000, which is below the 5000
    # threshold, so the smaller 2000-token resource stays selected.
    large_resource = next(i for i in result.items if "01/plan.md" in i.path)
    small_resource = next(i for i in result.items if "02/plan.md" in i.path)
    session_item = next(i for i in result.items if "src/login.py" in i.path)

    assert large_resource.selected is False
    assert large_resource.auto_prune_reason == "Pruned to fit context budget"
    assert small_resource.selected is True
    assert session_item.selected is True


def test_resources_context_threshold_no_longer_falls_back(service, mock_config):
    """
    Seam: When only the old global_context_threshold config key is set,
    the pruning service must NOT fall back to it. The threshold must be 0
    (skip pruning) because resources_context_threshold is not configured.
    """
    from teddy_executor.core.domain.models.project_context import ContextItem

    # Configure mock to return None for new key, but value for old key
    def config_side_effect(key, default=None):
        config_map = {
            "auto_pruning.enabled": True,
            "auto_pruning.resources_context_threshold": None,  # new key NOT set
            "auto_pruning.global_context_threshold": 5000,  # old key IS set (must be ignored)
            "auto_pruning.prune_validation_failures": True,
            "auto_pruning.max_history_retention": 25,
            "auto_pruning.preserve_message_turns": True,
        }
        return config_map.get(key, default)

    mock_config.get_setting.side_effect = config_side_effect

    items = [
        ContextItem(
            path=".teddy/sessions/S/turn1/plan.md",
            scope="Resources",
            token_count=10000,
            git_status=" ",
        ),
    ]
    context = ProjectContext(items=items, header="", content="")

    # Act
    result = service.prune(context)

    # Assert: Since resources_context_threshold is None (treated as 0),
    # the global budget heuristic is skipped. The large file should NOT be pruned.
    resource_item = next(i for i in result.items if "plan.md" in i.path)
    assert resource_item.selected is True, (
        "Expected large Resources file to remain selected when "
        "resources_context_threshold is None (budget heuristic skipped), "
        "but it was pruned."
    )
    assert resource_item.auto_prune_reason is None


def test_global_budget_strictly_protects_initial_request(service, mock_config):
    """
    Logic: Even if initial_request.md is extremely large and we exceed the global budget,
    it must be protected and never pruned.
    """
    from teddy_executor.core.domain.models.project_context import ContextItem

    # Initial request (Session scope) = 8000 tokens. (Must NOT be pruned!)
    # Resources file = 4000 tokens. (Eligible to prune!)
    # System prompt = 1000 tokens.
    # Override threshold to 3000 to ensure the Resources-scope-only sum (4000)
    # exceeds budget. Session-scope and system prompt tokens are excluded.
    mock_config.get_setting.side_effect = lambda key, default=None: {
        "auto_pruning.enabled": True,
        "auto_pruning.resources_context_threshold": 3000,
        "auto_pruning.prune_validation_failures": True,
        "auto_pruning.max_history_retention": 25,
    }.get(key, default)

    items = [
        ContextItem(
            path=".teddy/sessions/S/initial_request.md",
            scope="Session",
            token_count=8000,
            git_status=" ",
        ),
        ContextItem(
            path="02/plan.md", scope="Resources", token_count=4000, git_status=" "
        ),
    ]
    context = ProjectContext(
        items=items,
        header="",
        content="",
        system_prompt_tokens=1000,
    )

    # Act
    result = service.prune(context)

    # Assert
    init_req_item = next(i for i in result.items if "initial_request.md" in i.path)
    resource_item = next(i for i in result.items if "02/plan.md" in i.path)

    # Resource item is pruned because the Resources-scope-only sum (4000) exceeds
    # the threshold (3000). Session scope items and system prompt tokens are excluded.
    assert init_req_item.selected is True
    assert resource_item.selected is False
    assert resource_item.auto_prune_reason == "Pruned to fit context budget"


def test_extract_turn_id_extracts_target_from_markdown_link(service):
    """Scenario: A link-shaped path resolves to the target's turn id.

    Single-sourcing the normalization through the shared helper makes
    ``_extract_turn_id`` link-aware, so a ``[label](target)`` path yields the
    numeric turn directory of the TARGET rather than the raw link string.
    """
    assert service._extract_turn_id("[01/report.md](01/report.md)") == "01"
