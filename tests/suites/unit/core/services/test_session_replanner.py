"""Unit tests for SessionReplanner."""

import pytest

from teddy_executor.core.domain.models import ProjectContext
from teddy_executor.core.domain.models.exceptions import EmptyModelResponseError
from teddy_executor.core.services.session_replanner import SessionReplanner


class DummyFileSystemManager:
    """Test double for file system manager that returns no resources."""

    def path_exists(self, path: str) -> bool:
        return False

    def read_file(self, path: str) -> str:
        return ""


class RecordingPlanningService:
    """Records each generate_plan call and returns an empty plan result."""

    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []

    def generate_plan(
        self, user_message: str | None, turn_dir: str
    ) -> tuple[str, float, ProjectContext]:
        self.calls.append((user_message, turn_dir))
        return (
            "",
            0.0,
            ProjectContext(header="", content="", scoped_paths={}, git_status=""),
        )


class EmptyResponsePlanningService:
    """Fails the replan turn's generation with an empty model response."""

    def __init__(self) -> None:
        self.calls: list[tuple[str | None, str]] = []

    def generate_plan(self, user_message: str | None, turn_dir: str):
        self.calls.append((user_message, turn_dir))
        raise EmptyModelResponseError()


@pytest.fixture
def replanner() -> SessionReplanner:
    return SessionReplanner(
        file_system_manager=DummyFileSystemManager(),
        planning_service=RecordingPlanningService(),
    )


class TestBuildFailureReportIsSession:
    """Tests for the is_session parameter forwarding in build_failure_report."""

    def test_default_is_session_false(self, replanner: SessionReplanner) -> None:
        """When is_session is not provided, it must default to False."""
        report = replanner.build_failure_report(
            errors=["Error 1"],
            title="Test Title",
            rationale="Test rationale",
            failed_resources={},
        )
        assert report.is_session is False

    @pytest.mark.parametrize("is_session", [True, False])
    def test_is_session_forwarded(
        self, replanner: SessionReplanner, is_session: bool
    ) -> None:
        """is_session must be forwarded to the ExecutionReport."""
        report = replanner.build_failure_report(
            errors=["Error 1"],
            title="Test Title",
            rationale="Test rationale",
            failed_resources={},
            is_session=is_session,
        )
        assert report.is_session == is_session


class TestGatherFailedResourcesIsSession:
    """Tests for the is_session parameter in gather_failed_resources."""

    def test_is_session_true_returns_empty(self, replanner: SessionReplanner) -> None:
        """When is_session=True, gather_failed_resources must return {} immediately
        regardless of the errors list, skipping all I/O."""

        # This list simulates errors that have a file_path attribute
        class FakeError:
            def __init__(self, file_path: str) -> None:
                self.file_path = file_path

        errors = [FakeError("/some/path")]
        resources = replanner.gather_failed_resources(errors, is_session=True)
        assert resources == {}

    def test_is_session_false_returns_empty_with_dummy_fs(
        self, replanner: SessionReplanner
    ) -> None:
        """When is_session=False, gather_failed_resources proceeds normally but
        with our DummyFileSystemManager that reports no file exists, the result
        is also {}."""

        class FakeError:
            def __init__(self, file_path: str) -> None:
                self.file_path = file_path

        errors = [FakeError("/nonexistent")]
        resources = replanner.gather_failed_resources(errors, is_session=False)
        assert resources == {}


class TestTriggerReplanTurnDelegation:
    """Pins the replan delegation contract."""

    def test_forwards_no_user_message_and_turn_dir(self) -> None:
        """trigger_replan_turn must ask the planning service for a plan in the
        next turn directory with no separate user message, because the failed
        turn's report and plan already carry the correction context."""
        planning_service = RecordingPlanningService()
        replanner = SessionReplanner(
            file_system_manager=DummyFileSystemManager(),
            planning_service=planning_service,
        )

        replanner.trigger_replan_turn("session/02")

        assert planning_service.calls == [(None, "session/02")]

    def test_nested_empty_response_is_tolerated(self) -> None:
        """A nested empty completion must not crash the session loop: the
        replan turn keeps its empty plan.md and the loop retries planning."""
        planning_service = EmptyResponsePlanningService()
        replanner = SessionReplanner(
            file_system_manager=DummyFileSystemManager(),
            planning_service=planning_service,
        )

        replanner.trigger_replan_turn("session/02")

        assert planning_service.calls == [(None, "session/02")]
