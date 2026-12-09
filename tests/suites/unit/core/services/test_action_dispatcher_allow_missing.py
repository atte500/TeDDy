"""Contract tests for the Allow Missing skip path in ActionDispatcher.

An absent target on a READ, MOVE, or DELETE that sets ``allow_missing`` is an
expected outcome: the dispatcher reports SKIPPED naming the missing path and
never reaches an adapter. A URL READ keeps its fetch-failure path, a required
target without the flag still dispatches, and the flag itself is stripped before
the adapter sees the parameters.
"""

from typing import Any, Optional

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
    """Hand-rolled factory double recording whether the adapter was reached."""

    def __init__(self, action: _StubAction) -> None:
        self._action = action
        self.created = False

    def create_action(
        self,
        action_type: str,
        params: Optional[dict] = None,
        session_root: Optional[str] = None,
    ) -> _StubAction:
        self.created = True
        return self._action


def _dispatcher(mock_fs, action: _StubAction):
    factory = _StubFactory(action)
    dispatcher = ActionDispatcher(action_factory=factory, file_system_manager=mock_fs)
    return dispatcher, factory


def test_read_absent_target_skips_before_adapter(mock_fs):
    """
    Given a READ of an absent path that sets Allow Missing,
    When it is dispatched,
    Then it reports SKIPPED naming the missing path and the adapter is never
    reached, because the absence is an expected outcome.
    """
    mock_fs.path_exists.return_value = False
    dispatcher, factory = _dispatcher(mock_fs, _StubAction("content"))

    log = dispatcher.dispatch_and_execute(
        ActionData(type="READ", params={"resource": "justfile", "allow_missing": True})
    )

    assert log.status == ActionStatus.SKIPPED
    assert "justfile" in log.details
    assert factory.created is False


def test_move_absent_source_skips_before_adapter(mock_fs):
    """
    Given a MOVE whose source is absent and that sets Allow Missing,
    When it is dispatched,
    Then it reports SKIPPED naming the missing source and the adapter is never
    reached.
    """
    mock_fs.path_exists.return_value = False
    dispatcher, factory = _dispatcher(mock_fs, _StubAction("moved"))

    log = dispatcher.dispatch_and_execute(
        ActionData(
            type="MOVE",
            params={
                "source": "artifacts/shot.png",
                "destination": "artifacts/final.png",
                "allow_missing": True,
            },
        )
    )

    assert log.status == ActionStatus.SKIPPED
    assert "artifacts/shot.png" in log.details
    assert factory.created is False


def test_delete_absent_target_skips_before_adapter(mock_fs):
    """
    Given a DELETE of an absent path that sets Allow Missing,
    When it is dispatched,
    Then it reports SKIPPED naming the missing path and the adapter is never
    reached.
    """
    mock_fs.path_exists.return_value = False
    dispatcher, factory = _dispatcher(mock_fs, _StubAction("deleted"))

    log = dispatcher.dispatch_and_execute(
        ActionData(type="DELETE", params={"path": "build", "allow_missing": True})
    )

    assert log.status == ActionStatus.SKIPPED
    assert "build" in log.details
    assert factory.created is False


def test_absent_target_without_flag_still_dispatches(mock_fs):
    """
    Given a READ of an absent path that does NOT set Allow Missing,
    When it is dispatched,
    Then it still reaches the adapter, because the flag alone gates the skip.
    """
    mock_fs.path_exists.return_value = False
    dispatcher, factory = _dispatcher(mock_fs, _StubAction("content"))

    log = dispatcher.dispatch_and_execute(
        ActionData(type="READ", params={"resource": "justfile"})
    )

    assert factory.created is True
    assert log.status != ActionStatus.SKIPPED


def test_url_read_with_flag_is_not_skipped(mock_fs):
    """
    Given a READ of a URL that sets Allow Missing,
    When it is dispatched,
    Then it reaches the adapter rather than skipping, because a remote fetch is
    a different fact from an absent local file.
    """
    mock_fs.path_exists.return_value = False
    dispatcher, factory = _dispatcher(mock_fs, _StubAction("fetched"))

    log = dispatcher.dispatch_and_execute(
        ActionData(
            type="READ",
            params={"resource": "https://example.com/missing", "allow_missing": True},
        )
    )

    assert factory.created is True
    assert log.status != ActionStatus.SKIPPED


def test_allow_missing_is_stripped_before_adapter(mock_fs):
    """
    Given a READ of an existing path that sets Allow Missing,
    When it is dispatched,
    Then the adapter receives the parameters without the flag, so it never leaks
    into an adapter call.
    """
    mock_fs.path_exists.return_value = True
    action = _StubAction({"content": "read"})
    dispatcher, factory = _dispatcher(mock_fs, action)

    log = dispatcher.dispatch_and_execute(
        ActionData(type="READ", params={"resource": "justfile", "allow_missing": True})
    )

    assert log.status == ActionStatus.SUCCESS
    assert action.received_params is not None
    assert "allow_missing" not in action.received_params
