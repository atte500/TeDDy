"""Canonical context-payload scenarios for partition tests.

The context service decides a payload section from the scope key and the
own-session predicate, both of which a plain ``ProjectContext`` value can carry.
These scenarios supply the three paths that drive every branch, so a service
test reads one named bundle instead of inventing session directories.

The module is data only: it imports no context-service code, so it cannot couple
a test to the implementation it exercises.
"""

from collections.abc import Sequence
from typing import NamedTuple

SESSION_ROOT = ".teddy/sessions/20260101_120000-payload-layout"
SESSION_DOCUMENT = "docs/project/PROJECT.md"
OWN_HISTORY_REQUEST = f"{SESSION_ROOT}/initial_request.md"
TURN_DOCUMENT = "src/teddy_executor/core/services/context_service.py"
HISTORY_DOCUMENT = f"{SESSION_ROOT}/01/plan.md"
RESOURCE_DOCUMENT = "src/teddy_executor/core/services/session_service.py"


def content_for(path: str) -> str:
    """A deterministic body naming its path, so two paths never collide."""
    return f"CANONICAL CONTENT: {path}\n"


def _file_contents_for(context_files: dict[str, list[str]]) -> dict[str, str]:
    """Deterministic content per path, with a shared path kept to one entry."""
    file_contents: dict[str, str] = {}
    for paths in context_files.values():
        for path in paths:
            file_contents.setdefault(path, content_for(path))
    return file_contents


class ContextScenario(NamedTuple):
    """A scope mapping, its contents, the session root, and the reviewer's two rows."""

    context_files: dict[str, list[str]]
    file_contents: dict[str, str]
    session_root: str | None
    model: str | None = None
    session_cost: float | None = None

    def get_context_kwargs(self) -> dict[str, object]:
        """Forward every seam keyword, so a service test never assembles the dict.

        Both reviewer rows default to ``None``, which reads as "no model
        resolved, no cost recorded" for every scenario that omits them.
        """
        return {
            "context_files": self.context_files,
            "session_root": self.session_root,
            "model": self.model,
            "session_cost": self.session_cost,
        }


def context_scenario(
    session: Sequence[str] | None = None,
    turn: Sequence[str] | None = None,
    session_root: str | None = SESSION_ROOT,
    model: str | None = None,
    session_cost: float | None = None,
) -> ContextScenario:
    """Build a scenario while always emitting both scope keys.

    An empty mapping reads as "no context files given" and falls back to the
    default vault paths, so the empty scenario keeps both keys present with
    empty lists to express an empty payload instead.
    """
    context_files = {"Session": list(session or []), "Turn": list(turn or [])}
    return ContextScenario(
        context_files=context_files,
        file_contents=_file_contents_for(context_files),
        session_root=session_root,
        model=model,
        session_cost=session_cost,
    )


MIXED_SCOPES = context_scenario(
    session=[SESSION_DOCUMENT, OWN_HISTORY_REQUEST],
    turn=[TURN_DOCUMENT],
)

COSTED_SESSION = context_scenario(
    session=MIXED_SCOPES.context_files["Session"],
    turn=MIXED_SCOPES.context_files["Turn"],
    model="openrouter/~deepseek/deepseek-flash-latest",
    session_cost=0.42,
)

EXPORT_SCOPES = context_scenario(
    session=[SESSION_DOCUMENT, OWN_HISTORY_REQUEST],
    turn=[TURN_DOCUMENT],
    session_root=None,
)


def split_context_scenario(  # noqa: PLR0913 - mirrors context_scenario, adding the split Resources scope
    session: Sequence[str] | None = None,
    history: Sequence[str] | None = None,
    resources: Sequence[str] | None = None,
    session_root: str | None = SESSION_ROOT,
    model: str | None = None,
    session_cost: float | None = None,
) -> ContextScenario:
    """Build a scenario while always emitting all three split-manifest scope keys.

    An empty mapping reads as "no context files given" and falls back to the
    default vault paths, so the empty scenario keeps all three keys present with
    empty lists to express an empty payload instead.
    """
    context_files = {
        "Session": list(session or []),
        "History": list(history or []),
        "Resources": list(resources or []),
    }
    return ContextScenario(
        context_files=context_files,
        file_contents=_file_contents_for(context_files),
        session_root=session_root,
        model=model,
        session_cost=session_cost,
    )


SPLIT_SCOPES = split_context_scenario(
    session=[SESSION_DOCUMENT],
    history=[HISTORY_DOCUMENT],
    resources=[RESOURCE_DOCUMENT],
)
