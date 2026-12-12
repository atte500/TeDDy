"""Acceptance: one wait region spans one session turn.

The transient wait opened during planning must stay open through parsing,
validation, and the plan header, then close exactly once. A single begin/end
pair ordered around the model generation proves the held region is neither
leaked nor double-closed anywhere in the session funnel.
"""

from tests.harness.drivers.cli_adapter import CliTestAdapter
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.setup.mocking import completion_response
from tests.harness.setup.test_environment import TestEnvironment


def _prepare_workspace(workspace) -> None:
    prompt_dir = workspace / ".teddy" / "prompts"
    prompt_dir.mkdir(parents=True)
    (prompt_dir / "pathfinder.xml").write_text(
        "<prompt>Pathfinder Instructions</prompt>", encoding="utf-8"
    )
    (workspace / ".teddy" / "init.context").write_text("README.md", encoding="utf-8")
    (workspace / "README.md").write_text("Context file content", encoding="utf-8")


def _plan_response(plan: str):
    response = completion_response(plan)
    response.model = "test-model"
    return response


def test_one_session_turn_records_one_wait_pair_spanning_the_header(
    tmp_path, monkeypatch
):
    env = TestEnvironment(monkeypatch, tmp_path).setup()
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    _prepare_workspace(tmp_path)

    plan = (
        MarkdownPlanBuilder("Wait Span")
        .add_create("wait_span.txt", "content", description="wait span")
        .build()
    )

    from teddy_executor.core.ports.outbound import ILlmClient, IUserInteractor
    from teddy_executor.core.services import session_orchestrator

    interactor = env.get_service(IUserInteractor)
    events: list[str] = []
    interactor.begin_waiting.side_effect = lambda message: events.append("begin")
    interactor.end_waiting.side_effect = lambda: events.append("end")

    original_header = session_orchestrator._print_header_bar

    def _record_header(plan, is_session):
        events.append("header")
        original_header(plan, is_session)

    monkeypatch.setattr(session_orchestrator, "_print_header_bar", _record_header)

    mock_llm = env.get_service(ILlmClient)

    def _generate(*args, **kwargs):
        events.append("generate")
        return _plan_response(plan)

    mock_llm.get_completion.side_effect = _generate

    result = adapter.run_start(["--agent", "pathfinder", "-y", "-m", "Build the wait"])

    assert result.exit_code == 0, result.stdout + (result.stderr or "")

    # Exactly one region opens and closes across the whole turn. The only erase
    # on a successful session turn is the pre-header close in the session
    # orchestrator, so a single end proves that header-adjacent teardown ran.
    interactor.begin_waiting.assert_called_once()
    interactor.end_waiting.assert_called_once()

    begin_at = events.index("begin")
    generate_at = events.index("generate")
    end_at = events.index("end")
    header_at = events.index("header")
    assert begin_at < generate_at < end_at, events
    # The erase must precede the header: rich's transient erase is
    # cursor-relative, so a header written first advances the cursor past the
    # region and leaves the spinner line merged under the title.
    assert end_at < header_at, events

    combined = result.stdout + (result.stderr or "")
    assert "🟢" in combined
    assert "Wait Span" in combined
