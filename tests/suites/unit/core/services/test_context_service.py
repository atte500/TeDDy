import pytest

from teddy_executor.core.domain.models import CachedWebContent, ProjectContext
from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound import IWebContentCache
from teddy_executor.core.ports.outbound.llm_client import ILlmClient
from teddy_executor.core.ports.outbound.web_scraper import WebScraper as IWebScraper
from teddy_executor.core.services.context_service import ContextService
from tests.harness.setup.context_scenarios import (
    ContextScenario,
    EXPORT_SCOPES,
    HISTORY_DOCUMENT,
    MIXED_SCOPES,
    OWN_HISTORY_REQUEST,
    RESOURCE_DOCUMENT,
    SESSION_DOCUMENT,
    SESSION_ROOT,
    SPLIT_SCOPES,
    content_for,
    split_context_scenario,
)
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.mocking import register_mock


@pytest.fixture
def service(
    container, mock_fs, mock_tree_gen, mock_inspector, mock_llm_client
) -> IGetContextUseCase:
    """Provides a ContextService instance resolved from the container."""
    # Ensure dependencies are bound to the mocks for the service
    container.register(ILlmClient, instance=mock_llm_client)
    register_mock(container, IWebScraper)
    container.register(IGetContextUseCase, ContextService)
    return container.resolve(IGetContextUseCase)


def test_get_context_orchestrates_and_returns_correct_dto(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: Standardized Output Format (Service Level)
    Tests that get_context calls all its dependencies correctly and assembles
    the ProjectContext DTO with correctly formatted strings.
    """
    # Arrange
    # Simulate existing init.context file
    mock_fs.path_exists.return_value = True

    # Mock data from dependencies
    mock_sys_info = {
        "os_name": "test_os",
        "shell": "/bin/test",
        "cwd": "/test/dir",
        "os_version": "1.0",
        "current_date": "2026-03-26",
        "current_time": "16:50:00",
    }
    mock_git_status = "## main...origin/main\n M file.py\n?? new.txt"
    mock_repo_tree = "dir/\n  file.txt"
    mock_vault_paths = ["file1.txt", "file2.py"]
    mock_file_contents = {"file1.txt": "content1", "file2.py": "print('hello')"}

    mock_inspector.get_environment_info.return_value = mock_sys_info
    mock_inspector.get_git_status.return_value = mock_git_status
    mock_tree_gen.generate_tree.return_value = mock_repo_tree
    mock_fs.get_context_paths.return_value = mock_vault_paths
    mock_fs.read_files_in_vault.return_value = mock_file_contents

    # Act
    result = service.get_context()

    # Assert
    # Check that dependencies were called correctly
    mock_inspector.get_environment_info.assert_called_once()
    mock_inspector.get_git_status.assert_called_once()
    mock_tree_gen.generate_tree.assert_called_once()
    mock_fs.get_context_paths.assert_called_once()
    mock_fs.read_files_in_vault.assert_called_once_with(mock_vault_paths)

    # Check the type of the returned DTO
    assert isinstance(result, ProjectContext)

    # Check header content (now part of the unified markdown)
    assert "# Project Context" in result.header
    assert "## System Information" in result.header
    assert "- **CWD:** /test/dir" in result.header
    assert "- **OS:** test_os" in result.header
    # The header states environment facts only: no row restates the Runtime
    # section, so a search for that heading reaches the real tail section.
    assert "Runtime" not in result.header
    # No empty row or dangling separator survives the removal.
    assert result.header.splitlines()[-1] == "- **Shell:** /bin/test"
    # Volatile values live in the trailing Runtime section, not the header.
    assert "- **Current Date:** 2026-03-26" in result.content
    assert "- **Current Time:** 16:50:00" in result.content
    # Default (no current_turn passed) should show "N/A"
    assert "- **Current Turn:** N/A" in result.content
    # No session root is in scope, so no session-mode section renders.
    assert "## Session Resources" not in result.content

    # Check the fenced porcelain git status section
    assert result.git_status == mock_git_status
    assert "## Git Status" in result.content
    assert f"```\n{mock_git_status}\n```" in result.content

    # Check main content sections
    assert "## Project Structure" in result.content
    assert mock_repo_tree in result.content
    assert "## Resource Contents" in result.content

    # Check resource formatting
    assert "[file1.txt](/file1.txt)" in result.content
    assert "```text\ncontent1\n```" in result.content
    assert "[file2.py](/file2.py)" in result.content
    assert "```python\nprint('hello')\n```" in result.content


def test_get_context_distinguishes_between_manifests_and_targets(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Tests that ContextService resolves .context files as manifests but treats
    other files (like .py or .md) as direct targets.
    """
    # Arrange
    files = ["session.context", "README.md"]
    mock_fs.resolve_paths_from_files.return_value = ["file_a.py"]
    mock_file_contents = {"file_a.py": "content_a", "README.md": "content_readme"}

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.read_files_in_vault.return_value = mock_file_contents

    # Act
    service.get_context(context_files={"Default": files})

    # Assert
    # session.context should be resolved once
    mock_fs.resolve_paths_from_files.assert_called_once_with(["session.context"])
    # README.md should be treated as target directly. Resulting set: {file_a.py, README.md}
    # The roster reads alphabetically, so manifest declaration order never reaches it.
    mock_fs.read_files_in_vault.assert_called_once_with(["README.md", "file_a.py"])


def test_get_context_uses_dynamic_fences_for_safe_encapsulation(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """Tests that Resource Contents are wrapped in dynamic fences to prevent collisions."""
    # Arrange
    content_with_backticks = "```python\nprint('hi')\n```"
    mock_fs.get_context_paths.return_value = ["tricky.md"]
    mock_fs.read_files_in_vault.return_value = {"tricky.md": content_with_backticks}
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""

    # Act
    result = service.get_context()

    # Assert
    # Should use 4 backticks because the balanced content has a 3-backtick fence
    assert "````markdown\n```python\nprint('hi')\n```\n````" in result.content


def test_get_context_renders_fenced_clean_porcelain_header(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """Tests that a clean repository renders the branch header inside a fenced block."""
    # Arrange
    mock_git_status = "## main...origin/main"
    mock_inspector.get_git_status.return_value = mock_git_status
    mock_inspector.get_environment_info.return_value = {}
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.get_context_paths.return_value = []

    # Act
    result = service.get_context()

    # Assert
    assert "## Git Status" in result.content
    assert "```\n## main...origin/main\n```" in result.content


def test_get_context_populates_context_items_with_metadata(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
):
    """
    Tests that get_context populates the 'items' list with ContextItem DTOs
    containing token counts and git status.
    """
    # Arrange
    mock_file_contents = {
        "src/core.py": "def main(): pass",
        "README.md": "# TeDDy",
        "new_file.txt": "hello",
    }
    # Mock Git Status: core.py is modified, README is unmodified, new_file is untracked
    mock_git_status = "## main...origin/main\n M src/core.py\n?? new_file.txt"

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = mock_git_status
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = mock_file_contents

    # Mock token counting
    def mock_token_counter(text, model=None):
        return len(text.split()) * 10  # Dummy token logic

    mock_llm_client.get_text_token_count.side_effect = mock_token_counter

    # Act
    result = service.get_context(
        context_files={"Resources": ["src/core.py", "README.md", "new_file.txt"]}
    )

    # Assert
    items = {item.path: item for item in result.items}
    assert items["src/core.py"].git_status == "M"
    assert items["new_file.txt"].git_status == "U"
    assert items["README.md"].git_status == ""
    assert items["src/core.py"].token_count == 30
    assert items["README.md"].token_count == 20
    assert items["new_file.txt"].token_count == 10


def test_get_context_handles_multiple_urls_with_parallel_fetch(  # noqa: PLR0913
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
    container,
):
    """
    Regression: URL fetching must handle multiple URLs correctly,
    caching successful fetches and marking failed ones as None.
    The production parallelization does not change this behaviour.
    """
    # Arrange
    from teddy_executor.core.ports.outbound.web_scraper import WebScraper as IWebScraper

    urls = [
        "https://example.com/success",
        "https://example.com/fail",
        "https://example.com/another",
    ]
    mock_web_scraper = container.resolve(IWebScraper)

    def mock_fetch_outcome(url: str, **kwargs) -> CachedWebContent:
        if "fail" in url:
            raise ConnectionError("Network error")
        return CachedWebContent.of_body(f"Content for {url}")

    mock_web_scraper.fetch_outcome.side_effect = mock_fetch_outcome

    mock_fs.get_context_paths.return_value = urls
    mock_fs.read_files_in_vault.return_value = {}
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""
    mock_tree_gen.generate_tree.return_value = ""
    mock_llm_client.get_text_token_count.return_value = 0

    # Act
    result = service.get_context()

    # Assert
    # All three URLs should appear in Resource Contents
    assert "https://example.com/success" in result.content
    assert "https://example.com/fail" in result.content
    assert "https://example.com/another" in result.content

    # Successful URL should show its content
    assert "Content for https://example.com/success" in result.content

    # A URL whose fetch failed states the reason rather than a missing file
    assert "--- FETCH FAILED: Network error ---" in result.content
    assert "--- FILE NOT FOUND ---" not in result.content

    # Another successful URL
    assert "Content for https://example.com/another" in result.content

    # Verify web_scraper was called for each URL exactly once
    assert mock_web_scraper.fetch_outcome.call_count == 3


def test_a_cached_failure_renders_the_recorded_reason(
    container,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
):
    """A URL whose fetch already failed states why, not that a file is missing.

    The session cache holds the outcome, so assembly renders the reason that was
    recorded. The missing-file marker would read as a mistyped local path and
    hide the rejected request, which is the one fact the operator needs.
    """
    url = "https://www.modulos.ai/mcp/"
    session_root = ".teddy/sessions/20260521_134944-fetch-failure"
    reason = "405 Client Error: Method Not Allowed"
    container.register(ILlmClient, instance=mock_llm_client)
    register_mock(container, IWebScraper)
    container.register(
        IWebContentCache,
        instance=FakeWebContentCache(
            entries={url: CachedWebContent.of_failure(reason)}
        ),
    )
    container.register(IGetContextUseCase, ContextService)

    mock_fs.get_context_paths.return_value = [url]
    mock_fs.read_files_in_vault.return_value = {}
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""
    mock_tree_gen.generate_tree.return_value = ""

    result = container.resolve(IGetContextUseCase).get_context(
        include_tokens=False, session_root=session_root
    )

    assert f"--- FETCH FAILED: {reason} ---" in result.content
    assert "--- FILE NOT FOUND ---" not in result.content


def test_get_context_with_urls_does_not_break_on_empty_url_list(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
):
    """
    Edge case: an empty list of URLs should not cause any exception.
    """
    # Arrange
    mock_fs.get_context_paths.return_value = []
    mock_fs.read_files_in_vault.return_value = {}
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""
    mock_tree_gen.generate_tree.return_value = ""
    mock_llm_client.get_text_token_count.return_value = 0

    # Act (should not raise)
    result = service.get_context()

    # Assert
    assert result is not None
    # No Resource Contents section (no files)
    assert "## Resource Contents" not in result.content


def test_get_context_with_long_content_file_does_not_crash(
    service: IGetContextUseCase,
    mock_fs,
    mock_llm_client,
    mock_inspector,
    mock_tree_gen,
):
    """
    REGRESSION: Ensure that passing a file with long content (e.g. a spec)
    via the context mapping does not trigger manifest resolution which would
    treat lines of content as file paths.
    """
    # Arrange
    long_content = "This is a very long line of text " * 100
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.read_files_in_vault.return_value = {"long_spec.md": long_content}
    mock_llm_client.get_text_token_count.return_value = 50

    # Act (Should not call resolve_paths_from_files, avoiding crash on real FS)
    result = service.get_context(context_files={"Spec": ["long_spec.md"]})

    # Assert
    assert len(result.items) == 1
    assert result.items[0].path == "long_spec.md"
    assert result.items[0].token_count == 50
    mock_fs.resolve_paths_from_files.assert_not_called()


def test_get_context_separates_and_formats_session_history(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario 1: Formatting chronological session history for the context payload.
    Verifies that ContextService partitions session history files from workspace files,
    excluding session files from '## Resource Contents' and formatting them in
    '## Session History' at the end, sorted chronologically. Unrecognized session
    files (like meta.yaml) are completely omitted. If no session files exist,
    the section is omitted entirely.
    """
    # Arrange
    session_prefix = ".teddy/sessions/20260521_134944-test-session"
    mock_file_contents = {
        f"{session_prefix}/initial_request.md": "Implement user login",
        f"{session_prefix}/01/meta.yaml": "some_meta: data",  # unrecognized
        f"{session_prefix}/01/plan.md": "Plan for step 1",
        f"{session_prefix}/01/report.md": "Report for step 1",
        "src/main.py": "print('hello')",  # standard workspace file
    }

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""  # clean repository
    mock_tree_gen.generate_tree.return_value = "src/main.py"
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = mock_file_contents

    # Act
    # The session root is what makes these paths our own history; without it
    # they are plain resources, which the export case pins.
    result = service.get_context(
        context_files={
            "Session": [
                f"{session_prefix}/initial_request.md",
                f"{session_prefix}/01/meta.yaml",
            ],
            "History": [
                f"{session_prefix}/01/plan.md",
                f"{session_prefix}/01/report.md",
            ],
            "Resources": ["src/main.py"],
        },
        session_root=session_prefix,
    )

    # Assert
    # 1. Standard workspace file MUST be in '## Resource Contents'
    assert "## Resource Contents" in result.content
    assert "### [src/main.py]" in result.content
    assert "print('hello')" in result.content

    # 2. Session files MUST be in '## Session History' (prepended now)
    assert "## Session History" in result.content
    # Split: Session History comes before Resource Contents
    session_history_block = result.content.split("## Session History")[1].split(
        "## Resource Contents"
    )[0]
    assert "initial_request.md" not in session_history_block
    assert "plan.md" not in session_history_block
    assert "report.md" not in session_history_block
    assert (
        "meta.yaml" not in result.content
    )  # Unrecognized session file completely omitted

    # 3. '## Session History' appears before '## Resource Contents' (reordered)
    assert result.content.index("## Session History") < result.content.index(
        "## Resource Contents"
    )

    # 4. Correct order with formatted headers and no raw directory paths
    history_block = result.content.split("## Session History")[1].split(
        "## Resource Contents"
    )[0]
    assert "### Initial Request" in history_block
    assert "Implement user login" in history_block
    assert "### Turn 1: Plan" in history_block
    assert "Plan for step 1" in history_block
    assert "### Turn 1: Report" in history_block
    assert "Report for step 1" in history_block

    # Assert correct ordering
    idx_req = history_block.index("### Initial Request")
    idx_plan = history_block.index("### Turn 1: Plan")
    idx_report = history_block.index("### Turn 1: Report")
    assert idx_req < idx_plan < idx_report

    # Ensure no raw directory paths exist under Session History
    assert ".teddy/sessions/" not in history_block


def test_get_context_renders_foreign_session_read_as_resource_content(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: A file read from another session is a resource, not our history.

    Only paths under the rendering session's root belong under
    '## Session History'; a foreign session path read into the turn renders
    under '## Resource Contents', and so does a workspace path that merely
    contains a `sessions/` directory. Neither is labelled as our own turn.
    """
    own_root = ".teddy/sessions/20260521_100000-my-session"
    foreign_root = ".teddy/sessions/20260521_120000-other-session"
    own_plan = f"{own_root}/01/plan.md"
    own_report = f"{own_root}/01/report.md"
    foreign_report = f"{foreign_root}/03/report.md"

    mock_file_contents = {
        own_plan: "OWN_PLAN_CONTENT",
        own_report: "OWN_REPORT_CONTENT",
        foreign_report: "FOREIGN_REPORT_CONTENT",
        "src/sessions/handler.py": "HANDLER_CONTENT",
        "src/main.py": "print('hello')",
    }

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""
    mock_tree_gen.generate_tree.return_value = "src/main.py"
    mock_fs.is_dir.return_value = False
    mock_fs.read_files_in_vault.return_value = mock_file_contents

    # Act
    result = service.get_context(
        context_files={
            "Session": [own_plan],
            "History": [own_report],
            "Resources": [
                foreign_report,
                "src/sessions/handler.py",
                "src/main.py",
            ],
        },
        session_root=own_root,
    )

    # Assert
    content = result.content
    assert content.index("## Session History") < content.index("## Resource Contents")
    history_block = content.split("## Session History")[1].split(
        "## Resource Contents"
    )[0]
    resource_block = content.split("## Resource Contents")[1]

    assert "OWN_PLAN_CONTENT" in history_block
    assert "OWN_REPORT_CONTENT" in history_block
    assert "FOREIGN_REPORT_CONTENT" not in history_block
    assert "### Turn 3: Report" not in history_block

    assert "OWN_PLAN_CONTENT" not in resource_block
    assert "OWN_REPORT_CONTENT" not in resource_block
    assert "FOREIGN_REPORT_CONTENT" in resource_block
    # A workspace path that merely sits under a `sessions/` directory is a
    # resource too: under the old shape-only split it vanished from both
    # sections, which is the sibling defect the root gate hardens.
    assert "HANDLER_CONTENT" in resource_block
    assert "HANDLER_CONTENT" not in history_block
    assert "### [src/main.py]" in resource_block

    assert result.session_root == own_root


def test_export_payload_renders_every_path_under_resource_contents(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: Session-Agnostic Export

    Without a session root there is no history to append to, so the paths the
    session payload partitions render as plain resources: a `.teddy/sessions/`
    path supplied to `teddy context` is never labelled a turn.
    """
    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, EXPORT_SCOPES
    )

    content = result.content
    assert result.session_root is None
    assert "## Session Resources" not in content
    assert "## Session History" not in content

    resource_contents = content.split("## Resource Contents")[1].split("## Runtime")[0]
    assert f"### [{OWN_HISTORY_REQUEST}]" in resource_contents
    assert f"### [{SESSION_DOCUMENT}]" in resource_contents
    assert f"### [{RESOURCE_DOCUMENT}]" in resource_contents
    assert "### Turn" not in content


def test_get_context_omits_session_history_if_none_present(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Verifies that '## Session History' is omitted entirely if there are no session files in the context.
    """
    # Arrange
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.read_files_in_vault.return_value = {"src/main.py": "print('hello')"}

    # Act
    result = service.get_context(context_files={"Resources": ["src/main.py"]})

    # Assert
    assert "## Resource Contents" in result.content
    assert "## Session History" not in result.content


def test_get_context_deduplicates_overlapping_paths_prioritizing_session_scope(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
):
    """
    Scenario: Context Deduplication
    Tests that when a path appears in both 'Session' and 'Resources' scopes,
    only one ContextItem is returned, and it prefers the 'Session' scope.
    """
    # Arrange
    overlapping_path = "shared_file.txt"
    mock_file_contents = {overlapping_path: "content"}

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = mock_file_contents
    mock_llm_client.get_text_token_count.return_value = 10

    # Act
    # overlapping_path is in BOTH scopes
    result = service.get_context(
        context_files={
            "Session": [overlapping_path],
            "Resources": [overlapping_path],
        }
    )

    # Assert
    # 1. Total items should be 1 (deduplicated)
    assert len(result.items) == 1

    # 2. Scope should be "Session" (priority)
    assert result.items[0].path == overlapping_path
    assert result.items[0].scope == "Session"


def test_get_context_fetches_remote_url_content_via_web_scraper(
    service: IGetContextUseCase,
    container,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: Remote URL Context Gathering
    Tests that get_context identifies URLs in the path list and uses IWebScraper
    to fetch their content, merging it with local file contents.
    """
    # Arrange
    url = "https://example.com/spec.md"
    local_file = "README.md"
    scraped_content = "# Scraped Content"
    local_content = "# Local Content"

    mock_scraper = container.resolve(IWebScraper)
    mock_scraper.fetch_outcome.return_value = CachedWebContent.of_body(scraped_content)

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = {local_file: local_content}

    # Act
    result = service.get_context(context_files={"Default": [url, local_file]})

    # Assert
    # 1. Scraper should be called for the URL
    mock_scraper.fetch_outcome.assert_called_once_with(url)

    # 2. Results should contain both contents
    assert scraped_content in result.content
    assert local_content in result.content
    assert f"### [{url}]" in result.content
    assert f"### [{local_file}]" in result.content


def test_get_context_with_current_turn_parameter(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: Current Turn in Runtime
    Tests that passing current_turn to get_context() results in the trailing
    Runtime section containing the correct turn number.
    """
    # Arrange
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.get_context_paths.return_value = []

    # Act
    result = service.get_context(current_turn="01")

    # Assert
    assert "- **Current Turn:** 01" in result.content


def test_get_context_computes_content_tokens(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
):
    """
    Scenario: Content Token Computation
    Tests that get_context() computes content_tokens from the assembled content
    string and stores it on the ProjectContext DTO.
    """
    # Arrange
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.get_context_paths.return_value = []

    # Mock token counting to return a known value
    mock_llm_client.get_text_token_count.return_value = 42

    # Act
    result = service.get_context()

    # Assert
    # content_tokens should be the token count of the assembled content string
    assert result.content_tokens == 42
    mock_llm_client.get_text_token_count.assert_called_once_with(result.content)


def test_get_context_content_tokens_zero_when_include_tokens_false(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_llm_client,
):
    """
    Scenario: Content Token Computation Disabled
    Tests that content_tokens is 0 when include_tokens=False.
    """
    # Arrange
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.get_context_paths.return_value = []

    # Act
    result = service.get_context(include_tokens=False)

    # Assert
    assert result.content_tokens == 0
    mock_llm_client.get_text_token_count.assert_not_called()


def test_get_context_bounds_degenerate_session_history_fence(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: Bounded Session History

    A session-history file containing an unclosed giant backtick run must be
    bounded: the dangling opening fence is stripped before the wrapper fence is
    derived, so the section cannot amplify.
    """
    # Arrange
    session_path = ".teddy/sessions/20260521_134944-test-session/01/plan.md"
    degenerate_content = "Plan content\n" + "`" * 10_000
    mock_file_contents = {session_path: degenerate_content}

    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = ""
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = mock_file_contents

    # Act
    result = service.get_context(
        context_files={"History": [session_path]},
        session_root=".teddy/sessions/20260521_134944-test-session",
    )

    # Assert
    assert "## Session History" in result.content
    assert "### Turn 1: Plan" in result.content
    # The dangling opening fence is stripped before the wrapper fence is derived,
    # so the section stays bounded instead of amplifying to a 10k-backtick fence.
    assert "```markdown\nPlan content\n```" in result.content
    assert "`" * 100 not in result.content


def test_get_context_bounds_degenerate_workspace_fence(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """
    Scenario: Bounded Workspace Contents

    A workspace file containing an unclosed giant backtick run must be bounded:
    the dangling opening fence is stripped before the wrapper fence is derived,
    so the section cannot amplify.
    """
    # Arrange
    degenerate_content = "Code content\n" + "`" * 10_000
    mock_fs.get_context_paths.return_value = ["degenerate.py"]
    mock_fs.read_files_in_vault.return_value = {"degenerate.py": degenerate_content}
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""

    # Act
    result = service.get_context()

    # Assert
    assert "## Resource Contents" in result.content
    assert "```python\nCode content\n```" in result.content
    # The dangling opening fence is stripped before the wrapper fence is derived,
    # so the section stays bounded instead of amplifying to a 10k-backtick fence.
    assert "`" * 100 not in result.content


def test_get_context_renders_the_tree_limit_subtitle(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """The section states both limits once between the heading and the fence."""
    # Arrange
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = "docs\nsrc"
    mock_fs.get_context_paths.return_value = []

    expected_subtitle = (
        f"*Tree capped at depth {mock_tree_gen.max_depth} "
        f"and {mock_tree_gen.max_children} entries per subdirectory: "
        "truncated directories show entry counts only.*"
    )

    # Act
    result = service.get_context()

    # Assert
    heading_index = result.content.index("## Project Structure")
    subtitle_index = result.content.index(expected_subtitle)
    fence_index = result.content.index("```")
    assert heading_index < subtitle_index < fence_index, result.content


def _render_session_payload(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    scenario,
) -> ProjectContext:
    """Render one canonical scenario through the real ContextService."""
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.read_files_in_vault.return_value = scenario.file_contents
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.is_dir.return_value = False
    return service.get_context(**scenario.get_context_kwargs())


def _render_empty_workspace(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    **kwargs,
) -> ProjectContext:
    """Render an empty workspace so only the seam keywords under test vary."""
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.get_context_paths.return_value = []
    mock_fs.read_files_in_vault.return_value = {}
    return service.get_context(include_tokens=False, **kwargs)


def test_the_model_row_reads_the_effective_model_used_for_token_counting(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """The panel names the same model the turn counted its tokens against."""
    result = _render_empty_workspace(
        service,
        mock_fs,
        mock_tree_gen,
        mock_inspector,
        model="openrouter/deepseek/deepseek-flash-latest",
    )

    assert result.model_name == "openrouter/deepseek/deepseek-flash-latest"


@pytest.mark.parametrize("unresolved_model", [None, "", "   "])
def test_an_unresolved_model_renders_as_unknown(
    service, mock_fs, mock_tree_gen, mock_inspector, unresolved_model
):
    """An empty cell would read as a missing row, so a blank model never passes through."""
    result = _render_empty_workspace(
        service,
        mock_fs,
        mock_tree_gen,
        mock_inspector,
        model=unresolved_model,
    )

    assert result.model_name == "Unknown"


def test_an_unrecorded_session_cost_stays_unrecorded(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """None means "no figure", never a fabricated zero, so the panel can read $???."""
    result = _render_empty_workspace(service, mock_fs, mock_tree_gen, mock_inspector)

    assert result.session_cost is None


def test_a_resolved_session_cost_reaches_the_context(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """The panel's cost row must be the figure the producers resolved."""
    result = _render_empty_workspace(
        service,
        mock_fs,
        mock_tree_gen,
        mock_inspector,
        session_cost=0.42,
    )

    assert result.session_cost == 0.42


def test_session_payload_partitions_session_history_and_resource_contents(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """Session-scoped non-history files hoist; the working set stays in Resource Contents."""
    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, MIXED_SCOPES
    )

    content = result.content
    assert content.index("## Session Resources") < content.index("## Session History")
    assert content.index("## Session History") < content.index("## Resource Contents")

    session_resources = content.split("## Session Resources")[1].split(
        "## Session History"
    )[0]
    session_history = content.split("## Session History")[1].split(
        "## Resource Contents"
    )[0]
    resource_contents = content.split("## Resource Contents")[1]

    assert SESSION_DOCUMENT in session_resources
    assert RESOURCE_DOCUMENT not in session_resources
    assert OWN_HISTORY_REQUEST not in session_resources

    assert "### Initial Request" in session_history
    assert SESSION_DOCUMENT not in session_history
    assert RESOURCE_DOCUMENT not in session_history

    assert RESOURCE_DOCUMENT in resource_contents
    assert SESSION_DOCUMENT not in resource_contents
    assert OWN_HISTORY_REQUEST not in resource_contents


def test_a_path_listed_in_both_scopes_renders_only_under_session_resources(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """Session-over-resources precedence keeps the payload from duplicating content."""
    scenario = split_context_scenario(
        session=[SESSION_DOCUMENT], resources=[SESSION_DOCUMENT]
    )

    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, scenario
    )

    content = result.content
    assert "## Resource Contents" not in content
    session_resources = content.split("## Session Resources")[1].split("## Runtime")[0]
    assert session_resources.count(f"### [{SESSION_DOCUMENT}]") == 1


def test_session_resources_heading_is_not_followed_by_a_horizontal_rule(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """The first file follows the heading directly; no leading ``---`` separator."""
    scenario = split_context_scenario(session=[SESSION_DOCUMENT])
    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, scenario
    )

    after_heading = result.content.split("## Session Resources", 1)[1]
    assert after_heading.startswith("\n### [")


@pytest.mark.parametrize(
    "scenario",
    [
        split_context_scenario(session=[OWN_HISTORY_REQUEST]),
        split_context_scenario(resources=[RESOURCE_DOCUMENT]),
    ],
    ids=["session-context-only-history", "no-session-resources"],
)
def test_session_resources_section_is_omitted_when_nothing_qualifies(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    scenario,
):
    """An empty Session Resources heading is indistinguishable from omission."""
    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, scenario
    )

    assert "## Session Resources" not in result.content
    assert "## Runtime" in result.content


def test_split_scopes_partition_into_session_resources_history_and_resources(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """Session hoists, History renders chronologically, and Resources stay in the working set."""
    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, SPLIT_SCOPES
    )

    content = result.content
    assert content.index("## Session Resources") < content.index("## Session History")
    assert content.index("## Session History") < content.index("## Resource Contents")

    session_resources = content.split("## Session Resources")[1].split(
        "## Session History"
    )[0]
    session_history = content.split("## Session History")[1].split(
        "## Resource Contents"
    )[0]
    resource_contents = content.split("## Resource Contents")[1]

    assert SESSION_DOCUMENT in session_resources
    assert RESOURCE_DOCUMENT not in session_resources

    assert "### Turn 1: Plan" in session_history
    assert HISTORY_DOCUMENT not in session_resources
    assert HISTORY_DOCUMENT not in resource_contents

    assert RESOURCE_DOCUMENT in resource_contents
    assert SESSION_DOCUMENT not in resource_contents


@pytest.mark.parametrize(
    ("context_files", "expected_scope"),
    [
        (
            {"Resources": [RESOURCE_DOCUMENT], "History": [RESOURCE_DOCUMENT]},
            "History",
        ),
        (
            {"Resources": [RESOURCE_DOCUMENT], "Session": [RESOURCE_DOCUMENT]},
            "Session",
        ),
        (
            {"History": [HISTORY_DOCUMENT], "Session": [HISTORY_DOCUMENT]},
            "Session",
        ),
    ],
    ids=[
        "history-beats-resources",
        "session-beats-resources",
        "session-beats-history",
    ],
)
def test_split_scope_deduplication_keeps_the_highest_ranked_scope(  # noqa: PLR0913 - four fixtures plus two parametrized values
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    context_files,
    expected_scope,
):
    """A path in two scopes renders once under its highest-ranked scope."""
    scenario = ContextScenario(
        context_files=context_files,
        file_contents={
            path: content_for(path)
            for paths in context_files.values()
            for path in paths
        },
        session_root=SESSION_ROOT,
    )

    result = _render_session_payload(
        service, mock_fs, mock_tree_gen, mock_inspector, scenario
    )

    assert len(result.items) == 1
    assert result.items[0].scope == expected_scope


def test_runtime_rows_render_under_the_final_runtime_section(
    service: IGetContextUseCase,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
):
    """The three volatile rows close the payload; the header states no pointer."""
    mock_inspector.get_environment_info.return_value = {
        "current_date": "2026-03-26",
        "current_time": "16:50:00",
        "cwd": "/test/dir",
        "os_name": "test_os",
        "os_version": "1.0",
        "shell": "/bin/zsh",
    }
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.get_context_paths.return_value = []

    result = service.get_context(current_turn="02")

    assert "- **Current Date:** 2026-03-26" not in result.header
    assert "- **Current Time:** 16:50:00" not in result.header
    assert "- **Current Turn:** 02" not in result.header
    assert "Runtime" not in result.header

    runtime_start = result.content.index("## Runtime")
    assert runtime_start > result.content.index("## Project Structure")
    runtime = result.content[runtime_start:]
    assert "- **Current Date:** 2026-03-26" in runtime
    assert "- **Current Time:** 16:50:00" in runtime
    assert "- **Current Turn:** 02" in runtime
