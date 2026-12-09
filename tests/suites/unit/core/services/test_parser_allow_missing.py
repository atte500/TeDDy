"""Parser contract tests for the Allow Missing parameter on READ, MOVE, and DELETE."""

import pytest

from teddy_executor.core.ports.inbound.plan_parser import IPlanParser
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder


@pytest.fixture
def parser(container) -> IPlanParser:
    """Resolves the MarkdownPlanParser from the container."""
    return container.resolve(IPlanParser)


def test_read_parses_allow_missing_true(parser: IPlanParser):
    """
    Given a READ that sets Allow Missing,
    When the plan is parsed,
    Then the flag arrives as a real boolean under `allow_missing`.
    """
    plan_content = (
        MarkdownPlanBuilder("Probe an optional file")
        .add_read("justfile", allow_missing=True)
        .build()
    )

    plan = parser.parse(plan_content)

    assert plan.actions[0].params.get("allow_missing") is True


def test_read_omits_allow_missing_when_absent(parser: IPlanParser):
    """
    Given a READ that omits Allow Missing,
    When the plan is parsed,
    Then no `allow_missing` key is produced, so the strict default applies.
    """
    plan_content = (
        MarkdownPlanBuilder("Read a required file").add_read("justfile").build()
    )

    plan = parser.parse(plan_content)

    assert "allow_missing" not in plan.actions[0].params


def test_move_parses_allow_missing_true(parser: IPlanParser):
    """
    Given a MOVE that sets Allow Missing,
    When the plan is parsed,
    Then the flag arrives as a real boolean under `allow_missing`.
    """
    plan_content = (
        MarkdownPlanBuilder("Move an optional artifact")
        .add_move("artifacts/shot.png", "artifacts/final.png", allow_missing=True)
        .build()
    )

    plan = parser.parse(plan_content)

    assert plan.actions[0].params.get("allow_missing") is True


def test_delete_parses_allow_missing_true(parser: IPlanParser):
    """
    Given a DELETE that sets Allow Missing,
    When the plan is parsed,
    Then the flag arrives as a real boolean under `allow_missing`.
    """
    plan_content = (
        MarkdownPlanBuilder("Clean an optional directory")
        .add_delete("build", allow_missing=True)
        .build()
    )

    plan = parser.parse(plan_content)

    assert plan.actions[0].params.get("allow_missing") is True


@pytest.mark.parametrize(
    "spelling,expected",
    [("TRUE", True), ("true", True), ("False", False), ("false", False)],
)
def test_allow_missing_accepts_any_capitalisation(
    parser: IPlanParser, spelling: str, expected: bool
):
    """
    Given an Allow Missing value written in mixed case,
    When the plan is parsed,
    Then it coerces case-insensitively through the shared boolean helper.
    """
    plan_content = (
        MarkdownPlanBuilder("Probe an optional file")
        .add_read("justfile", allow_missing=spelling)
        .build()
    )

    plan = parser.parse(plan_content)

    assert plan.actions[0].params.get("allow_missing") is expected
