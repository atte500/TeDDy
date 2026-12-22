"""Unit tests for the action-mode test-harness extensions.

The shared harness gains a temp-workspace seeder for ``modes``/``default_mode``,
mode-aware CLI driver helpers (argv verified through an injected recording
runner because the ``--mode`` flag lands in Wiring), a fence-aware rendered
prompt observer, validation-error parsing on the report observer, and a
scripted message-only completion served through the existing in-memory LLM fake.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional

import pytest
import yaml

from teddy_executor.adapters.outbound.yaml_config_adapter import YamlConfigAdapter
from teddy_executor.core.ports.inbound.plan_parser import IPlanParser
from teddy_executor.core.ports.outbound import ILlmClient
from tests.harness.drivers.cli_adapter import CliTestAdapter
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.observers.prompt_observer import PromptObserver
from tests.harness.observers.report_parser import ReportParser
from tests.harness.setup.action_modes import write_action_modes_config
from tests.harness.setup.bundled_config import load_bundled_config
from tests.harness.setup.fake_llm_client import FakeLlmClient


class _RecordingResult:
    """Minimal CLI result carrying the attributes the adapter inspects."""

    def __init__(self) -> None:
        self.stdout = ""
        self.stderr = ""
        self.exit_code = 0
        self.exception = None


class _RecordingRunner:
    """In-memory runner double recording every invocation for argv assertions."""

    def __init__(self) -> None:
        self.calls: List[dict[str, Any]] = []

    def invoke(
        self,
        app: Any,
        args: List[str],
        input: Optional[str] = None,
        env: Optional[dict[str, str]] = None,
    ) -> _RecordingResult:
        self.calls.append({"args": list(args), "input": input, "env": env})
        return _RecordingResult()

    @property
    def last_args(self) -> List[str]:
        return self.calls[-1]["args"]


def _adapter_with_recorder(monkeypatch, tmp_path: Path):
    runner = _RecordingRunner()
    adapter = CliTestAdapter(monkeypatch, tmp_path, runner=runner)
    return adapter, runner


def test_action_modes_config_can_seed_a_custom_mode_alone(tmp_path: Path) -> None:
    write_action_modes_config(tmp_path, modes={"my-mode": ["READ", "RESEARCH"]})

    raw = yaml.safe_load(
        (tmp_path / ".teddy" / "config.yaml").read_text(encoding="utf-8")
    )

    assert raw == {"modes": {"my-mode": {"actions": ["READ", "RESEARCH"]}}}


def test_action_modes_config_can_seed_default_mode_alone(tmp_path: Path) -> None:
    write_action_modes_config(tmp_path, default_mode="read")

    raw = yaml.safe_load(
        (tmp_path / ".teddy" / "config.yaml").read_text(encoding="utf-8")
    )

    assert raw == {"default_mode": "read"}


def test_action_modes_config_deep_merges_over_the_bundled_modes(
    tmp_path: Path,
) -> None:
    bundled = load_bundled_config()
    write_action_modes_config(tmp_path, modes={"my-mode": ["READ", "RESEARCH"]})
    config = YamlConfigAdapter(config_path=".teddy/config.yaml", root_dir=str(tmp_path))

    assert config.get_setting("modes.my-mode.actions") == ["READ", "RESEARCH"]
    assert (
        config.get_setting("modes.execute.actions")
        == bundled["modes"]["execute"]["actions"]
    )
    assert config.get_setting("default_mode") == bundled["default_mode"]


def test_action_modes_config_override_replaces_a_built_in_action_list(
    tmp_path: Path,
) -> None:
    write_action_modes_config(tmp_path, modes={"edit": ["READ"]})
    config = YamlConfigAdapter(config_path=".teddy/config.yaml", root_dir=str(tmp_path))

    assert config.get_setting("modes.edit.actions") == ["READ"]


def test_run_get_prompt_requests_the_mode_filtered_prompt(
    monkeypatch, tmp_path: Path
) -> None:
    adapter, runner = _adapter_with_recorder(monkeypatch, tmp_path)

    adapter.run_get_prompt("developer", mode="my-mode")

    assert runner.last_args == [
        "get-prompt",
        "developer",
        "--mode",
        "my-mode",
        "--no-copy",
    ]


def test_run_start_places_the_mode_flag_after_the_subcommand(
    monkeypatch, tmp_path: Path
) -> None:
    adapter, runner = _adapter_with_recorder(monkeypatch, tmp_path)

    adapter.run_start(["-m", "hello", "session-name"], mode="read")

    assert runner.last_args == [
        "start",
        "--mode",
        "read",
        "-m",
        "hello",
        "session-name",
    ]


def test_run_resume_passes_the_mode_flag(monkeypatch, tmp_path: Path) -> None:
    adapter, runner = _adapter_with_recorder(monkeypatch, tmp_path)

    adapter.run_resume(path=".teddy/sessions/demo", mode="edit")

    assert runner.last_args == [
        "resume",
        "--mode",
        "edit",
        ".teddy/sessions/demo",
        "--no-copy",
    ]


def test_run_execute_with_plan_passes_the_mode_flag(
    monkeypatch, tmp_path: Path
) -> None:
    adapter, runner = _adapter_with_recorder(monkeypatch, tmp_path)

    adapter.run_execute_with_plan("# Plan\n", mode="read")

    assert runner.last_args == [
        "execute",
        "--mode",
        "read",
        "--no-copy",
        "--plan-content",
        "# Plan\n",
        "--yolo",
    ]


def test_execute_plan_threads_the_mode_flag_and_returns_a_report_parser(
    monkeypatch, tmp_path: Path
) -> None:
    adapter, runner = _adapter_with_recorder(monkeypatch, tmp_path)
    plan = MarkdownPlanBuilder("Read only").add_read("README.md").build()

    report = adapter.execute_plan(plan, mode="read")

    assert isinstance(report, ReportParser)
    assert runner.last_args[:3] == ["execute", "--mode", "read"]


@pytest.mark.parametrize(
    ("invoke_adapter", "expected_args"),
    [
        (
            lambda adapter: adapter.run_start(["-m", "hello"]),
            ["start", "-m", "hello"],
        ),
        (
            lambda adapter: adapter.run_resume(),
            ["resume", "--no-copy"],
        ),
        (
            lambda adapter: adapter.run_execute_with_plan("# Plan"),
            [
                "execute",
                "--no-copy",
                "--plan-content",
                "# Plan",
                "--yolo",
            ],
        ),
        (
            lambda adapter: adapter.run_get_prompt("developer"),
            ["get-prompt", "developer", "--no-copy"],
        ),
    ],
    ids=["start", "resume", "execute", "get-prompt"],
)
def test_omitting_the_mode_preserves_the_existing_argv(
    monkeypatch, tmp_path: Path, invoke_adapter, expected_args
) -> None:
    adapter, runner = _adapter_with_recorder(monkeypatch, tmp_path)

    invoke_adapter(adapter)

    assert runner.last_args == expected_args


def test_prompt_observer_reports_only_unfenced_action_definitions() -> None:
    rendered = (
        "# Markdown Response Protocol (MRP)\n\n"
        "## Response Format\n\n"
        "### Structure\n\n"
        "````markdown\n"
        "# [Descriptive Goal-Oriented Title]\n"
        "## Rationale\n"
        "## Message\n"
        "````\n\n"
        "## Available Actions\n\n"
        "### `READ`\n"
        "- **Resource:** `path/to/file.ext`\n\n"
        "~~~~\n"
        "[Content]\n"
        "~~~~\n\n"
        "### `RESEARCH`\n"
        "- **Description:** [Concise summary]\n"
    )

    observer = PromptObserver(rendered)

    assert observer.action_definitions() == {"READ", "RESEARCH"}
    assert observer.action_definition_counts() == {"READ": 1, "RESEARCH": 1}
    assert observer.has_h2("Available Actions")
    assert not observer.has_h2("Example")
    assert "Message" not in observer.h2_headings()
    assert observer.contains("## Message")


def test_prompt_observer_counts_a_duplicated_action_definition() -> None:
    rendered = (
        "## Available Actions\n\n"
        "### `READ`\n"
        "- **Resource:** a\n\n"
        "### `READ`\n"
        "- **Resource:** b\n"
    )

    assert PromptObserver(rendered).action_definition_counts() == {"READ": 2}


def test_prompt_observer_treats_a_fenced_example_heading_as_content() -> None:
    rendered = "# MRP\n\n````markdown\n## Example\n````\n\n## Response Format\n"

    observer = PromptObserver(rendered)

    assert not observer.has_h2("Example")
    assert observer.has_h2("Response Format")


def test_prompt_observer_finds_no_actions_in_a_message_only_prompt() -> None:
    rendered = "# MRP\n\n## Response Format\n\n## Message\n[Raw Markdown content.]\n"

    observer = PromptObserver(rendered)

    assert observer.action_definitions() == set()
    assert not observer.has_h2("Available Actions")


SAMPLE_VALIDATION_REPORT = """# Execution Report: Read-only Plan
- **Overall Status:** Validation Failed
- **Execution Start Time:** 2026-01-01T00:00:00+00:00
- **Execution End Time:** 2026-01-01T00:00:01+00:00

## Validation Errors:
Action 'EDIT' is not allowed by the active mode (allowed: READ, RESEARCH).

---

Action 'EXECUTE' is not allowed by the active mode (allowed: READ, RESEARCH).

## Actual Response Structure
[000] Heading (Level 1): "Read-only Plan"
"""


def test_report_parser_reads_validation_errors_split_by_rules() -> None:
    report = ReportParser(SAMPLE_VALIDATION_REPORT)

    assert report.summary["Overall Status"] == "Validation Failed"
    assert report.validation_errors == [
        "Action 'EDIT' is not allowed by the active mode (allowed: READ, RESEARCH).",
        "Action 'EXECUTE' is not allowed by the active mode (allowed: READ, RESEARCH).",
    ]


def test_report_parser_reads_a_single_validation_error_without_a_rule() -> None:
    report = ReportParser(
        "# Execution Report: Plan\n"
        "- **Overall Status:** Validation Failed\n\n"
        "## Validation Errors:\n"
        "Action 'RESEARCH' is not allowed by the active mode (allowed: READ).\n"
    )

    assert report.validation_errors == [
        "Action 'RESEARCH' is not allowed by the active mode (allowed: READ)."
    ]


def test_report_parser_reports_no_validation_errors_when_none_are_rendered() -> None:
    report = ReportParser("# Execution Report: Plan\n- **Overall Status:** SUCCESS\n")

    assert report.validation_errors == []


def test_message_only_completion_round_trips_through_the_fake_llm(container) -> None:
    completion = (
        MarkdownPlanBuilder("Chat Reply")
        .with_message("Hello!\n\n### Follow-up\nTell me what you need.")
        .build()
    )
    fake = FakeLlmClient(completion_content=completion)
    container.register(ILlmClient, instance=fake)

    response = container.resolve(ILlmClient).get_completion(
        [{"role": "user", "content": "hello"}], model="fake-model"
    )
    parsed = container.resolve(IPlanParser).parse(response.choices[0].message.content)

    assert len(fake.completion_calls) == 1
    assert parsed.is_communication_turn()
    assert len(parsed.actions) == 1
    action = parsed.actions[0]
    assert getattr(action.type, "value", action.type) == "MESSAGE"
    assert "Tell me what you need." in action.params.get("content", "")
