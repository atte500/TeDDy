import pytest

from teddy_executor.core.ports.inbound.plan_parser import IPlanParser
from teddy_executor.core.ports.inbound.plan_validator import IPlanValidator
from teddy_executor.core.ports.outbound import IConfigService
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser
from teddy_executor.core.services.plan_validator import PlanValidator
from teddy_executor.core.services.validation_rules.edit import (
    EditActionValidator,
    _validate_single_edit,
)
from teddy_executor.core.services.validation_rules.execute import ExecuteActionValidator
from teddy_executor.core.services.validation_rules.filesystem import (
    CreateActionValidator,
    ReadActionValidator,
)
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder


@pytest.fixture
def parser(container) -> IPlanParser:
    """Provides a wired MarkdownPlanParser."""
    container.register(IPlanParser, MarkdownPlanParser)
    return container.resolve(IPlanParser)


@pytest.fixture
def validator(container, mock_fs) -> IPlanValidator:
    """Resolves the PlanValidator from the container with all rules."""
    from tests.harness.setup.mocking import register_mock

    mock_config = register_mock(container, IConfigService)
    mock_config.get_setting.return_value = 0.95

    rules = [
        CreateActionValidator,
        EditActionValidator,
        ExecuteActionValidator,
        ReadActionValidator,
    ]
    for rule in rules:
        container.register(rule)

    container.register(
        IPlanValidator,
        PlanValidator,
        validators=[container.resolve(rule) for rule in rules],
    )
    return container.resolve(IPlanValidator)


def _p(parser, builder):
    """Helper to parse a plan from a builder."""
    return parser.parse(builder.build())


def test_validate_edit_action_with_nonexistent_find_block(parser, validator, mock_fs):
    """Verify error when FIND block content does not exist."""
    file_path = "app/test.txt"
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "Hello world"

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(
            file_path, "Goodbye world", "Hello pytest"
        ),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    assert "The `FIND` block could not be located in the file" in errors[0].message


def test_validate_edit_action_with_nonexistent_file(parser, validator, mock_fs):
    """Verify error when editing a non-existent file."""
    mock_fs.path_exists.return_value = False
    plan = _p(
        parser, MarkdownPlanBuilder("Test").add_edit("nonexistent.txt", "any", "thing")
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    assert "File to edit does not exist" in errors[0].message


def test_validate_edit_action_with_valid_find_block(parser, validator, mock_fs):
    """Verify success when FIND block content exists."""
    file_path = "app/test.txt"
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "Hello world"

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(file_path, "Hello world", "Hello pytest"),
    )
    errors = validator.validate(plan)

    assert len(errors) == 0


def test_validate_edit_fails_if_find_block_not_unique(parser, validator, mock_fs):
    """Verify error when FIND block is ambiguous."""
    content = "def foo():\n    pass\n\ndef foo():\n    pass\n"
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = content

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(
            "source.py", "def foo():\n    pass", "bar"
        ),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    assert "ambiguous" in errors[0].message.lower()


def test_validate_edit_reports_multiple_failures(parser, validator, mock_fs):
    """Verify all failing edits are reported."""
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "Some content"

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(
            "test.txt", [("Bad1", "G1"), ("Bad2", "G2")]
        ),
    )
    errors = validator.validate(plan)

    expected_error_count = 2
    assert len(errors) == expected_error_count
    assert "Bad1" in errors[0].message
    assert "Bad2" in errors[1].message


def test_validate_edit_provides_diff_on_mismatch(container, parser, validator, mock_fs):
    """Verify error message contains a diff on near-match."""
    container.resolve(IConfigService).get_setting.return_value = 0.99
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "This is the original content"

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(
            "t.txt", "This is the orignal content", "New"
        ),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    assert "- This is the orignal content" in errors[0].message
    assert "+ This is the original content" in errors[0].message


def test_validate_edit_diff_handling_no_trailing_newline(parser, validator, mock_fs):
    """Verify diff formatting for content without trailing newlines."""
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "Line with typo"

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(
            "test.txt", "Line with typo extra", "fixed"
        ),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    diff_content = errors[0].message.split("diff\n")[1].split("\n```")[0]
    min_lines = 3
    lines = diff_content.splitlines()
    assert len(lines) >= min_lines + 2  # Accounting for headers
    assert lines[0] == "--- Provided"
    assert lines[1] == "+++ Actual"
    assert lines[2].startswith("-")
    assert lines[3].startswith("?")
    assert lines[4].startswith("+")


def test_validate_edit_succeeds_if_find_and_replace_identical(
    parser, validator, mock_fs
):
    """Verify that identical FIND and REPLACE blocks are treated as a successful no-op."""
    mock_fs.path_exists.return_value = True
    plan = _p(parser, MarkdownPlanBuilder("T").add_edit("s.py", "same", "same"))
    errors = validator.validate(plan)

    assert len(errors) == 0


def test_validate_edit_provides_hint_if_replace_block_already_present(
    parser, validator, mock_fs
):
    """Verify hint when REPLACE block is already present but FIND is not."""
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "This is the New content"

    plan = _p(
        parser,
        MarkdownPlanBuilder("T").add_edit("a.py", "This is the Old content", "New"),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    assert (
        "Hint:** The FIND block was not found, but the REPLACE block is already present"
        in errors[0].message
    )


def test_validate_edit_diff_includes_standard_headers(
    container, parser, validator, mock_fs
):
    """Verify that the failure diff includes standard '--- Actual' and '+++ Provided' headers."""
    # Force strict threshold
    container.resolve(IConfigService).get_setting.return_value = 0.99
    mock_fs.path_exists.return_value = True
    mock_fs.read_raw_file.return_value = "This is the original content"

    # Significant mismatch
    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(
            "f.txt", "This is the modified content", "New"
        ),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    msg = errors[0].message
    # Check for the headers we want to add
    assert "--- Provided" in msg
    assert "+++ Actual" in msg


class TestEditDiagnosticFenceBounding:
    """FIND-block and diff diagnostics are bounded and byte-stable.

    `_validate_single_edit` routes both embeds through the shared
    `embed_in_fence` seam, so an unclosed giant backtick run in a FIND block
    cannot amplify the diagnostic, while well-formed content keeps its exact
    bytes.
    """

    def test_well_formed_diagnostic_is_byte_identical(self):
        # Arrange: a near-match produces both a FIND-block and a diff section.
        errors = _validate_single_edit(
            {"find": "This is the orignal content", "replace": "New"},
            "This is the original content",
            "t.txt",
            threshold=0.99,
        )

        # Assert: both sections reproduce the exact pre-migration bytes.
        assert len(errors) == 1
        message = errors[0].message
        assert "**FIND Block:**\n```\nThis is the orignal content\n```\n" in message
        assert "**Closest Match Diff:**\n```diff\n--- Provided\n+++ Actual\n" in message

    def test_degenerate_find_block_does_not_amplify_diagnostic(self):
        # Arrange: an unclosed 10,000-backtick run (the observed defect shape).
        degenerate = "hello\n" + "`" * 10_000

        # Act: an empty file keeps the diff section out of the message.
        errors = _validate_single_edit(
            {"find": degenerate, "replace": "New"},
            "",
            "t.txt",
            threshold=0.99,
        )

        # Assert: the dangling fence is stripped, so the diagnostic is bounded.
        assert len(errors) == 1
        assert "`" * 10_001 not in errors[0].message
        assert "**FIND Block:**\n```\nhello\n```\n" in errors[0].message


def test_validate_edit_action_rejects_directory_target(parser, validator, mock_fs):
    """An EDIT naming a directory reports a ValidationError instead of crashing."""
    directory = "app/some_dir"
    mock_fs.path_exists.return_value = True
    mock_fs.is_dir.return_value = True

    plan = _p(
        parser,
        MarkdownPlanBuilder("Test").add_edit(directory, "Hello", "Goodbye"),
    )
    errors = validator.validate(plan)

    assert len(errors) == 1
    assert directory in errors[0].message
    assert "directory" in errors[0].message.lower()
    mock_fs.read_raw_file.assert_not_called()
