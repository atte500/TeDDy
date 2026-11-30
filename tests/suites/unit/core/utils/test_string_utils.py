from teddy_executor.core.utils.string import (
    canonical_agent_name,
    slugify,
    truncate_lines,
    get_truncation_hint,
)


def test_truncate_lines_tail_preserves_last_lines():
    """It should preserve the last N lines and add a hint."""
    content = "line1\nline2\nline3\nline4\nline5"
    hint = "[Truncated]"

    # Act
    result = truncate_lines(content, 3, direction="tail", hint=hint)

    # Assert
    assert result == "[Truncated]\nline3\nline4\nline5"


def test_truncate_lines_head_preserves_first_lines():
    """It should preserve the first N lines and add a hint."""
    content = "line1\nline2\nline3\nline4\nline5"
    hint = "[Truncated]"

    # Act
    result = truncate_lines(content, 3, direction="head", hint=hint)

    # Assert
    assert result == "line1\nline2\nline3\n[Truncated]"


def test_truncate_lines_no_truncation_needed():
    """It should return the original content if it's within the limit."""
    content = "line1\nline2\nline3"

    # Act
    result = truncate_lines(content, 5, direction="tail")

    # Assert
    assert result == content


def test_truncate_lines_empty_content():
    """It should handle empty strings gracefully."""
    assert truncate_lines("", 10) == ""


def test_truncate_lines_invalid_direction():
    """It should raise ValueError for unsupported directions."""
    import pytest

    with pytest.raises(ValueError, match="Invalid truncation direction"):
        # Must have more lines than max_lines to trigger the validation
        truncate_lines("line1\nline2", 1, direction="middle")


def test_get_truncation_hint_execute():
    expected = (
        "[Output truncated: Showing last 10 of 100 lines. "
        "Use the 'Tail' parameter to increase the output limit.]"
    )
    assert get_truncation_hint("execute", 10, 100) == expected


def test_get_truncation_hint_read():
    expected = (
        "[Content truncated: Showing first 50 of 500 lines. "
        "Use the 'Lines' parameter to read specific line ranges (e.g., '2-25').]"
    )
    assert get_truncation_hint("read", 50, 500) == expected


def test_get_truncation_hint_unknown():
    expected = "[Content truncated: Showing 10 of 100 lines.]"
    assert get_truncation_hint("unknown", 10, 100) == expected


def test_slugify_basic():
    """It should lowercase and replace spaces with hyphens. Hello is removed due to being conversational filler."""
    assert slugify("Hello World") == "world"


def test_slugify_special_characters():
    """It should remove special characters while keeping digit-bearing words."""
    assert slugify("Refactor: Auth Service (v2)!!!") == "refactor-auth-service-v2"


def test_slugify_keeps_digit_bearing_words():
    """It should keep digits so versions and issue numbers survive in the name."""
    assert slugify("Feature 2.0 release!") == "feature-2-0-release"
    assert slugify("Fix bug #42 now") == "fix-bug-42"
    assert slugify("Update v3 of the API") == "update-v3-api"


def test_slugify_truncation():
    """It should truncate to a default of 40 characters at word boundaries."""
    long_title = "This is a very long title that should definitely be truncated because it exceeds forty characters"
    # Filtered (Exhaustive): ["long", "title", "definitely", "truncated", "because", "exceeds", "forty", "characters"]
    # "long-title-definitely-truncated-exceeds" is 39 chars
    # adding "-forty" (5 chars) would make it 45 chars (>40)
    # So it should stop at "exceeds"
    expected = "long-title-definitely-truncated-exceeds"
    assert slugify(long_title) == expected
    assert len(slugify(long_title)) <= 40


def test_slugify_avoids_trailing_hyphen_after_truncation():
    """It should not end with a hyphen and should respect word boundaries."""
    input_str = "aaaaa bbbbb ccccc ddddd eeeee fffff ggggg hhhhh"
    # 40 chars: "aaaaa-bbbbb-ccccc-ddddd-eeeee-fffff-ggggg" (41 chars) -> too long
    # Should be: "aaaaa-bbbbb-ccccc-ddddd-eeeee-fffff" (35 chars)
    result = slugify(input_str)
    assert result == "aaaaa-bbbbb-ccccc-ddddd-eeeee-fffff"
    assert not result.endswith("-")


def test_slugify_removes_stopwords():
    """It should remove exhaustive filler words like 'using', 'from', 'should'."""
    input_str = (
        "I want to refactor the auth service using a better approach from the docs"
    )
    # Filtered: ["refactor", "auth", "service", "better", "approach", "docs"]
    # "refactor-auth-service-better-approach" is 37 chars.
    # adding "-docs" (5 chars) would make it 42 chars (>40).
    # So it should stop at "approach".
    assert slugify(input_str) == "refactor-auth-service-better-approach"


def test_slugify_handles_apostrophes_and_new_stopwords():
    """It should strip apostrophes and filter new stopwords like 'dont', 'arent', 'yet'."""
    assert slugify("Don't do that yet") == ""
    assert slugify("Aren't we done yet?") == "done"
    assert slugify("It's a beautiful day") == "beautiful-day"
    assert slugify("I'm going to fix it already") == "fix"
    assert slugify("We'll surely check it") == "check"


def test_canonical_agent_name_standardizes_agent_slug_casing():
    """Canonical agent form is first-letter-uppercase, rest-lowercase.

    Single-sources the display/persistence casing so ``-a PATHFINDER``,
    ``-a pathfinder`` and ``-a DeVeLoPeR`` all render as ``Pathfinder`` /
    ``Developer`` in the CLI banner, the planning header and ``meta.yaml``.
    """
    assert canonical_agent_name("PATHFINDER") == "Pathfinder"
    assert canonical_agent_name("pathfinder") == "Pathfinder"
    assert canonical_agent_name("DeVeLoPeR") == "Developer"
    assert canonical_agent_name("developer") == "Developer"
