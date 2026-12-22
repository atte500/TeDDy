"""Acceptance: action-mode CLI wiring.

Drives the public CLI entry points to prove boundary connectivity for the
``--mode`` flag: mode resolution and its error surface, the stateless and
session validation guards, message-only session turns, session-mode
persistence, and the resume mode switch.

The prompt content stays static until the templated MRP lands, so these tests
assert flag acceptance, resolution errors, meta persistence, and guard
outcomes rather than filtered prompt text.
"""

from __future__ import annotations

import yaml

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.domain.models.plan import ActionType
from teddy_executor.core.ports.outbound import IConfigService, ILlmClient
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser
from tests.harness.drivers.cli_adapter import CliTestAdapter
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.observers.report_parser import ReportParser
from tests.harness.setup.litellm_doubles import ScriptedLitellmProvider
from tests.harness.setup.test_environment import TestEnvironment
from tests.suites.acceptance.helpers import setup_project

MODEL = "openai/scripted-model"
USER_INPUT = "Read the readme"
README_ORIGINAL = "README"


def _seed_pathfinder_prompt(workspace) -> None:
    prompts_dir = workspace / ".teddy" / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "pathfinder.xml").write_text(
        "<prompt>Pathfinder</prompt>", encoding="utf-8"
    )


def _install_scripted_provider(env, provider) -> IConfigService:
    """Bind a scripted LLM behind the real adapter with the model settings."""
    config = env.get_service(IConfigService)

    def _get_setting(key: str, default=None):
        if key == "llm.model":
            return MODEL
        if key == "llm.api_key":
            return "sk-wiring-key"  # pragma: allowlist secret
        if key == "llm":
            return {}
        if key == "agents":
            return {}
        return default

    config.get_setting.side_effect = _get_setting
    env.container.register(
        ILlmClient,
        instance=LiteLLMAdapter(config_service=config, _litellm_provider=provider),
    )
    return config


def _single_session_dir(workspace):
    sessions_root = workspace / ".teddy" / "sessions"
    session_dirs = [path for path in sessions_root.iterdir() if path.is_dir()]
    assert len(session_dirs) == 1, f"Expected one session, found {session_dirs}"
    return session_dirs[0]


def test_get_prompt_rejects_an_unknown_mode(tmp_path, monkeypatch):
    TestEnvironment(monkeypatch, tmp_path).setup()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    _seed_pathfinder_prompt(tmp_path)

    result = adapter.run_get_prompt("pathfinder", mode="missing")

    output = result.stdout + result.stderr
    assert result.exit_code != 0, output
    assert "missing" in output, output
    assert "execute" in output and "read" in output, output


def test_get_prompt_accepts_a_known_mode(tmp_path, monkeypatch):
    TestEnvironment(monkeypatch, tmp_path).setup()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    _seed_pathfinder_prompt(tmp_path)

    result = adapter.run_get_prompt("pathfinder", mode="read")

    output = result.stdout + result.stderr
    assert result.exit_code == 0, output
    assert "## Response Format" in output, output


def test_read_mode_rejects_an_edit_plan_in_stateless_execute(tmp_path, monkeypatch):
    TestEnvironment(monkeypatch, tmp_path).setup()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_project(tmp_path)

    plan = (
        MarkdownPlanBuilder("Retitle the readme")
        .add_edit("README.md", README_ORIGINAL, "RETITLED")
        .build()
    )

    report = adapter.execute_plan(plan, mode="read")

    errors = "\n".join(report.validation_errors)
    assert "EDIT" in errors, report.stdout
    assert "READ" in errors and "RESEARCH" in errors, report.stdout
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == README_ORIGINAL


def test_start_persists_the_selected_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("TEDDY_MAX_TURNS", "1")
    env = TestEnvironment(monkeypatch, tmp_path).setup().with_real_interactor()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_project(tmp_path)

    read_plan = MarkdownPlanBuilder("Read the readme").add_read("README.md").build()
    provider = ScriptedLitellmProvider([(read_plan, 0.01)])
    _install_scripted_provider(env, provider)

    result = adapter.run_start(
        ["--agent", "pathfinder", "-y", "-m", USER_INPUT], mode="read"
    )

    assert result.exit_code == 0, result.stdout + result.stderr
    sessions_root = tmp_path / ".teddy" / "sessions"
    session_dirs = [path for path in sessions_root.iterdir() if path.is_dir()]
    assert len(session_dirs) == 1
    meta = yaml.safe_load(
        (session_dirs[0] / "01" / "meta.yaml").read_text(encoding="utf-8")
    )
    assert meta["mode"] == "read"


def test_read_mode_session_rejects_a_disallowed_plan_and_replans(tmp_path, monkeypatch):
    monkeypatch.setenv("TEDDY_MAX_TURNS", "2")
    env = TestEnvironment(monkeypatch, tmp_path).setup().with_real_interactor()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_project(tmp_path)

    edit_plan = (
        MarkdownPlanBuilder("Retitle the readme")
        .add_edit("README.md", README_ORIGINAL, "RETITLED")
        .build()
    )
    recovered_plan = (
        MarkdownPlanBuilder("Read the readme").add_read("README.md").build()
    )
    provider = ScriptedLitellmProvider([(edit_plan, 0.01), (recovered_plan, 0.02)])
    _install_scripted_provider(env, provider)

    result = adapter.run_start(
        ["--agent", "pathfinder", "-y", "-m", USER_INPUT], mode="read"
    )

    assert result.exit_code == 0, result.stdout + result.stderr
    session_dir = _single_session_dir(tmp_path)
    failed_turn = session_dir / "01"
    report_md = (failed_turn / "report.md").read_text(encoding="utf-8")
    assert "## Validation Errors:" in report_md
    assert "Action 'EDIT' is not allowed by the active action mode" in report_md
    assert "Allowed actions: READ, RESEARCH." in report_md
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == README_ORIGINAL

    replan_turn = session_dir / "02"
    assert (replan_turn / "plan.md").read_text(encoding="utf-8") == recovered_plan
    replan_report = ReportParser(
        (replan_turn / "report.md").read_text(encoding="utf-8")
    )
    assert replan_report.action_logs, "The replan turn must execute its READ action."
    assert replan_report.action_logs[0].type == "READ"
    assert replan_report.action_was_successful(0)
    assert len(provider.completion_calls) == 2


def test_chat_mode_treats_a_message_plan_as_a_communicating_turn(tmp_path, monkeypatch):
    env = TestEnvironment(monkeypatch, tmp_path).setup().with_real_interactor()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_project(tmp_path)

    reply = "Hello! Chat mode allows messages only."
    message_plan = MarkdownPlanBuilder("Chat greeting").with_message(reply).build()
    provider = ScriptedLitellmProvider([(message_plan, 0.01)])
    _install_scripted_provider(env, provider)

    result = adapter.run_start(
        ["--agent", "pathfinder", "--pipeline", "-m", "Say hello"], mode="chat"
    )

    assert result.exit_code == 0, result.stdout + result.stderr
    session_dir = _single_session_dir(tmp_path)
    turn_dir = session_dir / "01"
    saved_plan = (turn_dir / "plan.md").read_text(encoding="utf-8")
    parsed = MarkdownPlanParser().parse(saved_plan)
    assert parsed.is_communication_turn()
    assert len(parsed.actions) == 1
    assert parsed.actions[0].type == ActionType.MESSAGE
    assert reply in parsed.actions[0].params["content"]
    assert reply in (result.stdout + result.stderr)

    meta = yaml.safe_load((turn_dir / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["mode"] == "chat"
    assert meta.get("awaiting_reply") is True
    assert not (turn_dir / "report.md").exists()
    assert not (session_dir / "02").exists()
    assert len(provider.completion_calls) == 1


def test_resume_mode_switch_persists_and_validates_with_the_new_allow_list(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("TEDDY_MAX_TURNS", "1")
    env = TestEnvironment(monkeypatch, tmp_path).setup().with_real_interactor()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_project(tmp_path)

    read_plan = MarkdownPlanBuilder("Read the readme").add_read("README.md").build()
    disallowed_plan = (
        MarkdownPlanBuilder("Run a command").add_execute("echo not-allowed").build()
    )
    reply_plan = (
        MarkdownPlanBuilder("Report back")
        .with_message("Edit mode blocked that command.")
        .build()
    )
    provider = ScriptedLitellmProvider(
        [(read_plan, 0.01), (disallowed_plan, 0.01), (reply_plan, 0.01)]
    )
    _install_scripted_provider(env, provider)

    start_result = adapter.run_start(
        ["--agent", "pathfinder", "-y", "-m", USER_INPUT], mode="read"
    )
    assert start_result.exit_code == 0, start_result.stdout + start_result.stderr
    session_dir = _single_session_dir(tmp_path)
    start_meta = yaml.safe_load(
        (session_dir / "01" / "meta.yaml").read_text(encoding="utf-8")
    )
    assert start_meta["mode"] == "read"

    monkeypatch.delenv("TEDDY_MAX_TURNS")
    resume_result = adapter.run_resume(
        path=f".teddy/sessions/{session_dir.name}",
        extra_args=["--pipeline"],
        mode="edit",
    )

    assert resume_result.exit_code == 0, resume_result.stdout + resume_result.stderr
    resumed_turn = session_dir / "02"
    resumed_meta = yaml.safe_load(
        (resumed_turn / "meta.yaml").read_text(encoding="utf-8")
    )
    assert resumed_meta["mode"] == "edit"
    report_md = (resumed_turn / "report.md").read_text(encoding="utf-8")
    assert "## Validation Errors:" in report_md
    assert "Action 'EXECUTE' is not allowed by the active action mode" in report_md
    assert "Allowed actions: CREATE, DELETE, EDIT, MOVE, READ, RESEARCH." in report_md

    replan_turn = session_dir / "03"
    assert (replan_turn / "plan.md").read_text(encoding="utf-8") == reply_plan
    assert not (replan_turn / "report.md").exists()
    assert len(provider.completion_calls) == 3
