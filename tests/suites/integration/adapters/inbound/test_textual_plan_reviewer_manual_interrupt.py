"""Integration test: a hand-executed action drains an interrupt into INTERRUPTED.

Slice 00-57 (interrupt cluster), Adapter deliverable.

The TUI runs a hand-executed action on a worker thread while the shared
InterruptGuard is still in its WAITING phase. Without an EXECUTING bracket
around that dispatch, a press raises KeyboardInterrupt out of
``orchestrate_execution`` and no ActionLog is written at all. The bracket makes
the press drain instead, so the shell adapter kills the child and the action
records ActionStatus.INTERRUPTED, exactly like an in-flight yolo action.
"""

import asyncio
import time
from types import SimpleNamespace

import pytest

from teddy_executor.adapters.inbound.textual_plan_reviewer_execution import (
    orchestrate_execution,
)
from teddy_executor.core.domain.models.execution_report import ActionLog, ActionStatus
from teddy_executor.core.domain.models.plan import ActionData, Plan
from teddy_executor.core.utils.interrupt_guard import InterruptGuard, raise_interrupt
from tests.harness.setup.sigint_delivery import (
    SigintDeliveryMode,
    stub_sigint_delivery,
)


class _InterruptibleDispatcher:
    """Fake dispatcher that presses SIGINT mid-dispatch and reports the drain.

    Mirrors the shell adapter's poll: the press resolves against the guard's
    phase, so the action reports INTERRUPTED only when the drain flag was
    observable while executing.
    """

    def __init__(self, guard: InterruptGuard) -> None:
        self._guard = guard
        self.pressed = False

    def dispatch_and_execute(self, action: ActionData) -> ActionLog:
        assert not self.pressed, "the fake dispatcher must be pressed exactly once"
        self.pressed = True
        raise_interrupt()
        status = (
            ActionStatus.INTERRUPTED
            if self._guard.interrupted.is_set()
            else ActionStatus.SUCCESS
        )
        return ActionLog(status=status, action_type=action.type, params=action.params)


def _build_app(plan: Plan, guard: InterruptGuard) -> SimpleNamespace:
    """Minimal stand-in for ReviewerApp exposing only the execution seams."""
    return SimpleNamespace(
        INSTRUCTION_MARKER="<!-- marker -->",
        plan=plan,
        _action_dispatcher=_InterruptibleDispatcher(guard),
        _interrupt_guard=guard,
        _refresh_node=lambda node: None,
        refresh_bindings=lambda: None,
    )


def test_manual_execution_drains_an_interrupt_into_an_interrupted_log(monkeypatch):
    """A press during a hand-executed action records INTERRUPTED, not a crash."""
    # Arrange: route the simulated press to the handler installed at press time.
    delivered = stub_sigint_delivery(
        monkeypatch, mode=SigintDeliveryMode.ROUTE_TO_HANDLER
    )
    guard = InterruptGuard(monotonic=time.monotonic)
    guard.install()
    try:
        action = ActionData(type="EXECUTE", params={"command": "sleep 30"})
        plan = Plan(title="Manual", rationale="Test", actions=[action])
        app = _build_app(plan, guard)
        node = SimpleNamespace(data=action)

        # Act
        try:
            asyncio.run(orchestrate_execution(app, node, lambda a, act: None))
        except KeyboardInterrupt:
            pytest.fail(
                "the manual dispatch escaped as KeyboardInterrupt instead of "
                "draining through the guard's EXECUTING phase"
            )

        # Assert: the press drained while executing, so the action records it.
        assert len(delivered) == 1
        assert action.action_log is not None
        assert action.action_log.status is ActionStatus.INTERRUPTED
        assert guard.interrupted.is_set()
    finally:
        guard.restore()
