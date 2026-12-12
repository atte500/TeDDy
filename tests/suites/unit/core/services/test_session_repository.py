import pytest
from unittest.mock import create_autospec
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.services.session_repository import SessionRepository


def test_resolve_session_from_path_returns_full_folder_name():
    # Setup
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    repo = SessionRepository(mock_fs)

    # Path inside a prefixed session folder
    path = ".teddy/sessions/20260417_120000-feature/01/plan.md"

    # Act
    session_name = repo.resolve_session_from_path(path)

    # Assert
    assert session_name == "20260417_120000-feature"


def test_get_latest_session_name_returns_full_folder_name():
    # Setup
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    mock_fs.path_exists.return_value = True
    mock_fs.list_directory.return_value = [
        "20260417_120000-feat-a",
        "20260417_120001-feat-b",
    ]
    mock_fs.get_mtime.side_effect = [100, 200]

    repo = SessionRepository(mock_fs)

    # Act
    session_name = repo.get_latest_session_name()

    # Assert
    assert session_name == "20260417_120001-feat-b"


def test_read_context_file_filters_comments_and_strips_whitespace():
    # Setup
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    repo = SessionRepository(mock_fs)

    content = (
        "file1.py\n"
        "  file2.py  \n"
        "# commented/path.py\n"
        "   # another/comment.py\n"
        "\n"
        "valid/path.txt"
    )
    mock_fs.path_exists.return_value = True
    mock_fs.read_file.return_value = content

    # Act
    paths = repo.read_context_file("any.context")

    # Assert
    assert "file1.py" in paths
    assert "file2.py" in paths
    assert "valid/path.txt" in paths
    assert "# commented/path.py" not in paths
    assert "commented/path.py" not in paths
    assert "# another/comment.py" not in paths
    assert "" not in paths
    assert paths == {"file1.py", "file2.py", "valid/path.txt"}


def test_get_latest_turn_returns_numerically_latest_turn():
    # Arrange: a session whose turns run from 01 through 100 (crosses the
    # two-digit boundary that breaks lexicographic ordering).
    file_system_manager = create_autospec(IFileSystemManager, instance=True)
    file_system_manager.list_directory.return_value = [
        f"{turn:02d}" for turn in range(1, 101)
    ]
    repository = SessionRepository(file_system_manager)

    # Act
    latest_turn = repository.get_latest_turn("feat-x")

    # Assert: the numerically-latest turn (100), not the lexicographic "99".
    assert latest_turn == ".teddy/sessions/feat-x/100"


def test_resolve_session_from_slug_matches_stripped_prefix():
    # Setup
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    mock_fs.path_exists.return_value = True
    mock_fs.list_directory.return_value = ["20260124_153000-add-user-auth"]
    mock_fs.get_mtime.return_value = 100.0
    repo = SessionRepository(mock_fs)

    # Act
    session_name = repo.resolve_session_from_slug("add-user-auth")

    # Assert
    assert session_name == "20260124_153000-add-user-auth"


def test_resolve_session_from_slug_is_case_insensitive():
    # Setup
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    mock_fs.path_exists.return_value = True
    mock_fs.list_directory.return_value = ["20260124_153000-add-user-auth"]
    mock_fs.get_mtime.return_value = 100.0
    repo = SessionRepository(mock_fs)

    # Act
    session_name = repo.resolve_session_from_slug("Add-User-Auth")

    # Assert
    assert session_name == "20260124_153000-add-user-auth"


def test_resolve_session_from_slug_latest_wins_on_ambiguity():
    # Setup: two sessions whose stripped slugs are identical; the second is newer.
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    mock_fs.path_exists.return_value = True
    mock_fs.list_directory.return_value = [
        "20260124_153000-add-user-auth",
        "20260125_090000-add-user-auth",
    ]
    mock_fs.get_mtime.side_effect = [100.0, 200.0]
    repo = SessionRepository(mock_fs)

    # Act
    session_name = repo.resolve_session_from_slug("add-user-auth")

    # Assert: the newer mtime wins.
    assert session_name == "20260125_090000-add-user-auth"


def test_resolve_session_from_slug_raises_when_no_match():
    # Setup: a session exists, but no folder strips to the queried slug.
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    mock_fs.path_exists.return_value = True
    mock_fs.list_directory.return_value = ["20260124_153000-some-other-slug"]
    repo = SessionRepository(mock_fs)

    # Act / Assert
    with pytest.raises(ValueError, match="No session found with slug: missing-slug"):
        repo.resolve_session_from_slug("missing-slug")


def test_resolve_session_from_slug_raises_when_no_sessions():
    # Setup: the sessions root does not exist.
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    mock_fs.path_exists.return_value = False
    repo = SessionRepository(mock_fs)

    # Act / Assert
    with pytest.raises(ValueError, match="No sessions found."):
        repo.resolve_session_from_slug("add-user-auth")


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/page",
        "https://example.com/page?x=1#frag",
    ],
)
def test_is_valid_path_accepts_a_url(url):
    """A URL is a fetchable resource, not a malformed path, so it passes the gate.

    The colon in a scheme would otherwise read as a metadata separator; the
    http/https exemption keeps a remote READ's resource admissible to context.
    """
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    repo = SessionRepository(mock_fs)

    assert repo.is_valid_path(url) is True


def test_is_valid_path_rejects_a_local_path_with_a_colon():
    """A local path carrying a colon is not a URL, so it stays rejected."""
    mock_fs = create_autospec(IFileSystemManager, instance=True)
    repo = SessionRepository(mock_fs)

    assert repo.is_valid_path("docs/note: draft.md") is False
