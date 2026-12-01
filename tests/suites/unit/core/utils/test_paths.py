"""Unit tests for the shared pure path-normalization helper.

``normalize_resource_path`` single-sources the normalization pipeline that was
previously written inline (and is now delegated to from
``SessionService._extract_resource_path``): Markdown-link target extraction plus
backslash -> slash conversion, exact ``./`` prefix stripping, leading-slash
stripping (leading dots such as ``.hidden`` are preserved), and format-character
scrubbing, so a path never names a different file than the one it displays.
It also hosts ``validate_session_segment``, the one rule deciding whether a
string can serve as a single portable path segment.
"""

from pathlib import Path

import pytest

from teddy_executor.core.domain.models.exceptions import InvalidSessionNameError
from teddy_executor.core.utils.paths import (
    match_prompt_stem,
    normalize_resource_path,
    validate_session_segment,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Markdown-link target extraction (forward- and back-slash targets).
        ("[file](src/logic.py)", "src/logic.py"),
        ("[file](src\\logic.py)", "src/logic.py"),
        ("[file](\\src/mixed\\path.py)", "src/mixed/path.py"),
        # Raw paths: backslash normalization, leading-slash strip, ./ strip.
        ("docs\\spec.md", "docs/spec.md"),
        ("/abs/path/file.md", "abs/path/file.md"),
        ("./docs/readme.md", "docs/readme.md"),
        # Leading dot (hidden file) must survive the ./ strip rule.
        (".hidden/file.md", ".hidden/file.md"),
        # Surrounding whitespace on a raw path is trimmed.
        ("  docs/readme.md  ", "docs/readme.md"),
        # Empty input is a valid degenerate case.
        ("", ""),
    ],
)
def test_normalize_resource_path(raw, expected):
    assert normalize_resource_path(raw) == expected


ZERO_WIDTH_SPACE = "\u200b"


def test_normalize_resource_path_scrubs_invisible_codepoints():
    assert normalize_resource_path(f"/{ZERO_WIDTH_SPACE}.gitignore") == ".gitignore"
    assert normalize_resource_path(f".{ZERO_WIDTH_SPACE}gitignore") == ".gitignore"
    assert (
        normalize_resource_path(
            f"[{ZERO_WIDTH_SPACE}.gitignore](/{ZERO_WIDTH_SPACE}.gitignore)"
        )
        == ".gitignore"
    )


def test_normalize_resource_path_preserves_shaping_joiners():
    emoji_sequence = "\U0001f469\u200d\U0001f4bb.md"
    assert normalize_resource_path(emoji_sequence) == emoji_sequence


PROMPT_NAMES = ["architect.xml", "developer.md", "listener.md"]


@pytest.mark.parametrize(
    ("candidates", "prompt_name", "expected"),
    [
        (PROMPT_NAMES, "architect", "architect.xml"),
        (PROMPT_NAMES, "developer", "developer.md"),
        (PROMPT_NAMES, "Developer", "developer.md"),
        (PROMPT_NAMES, "DEVELOPER", "developer.md"),
        (["pathfinder.xml", "pathfinder.md"], "pathfinder", "pathfinder.md"),
        (["Pathfinder.MD"], "pathfinder", "Pathfinder.MD"),
        (PROMPT_NAMES, "missing", None),
        ([], "any", None),
        (
            [Path("architect.md"), Path("listener.xml")],
            "listener",
            Path("listener.xml"),
        ),
    ],
)
def test_match_prompt_stem_selects_one_candidate_by_casefolded_stem(
    candidates, prompt_name, expected
):
    """Resolution reads the candidates present, never a guessed file name.

    A case-insensitive filesystem answers ``exists()`` for the wrong casing, so
    a resolver that guesses hides the difference; comparing stems casefolded is
    the rule the session's own prompt writer already relies on.
    """
    assert match_prompt_stem(candidates, prompt_name) == expected


UNPORTABLE_FRAGMENTS = [
    ("", "must not be empty or whitespace-only"),
    ("   ", "must not be empty or whitespace-only"),
    ("../escape", "must not contain a path traversal segment"),
    ("nibber/test", "must not contain '/'"),
    ("a\\b", "must not contain '\\\\'"),
    ("a:b", "must not contain ':'"),
    ('a"b', "must not contain '\"'"),
    ("a<b", "must not contain '<'"),
    ("a>b", "must not contain '>'"),
    ("a|b", "must not contain '|'"),
    ("a?b", "must not contain '?'"),
    ("a*b", "must not contain '*'"),
    ("a?b*c", "must not contain '*'"),
    ("control\x00char", "must not contain control characters"),
    ("control\x7fchar", "must not contain control characters"),
    ("trailing.", "must not end with a dot or a space"),
    ("trailing ", "must not end with a dot or a space"),
]


@pytest.mark.parametrize(("fragment", "reason"), UNPORTABLE_FRAGMENTS)
def test_validate_session_segment_rejects_an_unportable_fragment(fragment, reason):
    """Every rejection branch names its own reason, so the caller learns why."""
    with pytest.raises(InvalidSessionNameError) as rejected:
        validate_session_segment(fragment)

    assert rejected.value.reason == reason
    assert str(rejected.value) == f"Invalid session name '{fragment}': {reason}"


PORTABLE_FRAGMENTS = [
    "Auth 2.0 Rewrite",
    "Auth 2.0 Änderung",
    "fix-bug-42-parser",
    "build-the-complete-authentication-and-authorization-layer",
    "v1.2.3",
    ".hidden",
    "a b",
]


@pytest.mark.parametrize("fragment", PORTABLE_FRAGMENTS)
def test_validate_session_segment_returns_a_portable_fragment_unchanged(fragment):
    """A portable segment is already a folder name, so it is never re-slugified."""
    assert validate_session_segment(fragment) == fragment
