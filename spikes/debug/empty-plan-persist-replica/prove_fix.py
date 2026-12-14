"""Prove the raise-on-exhaustion fix against the sandbox replica.

The provider can return reasoning-only output (an empty ``message.content``)
with ``finish_reason: stop``. Production resends the same request and, on
exhaustion, returns the last empty string silently, so the empty plan is written
and then rejected by the parser as if it were a plan-quality failure. The
replica raises ``LlmApiError`` instead, so an unrecoverable generation failure is
reported as such and no empty plan is persisted.

Scenarios:
- Production, all-empty responses: returns "" after 3 attempts (the bug).
- Replica, all-empty responses: raises LlmApiError after 3 attempts (the fix).
- Both recover identically when a later attempt returns content (no regression).

Run: uv run python spikes/debug/empty-plan-persist-replica/prove_fix.py
"""

import importlib.util
from pathlib import Path

from teddy_executor.core.ports.outbound.llm_client import LlmApiError
from teddy_executor.core.services.planning_service import (
    PlanningService as ProductionPlanningService,
)


def _load_replica():
    replica_path = Path(__file__).with_name("planning_service_replica.py")
    spec = importlib.util.spec_from_file_location(
        "planning_service_replica", replica_path
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PlanningService


ReplicaPlanningService = _load_replica()


class _Message:
    def __init__(self, content):
        self.content = content


class _Choice:
    def __init__(self, content):
        self.message = _Message(content)


class _Response:
    def __init__(self, content):
        self.choices = [_Choice(content)]


class _FakeLlm:
    def __init__(self, contents):
        self._contents = list(contents)
        self.calls = 0

    def get_completion(self, **kwargs):
        self.calls += 1
        content = self._contents.pop(0) if self._contents else ""
        return _Response(content)

    def get_completion_cost(self, response, model_override=None):
        return 0.01


class _FakeConfig:
    def __init__(self, max_retries):
        self._max_retries = max_retries

    def get_setting(self, key, default=None):
        if key == "llm.max_retries":
            return self._max_retries
        return default


class _FakeUi:
    def begin_waiting(self, label):
        pass

    def display_message(self, message):
        pass

    def end_waiting(self):
        pass


class _FakePorts:
    def __init__(self, llm, max_retries):
        self.context = None
        self.llm = llm
        self.fs = None
        self.config = _FakeConfig(max_retries)
        self.prompts = None
        self.ui = _FakeUi()
        self.session_manager = None


def _run(service_cls, llm, max_retries=3):
    service = service_cls(_FakePorts(llm, max_retries))
    try:
        _response, plan_content, turn_cost = service._perform_generation_with_retry(
            messages=[{"role": "user", "content": "hello"}],
            model="test-model",
            agent_name="pathfinder",
        )
        return {
            "outcome": "returned",
            "plan_content": plan_content,
            "turn_cost": turn_cost,
            "calls": llm.calls,
        }
    except LlmApiError as exc:
        return {"outcome": "raised", "error": str(exc), "calls": llm.calls}


def main():
    # A: Production returns the last empty response silently after three
    #    attempts (the bug): an empty plan is never reported as a failure.
    production = _run(ProductionPlanningService, _FakeLlm(["", "", "", ""]))
    print(f"PRODUCTION (all-empty): {production}")
    assert production["outcome"] == "returned", production
    assert production["plan_content"] == "", production
    assert production["calls"] == 3, production

    # B: The replica raises instead of persisting the empty plan.
    replica = _run(ReplicaPlanningService, _FakeLlm(["", "", "", ""]))
    print(f"REPLICA    (all-empty): {replica}")
    assert replica["outcome"] == "raised", replica
    assert replica["calls"] == 3, replica

    # C: A later attempt that recovers is unchanged: both return its content in
    #    two calls, so the fix only touches an exhausted streak.
    recover = ["", "# Plan\nBody", ""]
    prod_recover = _run(ProductionPlanningService, _FakeLlm(recover))
    replica_recover = _run(ReplicaPlanningService, _FakeLlm(recover))
    print(f"PRODUCTION (recover): {prod_recover}")
    print(f"REPLICA    (recover): {replica_recover}")
    for result in (prod_recover, replica_recover):
        assert result["outcome"] == "returned", result
        assert result["plan_content"] == "# Plan\nBody", result
        assert result["calls"] == 2, result

    print("\nPROOF OK: production silently returns an empty plan after 3 attempts;")
    print("the replica raises LlmApiError and the recoverable path is unchanged.")


if __name__ == "__main__":
    main()
