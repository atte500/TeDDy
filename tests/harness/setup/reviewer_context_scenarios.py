"""Canonical context-panel shapes for reviewer tests.

The reviewer's context pane is built from a `ProjectContext` DTO, so a
navigation scenario needs a panel that carries every group (System, Session,
Turn, History), one that carries no history, and none at all. Each shape is
expressed through paths the real predicates classify, not through hand-written
labels, so a shape keeps meaning what its name says.
"""

from __future__ import annotations

from typing import Literal, Optional

from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.domain.models.project_context import (
    ContextItem,
    ProjectContext,
)

ReviewerContextShape = Literal["populated", "history_less", "none", "split"]

SESSION_ROOT = ".teddy/sessions/20260101_120000-navigation"
SESSION_ITEM_PATH = "src/teddy_executor/container.py"
TURN_ITEM_PATH = "docs/project/slices/04-07-section-navigation.md"
RESOURCE_ITEM_PATH = "src/teddy_executor/core/services/context_service.py"
HISTORY_PLAN_PATH = f"{SESSION_ROOT}/01/plan.md"
HISTORY_REPORT_PATH = f"{SESSION_ROOT}/01/report.md"


READ_RESOURCE = "README.md"


def _item(path: str, scope: str, token_count: int) -> ContextItem:
    return ContextItem(path=path, token_count=token_count, git_status="M", scope=scope)


def reviewer_plan(action_count: int = 1) -> Plan:
    """Build the plan the reviewer navigation scenarios drive.

    ``action_count`` lets a scroll-based scenario overflow the tree viewport,
    which a single action never does. The rationale carries a recognized
    heading, so the reviewer builds a Rationale root beside the Action Plan.
    """
    return Plan(
        title="Section navigation",
        rationale="### Summary\nDrive the section tree.",
        actions=[
            ActionData(type="READ", params={"resource": READ_RESOURCE})
            for _ in range(action_count)
        ],
    )


def reviewer_project_context(
    shape: ReviewerContextShape,
) -> Optional[ProjectContext]:
    """Build the context DTO for one canonical panel shape.

    ``none`` yields no DTO at all, so the reviewer builds no Context root.
    ``history_less`` carries one Session and one Turn item, which renders both
    scope groups without a History group. ``populated`` adds two of this
    session's own turn records, which the panel hoists into History and
    excludes from the scope groups. ``split`` carries the three post-split
    scopes (Session, History, Resources) and no Turn item, matching the split
    manifests' working set and history.
    """
    if shape == "none":
        return None

    if shape == "split":
        items = [
            _item(SESSION_ITEM_PATH, "Session", 1200),
            _item(HISTORY_PLAN_PATH, "History", 4500),
            _item(RESOURCE_ITEM_PATH, "Resources", 2500),
        ]
    else:
        items = [
            _item(SESSION_ITEM_PATH, "Session", 1200),
            _item(TURN_ITEM_PATH, "Turn", 800),
        ]
        if shape == "populated":
            items.extend(
                [
                    _item(HISTORY_PLAN_PATH, "Turn", 600),
                    _item(HISTORY_REPORT_PATH, "Turn", 700),
                ]
            )

    return ProjectContext(
        header="Test Context",
        content="Test context content.",
        items=items,
        agent_name="Developer",
        system_prompt_tokens=4000,
        content_tokens=sum(item.token_count for item in items),
        total_window=200000,
        session_root=SESSION_ROOT,
    )
