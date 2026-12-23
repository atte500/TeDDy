"""Unit coverage for the split-manifest scopes in the pruning service.

Retention and validation prune the session's own turn records in ``History``
scope, while the token budget trims the current turn's working set in
``Resources`` scope. The legacy ``Turn`` scope stays handled until the seam
flips and Cleanup deletes it.
"""

from unittest.mock import create_autospec

from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.services.session_pruning_service import SessionPruningService
from tests.harness.setup.fake_config_service import InMemoryConfigService
from tests.harness.setup.pruning_scenarios import (
    history_context,
    resource_path,
    resources_context,
    turn_context,
    turn_path,
    turn_record_path,
)


def _no_turn_files() -> IFileSystemManager:
    """A file system where no turn artifact exists."""
    files = create_autospec(IFileSystemManager, instance=True)
    files.path_exists.return_value = False
    return files


def _prune(items, *, settings, files=None):
    """Run the outermost pruning entry point over ``items``."""
    service = SessionPruningService(
        config_service=InMemoryConfigService(settings),
        file_system_manager=files if files is not None else _no_turn_files(),
    )
    return service.prune(ProjectContext(items=items, header="", content=""))


def _selected_by_path(context: ProjectContext) -> dict[str, bool]:
    return {item.path: item.selected for item in context.items}


def _history_pair(turn_id: int) -> list[ContextItem]:
    """One History-scoped turn's plan and report records."""
    return [
        ContextItem(
            path=turn_record_path(turn_id, filename),
            token_count=100,
            git_status="  ",
            scope="History",
        )
        for filename in ("plan.md", "report.md")
    ]


def test_history_scope_retention_counts_and_drops_turn_ids():
    """Eleven History turns against a ceiling of ten drop ids 1-5 and keep six."""
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.max_history_retention": 10,
        "auto_pruning.retention_batch": 5,
        "auto_pruning.resources_context_threshold": 0,
    }

    context = _prune(history_context(range(1, 12)), settings=settings)

    selected = _selected_by_path(context)
    assert [selected[turn_path(turn_id)] for turn_id in range(1, 12)] == (
        [False] * 5 + [True] * 6
    )
    reasons = {item.auto_prune_reason for item in context.items if not item.selected}
    assert reasons == {"Turn exceeds retention limit of 10"}


def test_resources_scope_items_do_not_count_toward_history_retention():
    """A working-set entry sitting in a turn directory does not join the history count."""
    items = history_context([1, 2, 3, 4]) + [
        ContextItem(
            path=turn_path(5),
            token_count=100,
            git_status="  ",
            scope="Resources",
        )
    ]
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.max_history_retention": 3,
        "auto_pruning.retention_batch": 1,
        "auto_pruning.resources_context_threshold": 0,
    }

    context = _prune(items, settings=settings)

    selected = _selected_by_path(context)
    assert [selected[turn_path(turn_id)] for turn_id in range(1, 5)] == [
        False,
        True,
        True,
        True,
    ]
    assert selected[turn_path(5)] is True


def test_resources_scope_budget_drops_largest_working_set_entries():
    """A working set over the threshold loses its largest entries until it fits."""
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.resources_context_threshold": 1000,
    }

    context = _prune(resources_context([800, 300, 100]), settings=settings)

    selected = _selected_by_path(context)
    assert selected[resource_path(1)] is False
    assert selected[resource_path(2)] is True
    assert selected[resource_path(3)] is True


def test_a_large_history_record_sits_outside_the_resource_budget():
    """The budget bounds the working set only, so a huge record never empties it."""
    items = [
        ContextItem(
            path=turn_path(1),
            token_count=50_000,
            git_status="  ",
            scope="History",
        ),
        *resources_context([800, 400]),
    ]
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.resources_context_threshold": 1000,
    }

    context = _prune(items, settings=settings)

    selected = _selected_by_path(context)
    assert selected[turn_path(1)] is True
    assert selected[resource_path(1)] is False
    assert selected[resource_path(2)] is True


def test_a_deleted_working_set_entry_is_deselected():
    """Deletion follows the working set, so a Resources-scope 'D' file leaves."""
    items = [
        ContextItem(
            path=resource_path(1),
            token_count=100,
            git_status="D",
            scope="Resources",
        )
    ]
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.resources_context_threshold": 0,
    }

    context = _prune(items, settings=settings)

    pruned = context.items[0]
    assert pruned.selected is False
    assert pruned.auto_prune_reason == "File deleted from disk"


def test_validation_failure_pruning_reads_history_scope_reports():
    """A failed History report leaves once a later turn succeeds."""
    items = _history_pair(1) + _history_pair(2)
    files = create_autospec(IFileSystemManager, instance=True)
    files.path_exists.return_value = True
    files.read_file.side_effect = lambda path: (
        "- **Overall Status:** Validation Failed"
        if path == turn_record_path(1, "report.md")
        else "- **Overall Status:** SUCCESS"
    )
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.prune_validation_failures": True,
        "auto_pruning.resources_context_threshold": 0,
    }

    context = _prune(items, settings=settings, files=files)

    selected = _selected_by_path(context)
    assert selected[turn_record_path(1, "plan.md")] is False
    assert selected[turn_record_path(1, "report.md")] is False
    assert selected[turn_record_path(2, "plan.md")] is True
    assert selected[turn_record_path(2, "report.md")] is True
    reasons = {item.auto_prune_reason for item in context.items if not item.selected}
    assert reasons == {"Plan failed validation"}


def test_a_config_naming_the_legacy_retention_key_does_not_bound_the_turns():
    """max_turns_retention is undeclared, so the renamed ceiling defaults to no retention."""
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.max_turns_retention": 3,
        "auto_pruning.retention_batch": 1,
        "auto_pruning.resources_context_threshold": 0,
    }

    context = _prune(turn_context(range(1, 8)), settings=settings)

    assert [item.selected for item in context.items] == [True] * 7


def test_a_config_naming_the_legacy_threshold_leaves_the_working_set_untouched():
    """turn_context_threshold is undeclared, so the renamed budget defaults to disabled."""
    items = [
        ContextItem(
            path="src/big.py",
            token_count=500,
            git_status="  ",
            scope="Turn",
        )
    ]
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.turn_context_threshold": 100,
    }

    context = _prune(items, settings=settings)

    assert context.items[0].selected is True


def test_turn_scope_is_still_counted_under_the_renamed_ceiling():
    """The legacy Turn scope stays handled through the migration."""
    settings = {
        "auto_pruning.enabled": True,
        "auto_pruning.max_history_retention": 10,
        "auto_pruning.retention_batch": 5,
        "auto_pruning.resources_context_threshold": 0,
    }

    context = _prune(turn_context(range(1, 12)), settings=settings)

    selected = _selected_by_path(context)
    assert [selected[turn_path(turn_id)] for turn_id in range(1, 12)] == (
        [False] * 5 + [True] * 6
    )
