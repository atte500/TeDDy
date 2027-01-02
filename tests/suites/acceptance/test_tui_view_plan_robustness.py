import pytest

from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.setup.mocking import spec_mock
from teddy_executor.adapters.inbound.textual_plan_reviewer import ReviewerApp
from teddy_executor.adapters.outbound.console_tooling import ConsoleToolingHelper
from teddy_executor.core.ports.outbound import ISystemEnvironment
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.services.action_dispatcher import ActionDispatcher
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser


@pytest.mark.anyio
async def test_view_plan_works_with_no_path_but_in_memory_content(env):
    """
    Scenario: Pressing 'v' should work even if the plan has no plan_path,
    as long as the content is known.
    """
    # 1. Arrange: Create plan content and a temp file path
    builder = MarkdownPlanBuilder("Robust View Test")
    plan_content = builder.add_execute("ls", description="Test").build()
    temp_file_path = env.workspace / "temp_plan.md"

    # 2. Parse without a path (simulating --plan-content)
    parser = MarkdownPlanParser()
    plan = parser.parse(plan_content)
    assert plan.plan_path is None
    assert plan.raw_content == plan_content

    # 3. Setup App with harness spec-bound doubles
    mock_env = env.get_service(ISystemEnvironment)
    mock_fs = env.get_service(IFileSystemManager)
    mock_tooling = spec_mock(ConsoleToolingHelper)

    mock_tooling.find_editor.return_value = ["teddy-nonexistent-editor"]
    mock_tooling.get_diff_viewer_command.return_value = None
    # Make the mocked env return a real path for the temp file
    mock_env.create_temp_file.return_value = str(temp_file_path)

    app = ReviewerApp(
        plan=plan,
        system_env=mock_env,
        file_system=mock_fs,
        console_tooling=mock_tooling,
        action_dispatcher=spec_mock(ActionDispatcher),
    )

    # 4. Act: Trigger 'view_plan'. The GUI editor command names no installed
    # binary, so its spawn is tolerated and the temp file stays in place.
    async with app.run_test() as pilot:
        await pilot.pause()
        # Trigger via keypress
        await pilot.press("v")
        # Wait for the view_plan worker to complete
        await pilot.pause()
        await app.workers.wait_for_complete()

    # 5. Assert: Editor was launched and temp file was handled correctly
    mock_env.create_temp_file.assert_called_once_with(suffix=".md")

    # The application code writes to the path provided by the mock
    assert temp_file_path.read_text(encoding="utf-8") == plan_content, (
        "The temp file should contain the plan content"
    )

    # A GUI editor reads the temp file asynchronously after spawn, so the fresh
    # file must outlive the handover: it is tracked for deferred cleanup on the
    # app's submit/cancel exit instead of being deleted before the editor opens
    # it (which would show an empty buffer).
    assert str(temp_file_path) in app._log_preview_files
    mock_env.delete_file.assert_not_called()
