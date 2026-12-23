import pytest

from teddy_executor.core.services.validation_rules.helpers import is_path_in_context


def test_is_path_in_context_empty():
    assert is_path_in_context("path", {}) is False
    assert is_path_in_context("", {"Resources": ["path"]}) is False


def test_is_path_in_context_normalizes_slashes():
    """
    Scenario: Context contains Windows paths (backslashes),
    but plan uses forward slashes (TeDDy standard).
    """
    # Arrange
    context_paths = {"Resources": ["src\\logic.py", "docs\\spec.md"]}

    # Act / Assert
    # 1. Forward slash target finds backslash context
    assert is_path_in_context("src/logic.py", context_paths) is True

    # 2. Backslash target finds backslash context
    assert is_path_in_context("src\\logic.py", context_paths) is True

    # 3. Mixed target finds backslash context
    assert is_path_in_context("/src/logic.py", context_paths) is True


def test_is_path_in_context_respects_scopes():
    # Arrange
    context_paths = {"Session": ["session_file.txt"], "Resources": ["turn_file.txt"]}

    # Act / Assert
    assert (
        is_path_in_context(
            "session_file.txt", context_paths, check_session=True, check_turn=False
        )
        is True
    )
    assert (
        is_path_in_context(
            "session_file.txt", context_paths, check_session=False, check_turn=True
        )
        is False
    )
    assert (
        is_path_in_context(
            "turn_file.txt", context_paths, check_session=True, check_turn=False
        )
        is False
    )
    assert (
        is_path_in_context(
            "turn_file.txt", context_paths, check_session=False, check_turn=True
        )
        is True
    )


@pytest.mark.parametrize(
    "target",
    [
        "[src/logic.py](src/logic.py)",
        "[src/logic.py](src\\logic.py)",
    ],
)
def test_is_path_in_context_extracts_markdown_link_target(target):
    """Scenario: A plan resource written as a Markdown link matches the context.

    Single-sourcing the normalization through the shared helper makes
    ``is_path_in_context`` link-aware: the link TARGET (not the raw
    ``[label](target)`` string) is compared against the normalized context.
    """
    context_paths = {"Resources": ["src/logic.py"]}

    assert is_path_in_context(target, context_paths) is True


ZERO_WIDTH_SPACE = "\u200b"


def test_is_path_in_context_scrubs_invisible_codepoints_in_context_paths():
    """A context path pasted with a zero-width space still matches the resource."""
    context_paths = {"Resources": [f"src/{ZERO_WIDTH_SPACE}logic.py"]}

    assert is_path_in_context("src/logic.py", context_paths) is True


def test_is_path_in_context_scrubs_invisible_codepoints_in_target():
    """A plan resource pasted with a zero-width space still matches the context."""
    context_paths = {"Resources": ["src/logic.py"]}

    assert is_path_in_context(f"src/{ZERO_WIDTH_SPACE}logic.py", context_paths) is True


def test_is_path_in_context_accepts_history_and_resources_scopes():
    """The split manifests add History (session side) and Resources (working set)."""
    context_paths = {"History": ["history.md"], "Resources": ["resource.py"]}

    assert (
        is_path_in_context(
            "history.md", context_paths, check_session=True, check_turn=False
        )
        is True
    )
    assert (
        is_path_in_context(
            "resource.py", context_paths, check_session=True, check_turn=False
        )
        is False
    )
    assert (
        is_path_in_context(
            "resource.py", context_paths, check_session=False, check_turn=True
        )
        is True
    )
    assert (
        is_path_in_context(
            "history.md", context_paths, check_session=False, check_turn=True
        )
        is False
    )
