import pytest
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser
from teddy_executor.core.domain.models import ActionType


def test_parser_handles_message_section():
    # Arrange
    builder = MarkdownPlanBuilder("Test Plan").with_agent("Pathfinder")
    builder.with_message(
        "This is a test message with **bold** text and [links](/path)."
    )
    plan_content = builder.build()
    parser = MarkdownPlanParser()

    # Act
    plan = parser.parse(plan_content)

    # Assert
    assert len(plan.actions) == 1
    action = plan.actions[0]
    assert action.type == ActionType.MESSAGE
    assert (
        action.params["content"]
        == "This is a test message with **bold** text and [links](/path)."
    )


def test_parser_enforces_mutual_exclusivity():
    # Arrange
    builder = MarkdownPlanBuilder("Test Plan").add_read("/test")
    # Manually append the Message section to trigger exclusivity violation
    plan_content = builder.build() + "\n\n## Message\nIllegal message."
    parser = MarkdownPlanParser()

    # Act / Assert
    with pytest.raises(Exception) as excinfo:
        parser.parse(plan_content)

    assert "mutual exclusivity" in str(excinfo.value).lower()


def test_parser_drops_trailing_empty_unclosed_fence_from_message():
    # Arrange
    builder = MarkdownPlanBuilder("Test Plan").with_agent("Pathfinder")
    trailing_fence = chr(126) * 4
    builder.with_message(f"Body line.\n\n*TL;DR: done.*\n{trailing_fence}")

    # Act
    plan = MarkdownPlanParser().parse(builder.build())

    # Assert
    assert plan.actions[0].params["content"] == "Body line.\n\n*TL;DR: done.*"


def test_parser_keeps_unclosed_fence_that_holds_content():
    # Arrange
    builder = MarkdownPlanBuilder("Test Plan").with_agent("Pathfinder")
    code_fence = chr(96) * 3 + "python"
    body = f"Example:\n\n{code_fence}\nprint(1)"
    builder.with_message(body)

    # Act
    plan = MarkdownPlanParser().parse(builder.build())

    # Assert
    assert plan.actions[0].params["content"] == body
