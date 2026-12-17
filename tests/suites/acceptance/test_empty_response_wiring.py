"""Acceptance: an empty model response becomes a validation-failure turn.

Drives one CLI session over the real filesystem with the real ``PlanningService``
and ``LiteLLMAdapter`` bound to a scripted provider: the first completion is
empty (with a reported cost) and the second is a valid plan. The empty turn
must be recorded as a validation failure carrying the canonical hint, persist
its billed cost, keep an empty ``plan.md``, and auto-replan into the next turn
whose plan then executes.
"""

from __future__ import annotations

import pytest
import yaml

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.domain.models.exceptions import EmptyModelResponseError
from teddy_executor.core.ports.outbound import IConfigService, ILlmClient
from tests.harness.drivers.cli_adapter import CliTestAdapter
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.setup.litellm_doubles import ScriptedLitellmProvider
from tests.harness.setup.test_environment import TestEnvironment
from tests.suites.acceptance.helpers import setup_project

MODEL = "openai/scripted-model"
EMPTY_TURN_COST = 0.42
REPLAN_TURN_COST = 0.08
USER_INPUT = "Record an empty response"


def _configure_config(env: TestEnvironment) -> IConfigService:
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
    return config


def test_an_empty_completion_is_recorded_and_auto_replanned(tmp_path, monkeypatch):
    monkeypatch.setenv("TEDDY_MAX_TURNS", "2")
    env = TestEnvironment(monkeypatch, tmp_path).setup().with_real_interactor()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_project(tmp_path)
    config = _configure_config(env)

    recovered_plan = (
        MarkdownPlanBuilder("Recovered Plan")
        .add_create("recovered.txt", "ok", description="marker")
        .build()
    )
    provider = ScriptedLitellmProvider(
        [("", EMPTY_TURN_COST), (recovered_plan, REPLAN_TURN_COST)]
    )
    env.container.register(
        ILlmClient,
        instance=LiteLLMAdapter(config_service=config, _litellm_provider=provider),
    )

    result = adapter.run_start(["--agent", "pathfinder", "-y", "-m", USER_INPUT])

    assert result.exit_code == 0, result.stdout + result.stderr

    sessions_root = tmp_path / ".teddy" / "sessions"
    session_dirs = [p for p in sessions_root.iterdir() if p.is_dir()]
    assert len(session_dirs) == 1
    session_dir = session_dirs[0]

    failed_turn = session_dir / "01"
    report_md = (failed_turn / "report.md").read_text(encoding="utf-8")
    assert "# Execution Report: Empty Model Response" in report_md
    assert "## Validation Errors:" in report_md
    assert EmptyModelResponseError.DEFAULT_MESSAGE in report_md
    assert (failed_turn / "input.md").exists()
    assert (failed_turn / "plan.md").read_text(encoding="utf-8") == ""
    meta = yaml.safe_load((failed_turn / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["turn_cost"] == pytest.approx(EMPTY_TURN_COST)

    # One attempt for the empty turn, then one completion for the replan turn.
    assert len(provider.completion_calls) == 2

    replan_turn = session_dir / "02"
    assert (replan_turn / "plan.md").read_text(encoding="utf-8") == recovered_plan
    assert (replan_turn / "report.md").exists()
    recovered = (tmp_path / "recovered.txt").read_text(encoding="utf-8").strip()
    assert recovered == "ok"
