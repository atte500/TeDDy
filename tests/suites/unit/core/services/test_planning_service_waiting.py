"""Unit tests: the waiting bracketing around the model call.

``PlanningService`` brackets its retry loop with ``begin_waiting`` and a
``finally``-guarded ``end_waiting``, so an adapter renders activity for exactly
the duration of the completion and the wait always ends: on the first
successful attempt, across a retry, and when the completion raises. The label
names the persona that is answering, so the transient line stays informative
without repeating the turn/session banner above it.
"""

import threading
from typing import Any

import pytest

from teddy_executor.core.domain.models import ProjectContext
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.llm_client import ILlmClient
from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
from teddy_executor.core.ports.outbound.user_interactor import IUserInteractor
from teddy_executor.core.services.planning_service import PlanningService
from tests.harness.setup.mocking import (
    POSIXPathMock,
    completion_response,
    register_mock,
)

AGENT = "pathfinder"
EXPECTED_LABEL = f"Waiting for {AGENT} to respond..."
PLAN_CONTENT = "# Plan\nContent"
TURN_DIR = "sessions/20260101_120000-demo/02"


def _register_llm(container: Any, max_retries: int = 3) -> POSIXPathMock:
    """Register the config and LLM doubles the retry loop reads.

    Registration precedes graph resolution, because building the graph reads
    the config through the tree generator.
    """
    mock_config = register_mock(container, IConfigService)
    mock_llm = register_mock(container, ILlmClient)
    mock_config.get_setting.side_effect = lambda key, default=None: (
        max_retries if key in ("llm.max_retries", "plan.max_retries") else default
    )
    mock_llm.get_completion_cost.return_value = 0.0
    return mock_llm


def _service(env: Any, max_retries: int = 3) -> tuple[PlanningService, POSIXPathMock]:
    """Arrange the planning graph whose completion answers successfully."""
    mock_llm = _register_llm(env.container, max_retries=max_retries)
    mock_llm.get_completion.return_value = completion_response(PLAN_CONTENT)
    return PlanningService(env.container.resolve(PlanningPorts)), mock_llm


def _run_generation(service: PlanningService) -> None:
    """Drive the retry loop as the responding agent."""
    service._perform_generation_with_retry(
        messages=[], model="test-model", agent_name=AGENT
    )


def _record_wait_order(interactor: POSIXPathMock, order: list[str]) -> None:
    """Record the bracketing order the indicator observes."""
    interactor.begin_waiting.side_effect = lambda _message: order.append("begin")
    interactor.end_waiting.side_effect = lambda: order.append("end")


def _assert_single_wait(interactor: POSIXPathMock) -> None:
    """Assert exactly one labelled wait wrapped the completion."""
    interactor.begin_waiting.assert_called_once_with(EXPECTED_LABEL)
    interactor.end_waiting.assert_called_once_with()


def test_the_wait_brackets_the_completion_call(env: Any) -> None:
    order: list[str] = []
    service, mock_llm = _service(env)

    def _complete(**_kwargs: Any) -> POSIXPathMock:
        order.append("completion")
        return completion_response(PLAN_CONTENT)

    mock_llm.get_completion.side_effect = _complete

    interactor = env.get_mock_user_interactor()
    _record_wait_order(interactor, order)

    # Act
    _run_generation(service)

    # Assert: the region opens before the call and closes after it.
    assert order == ["begin", "completion", "end"]


def test_the_wait_label_names_the_responding_agent(env: Any) -> None:
    service, _ = _service(env)
    interactor = env.get_mock_user_interactor()

    # Act
    _run_generation(service)

    # Assert: the core owns the wording, the adapter owns how it is drawn.
    interactor.begin_waiting.assert_called_once_with(EXPECTED_LABEL)


def test_the_wait_ends_when_the_completion_raises(env: Any) -> None:
    service, mock_llm = _service(env)
    mock_llm.get_completion.side_effect = RuntimeError("primary endpoint unreachable")

    interactor = env.get_mock_user_interactor()

    # Act / Assert: the error reaches the caller unchanged.
    with pytest.raises(RuntimeError):
        _run_generation(service)

    # Assert: the region closed first, so the traceback cannot interleave with
    # the animation.
    _assert_single_wait(interactor)


def _arrange_full_turn(
    env: Any,
) -> tuple[PlanningService, POSIXPathMock, POSIXPathMock]:
    """Arrange one whole ``generate_plan`` turn over fully doubled ports.

    Returns the service, the LLM double, and the interactor, so a case arranges
    only the completion it needs and observes the surface the turn writes to.
    """
    service, mock_llm = _service(env)
    mock_llm.validate_config.return_value = []
    mock_llm.supports_pricing.return_value = True
    mock_llm.get_token_count.return_value = 1000
    mock_llm.get_context_window.return_value = 128000

    prompts = env.mock_port(IPromptManager)
    prompts.resolve_message.return_value = "ship it"
    prompts.resolve_agent_metadata.return_value = (AGENT, {}, "meta.yaml")
    prompts.fetch_system_prompt.return_value = "system"
    prompts.log_telemetry.return_value = 0.0
    env.mock_port(IGetContextUseCase).get_context.return_value = ProjectContext(
        header="H", content="C", scoped_paths={}
    )
    env.mock_port(IUserInteractor)
    return service, mock_llm, env.get_mock_user_interactor()


def _drive_turn(service: PlanningService) -> None:
    """Run one whole turn for the session named in ``TURN_DIR``."""
    service.generate_plan(user_message="ship it", turn_dir=TURN_DIR, context_files={})


def test_the_turn_header_states_the_turn_without_the_waiting_label(env: Any) -> None:
    service, _, interactor = _arrange_full_turn(env)

    # Act
    _drive_turn(service)

    # Assert: the header states the turn and its session only. Every mode
    # already names the persona once at startup, and the transient line — the
    # one surface a human watches live — keeps it, so the header restating it
    # only painted the same words twice.
    headers = [
        call[0][0]
        for call in interactor.display_message.call_args_list
        if "[02] demo" in call[0][0]
    ]
    assert len(headers) == 1
    assert "[02] demo[/cyan]" in headers[0]


def test_an_interrupted_wait_is_erased_on_the_thread_that_catches_it(env: Any) -> None:
    service, mock_llm, interactor = _arrange_full_turn(env)
    mock_llm.get_completion.side_effect = KeyboardInterrupt
    calling_thread = threading.current_thread()
    erased_on: list[threading.Thread] = []
    interactor.end_waiting.side_effect = lambda: erased_on.append(
        threading.current_thread()
    )

    # Act / Assert: the quit reaches the caller unchanged, so the boundary that
    # prints the notice still owns the wording.
    with pytest.raises(KeyboardInterrupt):
        _drive_turn(service)

    # Assert: the last erase runs here. A real quit unwinds this thread while
    # the worker stays blocked, so its own ``finally`` is unreachable and the
    # transient line would otherwise survive under the boundary notice.
    assert erased_on, "the interrupted wait must be erased"
    assert erased_on[-1] is calling_thread


def test_a_completed_wait_is_erased_exactly_once(env: Any) -> None:
    service, _, interactor = _arrange_full_turn(env)

    # Act
    _drive_turn(service)

    # Assert: the interrupt handler does not fire on a clean completion, so a
    # successful turn still owns exactly one erase.
    interactor.end_waiting.assert_called_once_with()


def test_a_retry_stays_inside_one_wait(env: Any) -> None:
    order: list[str] = []
    service, mock_llm = _service(env)

    empty_response = POSIXPathMock()
    empty_response.choices = []
    mock_llm.get_completion.side_effect = [
        empty_response,
        completion_response(PLAN_CONTENT),
    ]

    interactor = env.get_mock_user_interactor()
    _record_wait_order(interactor, order)

    # Act
    _run_generation(service)

    # Assert: one region covers every attempt, so the indicator never flickers
    # between the retry notice and the next completion.
    assert mock_llm.get_completion.call_count == 2
    assert order == ["begin", "end"]
    _assert_single_wait(interactor)


def _drive_held_turn(service: PlanningService) -> None:
    """Run one whole turn that asks for the plan-ready wait to be held."""
    service.generate_plan(
        user_message="ship it",
        turn_dir=TURN_DIR,
        context_files={},
        hold_wait=True,
    )


def test_a_held_successful_wait_stays_open_for_the_caller(env: Any) -> None:
    service, _, interactor = _arrange_full_turn(env)

    # Act
    _drive_held_turn(service)

    # Assert: the region opened, and the successful held generation left it
    # open so the caller can erase it once the plan is visible.
    interactor.begin_waiting.assert_called_once_with(EXPECTED_LABEL)
    interactor.end_waiting.assert_not_called()


def test_a_held_failure_erases_the_wait_before_the_error_propagates(env: Any) -> None:
    service, mock_llm, interactor = _arrange_full_turn(env)
    mock_llm.get_completion.side_effect = RuntimeError("endpoint unreachable")

    # Act / Assert: a failed turn has no header to wait for, so the region
    # closes first and the error reaches the caller unchanged.
    with pytest.raises(RuntimeError):
        _drive_held_turn(service)

    _assert_single_wait(interactor)


def test_a_held_interrupt_is_erased_on_the_thread_that_catches_it(env: Any) -> None:
    service, mock_llm, interactor = _arrange_full_turn(env)
    mock_llm.get_completion.side_effect = KeyboardInterrupt
    calling_thread = threading.current_thread()
    erased_on: list[threading.Thread] = []
    interactor.end_waiting.side_effect = lambda: erased_on.append(
        threading.current_thread()
    )

    # Act / Assert: a quit still erases the held region before the notice, and
    # the interrupt reaches the boundary unchanged.
    with pytest.raises(KeyboardInterrupt):
        _drive_held_turn(service)

    assert erased_on, "the interrupted held wait must be erased"
    assert erased_on[-1] is calling_thread
