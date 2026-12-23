"""Canonical pruning retention scenarios for batch-boundary tests.

Retention pruning classifies ``ContextItem`` values by the turn id encoded in
the path, so a run of items with sequential ids drives every batch boundary by
construction. These scenarios build that run without a real session, so a
pruning test reads one builder instead of inventing turn directories.

The module is data only: it imports no pruning-service code, so a test cannot
couple to the implementation it exercises.
"""

from collections.abc import Iterable

from teddy_executor.core.domain.models.project_context import ContextItem

TURN_ROOT = ".teddy/sessions/retention-scenario"
TURN_TOKEN_COUNT = 100


def turn_record_path(turn_id: int, name: str) -> str:
    """The canonical path for a turn record ``name`` stored under ``turn_id``."""
    return f"{TURN_ROOT}/{turn_id:02d}/{name}"


def turn_path(turn_id: int) -> str:
    """The canonical Turn-scoped path carrying ``turn_id`` in its directory."""
    return turn_record_path(turn_id, "plan.md")


def turn_context(turn_ids: Iterable[int]) -> list[ContextItem]:
    """Build one Turn-scoped item per id, preserving the given order.

    Explicit ids let a test express a gap, because the retention heuristic
    counts turn ids rather than items.
    """
    return [
        ContextItem(
            path=turn_path(turn_id),
            token_count=TURN_TOKEN_COUNT,
            git_status="  ",
            scope="Turn",
        )
        for turn_id in turn_ids
    ]


def history_context(turn_ids: Iterable[int]) -> list[ContextItem]:
    """Build one History-scoped item per turn id, preserving the given order.

    History scope carries this session's own turn records, so each item reuses
    the record path while reporting the History scope.
    """
    return [
        ContextItem(
            path=turn_path(turn_id),
            token_count=TURN_TOKEN_COUNT,
            git_status="  ",
            scope="History",
        )
        for turn_id in turn_ids
    ]


def resource_path(index: int) -> str:
    """The canonical Resources-scoped path for the ``index``-th working-set file."""
    return f"src/resource-{index}.txt"


def resources_context(token_counts: Iterable[int]) -> list[ContextItem]:
    """Build one Resources-scoped item per token count, in declaration order."""
    return [
        ContextItem(
            path=resource_path(index),
            token_count=token_count,
            git_status="  ",
            scope="Resources",
        )
        for index, token_count in enumerate(token_counts, start=1)
    ]


def sequential_turn_context(turn_count: int, start: int = 1) -> list[ContextItem]:
    """Build ``turn_count`` consecutive turns, ids ``start`` upward."""
    return turn_context(range(start, start + turn_count))
