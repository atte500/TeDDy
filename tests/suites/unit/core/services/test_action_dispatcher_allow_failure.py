"""Contract tests for the Allow Failure flag in ActionDispatcher.

The flag tolerates a runtime failure and names nothing the adapters accept, so
it must be stripped before dispatch: an adapter method has no `allow_failure`
parameter and would raise on the leak.
"""

from typing import Any, Optional

import pytest

from teddy_executor.core.domain.models import ActionData, ActionStatus
from teddy_executor.core.services.action_dispatcher import ActionDispatcher


class _StubAction:
    """Hand-rolled action double capturing the params the adapter receives."""

    def __init__(self, result: Any) -> None:
        self._result = result
        self.received_params: Optional[dict] = None

    def execute(self, **kwargs) -> Any:
        self.received_params = kwargs
        return self._result


class _StubFactory:
    """Hand-rolled factory double returning the stub action."""

    def __init__(self, action: _StubAction) -> None:
        self._action = action

    def create_action(
        self,
        action_type: str,
        params: Optional[dict] = None,
        session_root: Optional[str] = None,
    ) -> _StubAction:
        return self._action


def _dispatcher(mock_fs, action: _StubAction) -> ActionDispatcher:
    factory = _StubFactory(action)
    return ActionDispatcher(action_factory=factory, file_system_manager=mock_fs)


@pytest.mark.parametrize(
    "action_type,params",
    [
        ("READ", {"resource": "justfile"}),
        (
            "MOVE",
            {"source": "artifacts/shot.png", "destination": "artifacts/final.png"},
        ),
        ("DELETE", {"path": "build"}),
    ],
)
def test_allow_failure_is_stripped_before_adapter(
    mock_fs, action_type: str, params: dict
):
    """
    Given a tolerated READ, MOVE, or DELETE that sets Allow Failure,
    When it is dispatched,
    Then the adapter receives the parameters without the flag, so it never leaks
    into an adapter signature that has no such parameter.
    """
    mock_fs.path_exists.return_value = True
    action = _StubAction({"content": "ok"})
    dispatcher = _dispatcher(mock_fs, action)

    log = dispatcher.dispatch_and_execute(
        ActionData(type=action_type, params={**params, "allow_failure": True})
    )

    assert log.status == ActionStatus.SUCCESS
    assert action.received_params is not None
    assert "allow_failure" not in action.received_params
