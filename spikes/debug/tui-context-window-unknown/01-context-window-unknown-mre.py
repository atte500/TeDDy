"""MRE: the planner never hands the reviewer's DTO a context window.

Drives the real ``PlanningService.generate_plan`` from whichever module path is
passed on the command line, then renders the returned ``ProjectContext`` through
the real reviewer helper and reads the panel's own Context row.

Passing the production module and an edited replica to the same script makes the
comparison one variable: the planner under test.
"""

from __future__ import annotations

import argparse
import importlib.util
from types import SimpleNamespace
from typing import Any

from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
    populate_context_detail,
)
from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import CONTEXT_ROOT
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.domain.models.project_context import ProjectContext

# What the client port reports for the turn's model, and what the request costs.
WINDOW = 128_000
USED_TOKENS = 500


class Stub:
    """A minimal double: configured members answer, others record and return None."""

    def __init__(self, **behaviour: Any) -> None:
        object.__setattr__(self, "_behaviour", behaviour)
        object.__setattr__(self, "_calls", [])

    def __getattr__(self, name: str) -> Any:
        behaviour = object.__getattribute__(self, "_behaviour")
        if name in behaviour:
            return behaviour[name]

        def recorder(*args: Any, **kwargs: Any) -> None:
            object.__getattribute__(self, "_calls").append((name, args, kwargs))
            return None

        return recorder

    @property
    def calls(self) -> list[tuple[str, tuple, dict]]:
        return object.__getattribute__(self, "_calls")


class RecordingContextService:
    """Mirrors the seam's single forwarding hop into the DTO.

    ``IGetContextUseCase.get_context`` declares ``total_window: int = 0`` and
    ``ContextService`` forwards whatever it received straight into
    ``ProjectContext(total_window=...)``. This double therefore reports exactly
    the window the planner supplied, which is the whole question.
    """

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def get_context(self, **kwargs: Any) -> ProjectContext:
        self.calls.append(kwargs)
        return ProjectContext(
            header="# header",
            content="## body",
            agent_name=kwargs.get("agent_name", "Unknown"),
            system_prompt_tokens=kwargs.get("system_prompt_tokens", 0),
            content_tokens=1234,
            total_window=kwargs.get("total_window", 0),
            session_root=kwargs.get("session_root"),
            model_name=kwargs.get("model") or "Unknown",
            session_cost=kwargs.get("session_cost"),
        )


def load_planner(path: str) -> Any:
    """Load a planner module by path so production and replica differ by one file."""
    spec = importlib.util.spec_from_file_location("mre_planning_service", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load a module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.PlanningService


def build_ports(seam: RecordingContextService) -> PlanningPorts:
    """Assemble the planner from doubles, one of which is the seam under test."""
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="## Plan\n- ok"))]
    )
    llm = Stub(
        validate_config=lambda **kwargs: [],
        get_text_token_count=lambda text, model=None: 95,
        get_context_window=lambda model=None: WINDOW,
        supports_pricing=lambda model=None: True,
        get_token_count=lambda messages=None, model=None: USED_TOKENS,
        get_completion=lambda **kwargs: response,
        get_completion_cost=lambda response, model_override=None: 0.01,
        get_token_usage=lambda response: None,
    )
    config = Stub(
        get_setting=lambda key, default=None: {
            "agents": {},
            "llm.model": "vendor/known-model",
            "llm.max_retries": 3,
        }.get(key, default)
    )
    prompts = Stub(
        resolve_agent_metadata=lambda turn_path: ("developer", {}, "meta.yaml"),
        resolve_message=lambda message, turn_path: message,
        fetch_system_prompt=lambda agent_name, turn_path: "SYSTEM PROMPT",
        log_telemetry=lambda tokens, cost: 0.01,
        update_meta=lambda *args, **kwargs: None,
    )
    return PlanningPorts(
        context=seam,
        llm=llm,
        fs=Stub(write_file=lambda path, content: True),
        config=config,
        prompts=prompts,
        ui=Stub(),
        session_manager=Stub(resolve_context_paths=lambda plan_path: {"Default": []}),
    )


def context_row_value(pane: list[Any]) -> str | None:
    """Read the Context row's rendered value out of the populated detail pane.

    ``DetailItem`` stores its row in a ``data`` dict, the same shape the suite's
    ``read_detail_rows`` observer walks, so the row is read there rather than
    from bare attributes the widget never sets.
    """
    for item in pane:
        data = getattr(item, "data", None)
        if isinstance(data, dict) and data.get("key") == "Context":
            value = data.get("val")
            if isinstance(value, str):
                return value
    return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--planner", required=True, help="path to a planner module")
    args = parser.parse_args()

    seam = RecordingContextService()
    ports = build_ports(seam)
    service = load_planner(args.planner)(ports=ports)

    _, _, context = service.generate_plan(
        user_message="Test",
        turn_dir="/tmp/mre-context-window/01",
        context_files={"Default": []},
    )

    pane: list[Any] = []
    app = SimpleNamespace(project_context=context, _session_manager=None)
    populate_context_detail(app, pane, CONTEXT_ROOT)

    window = getattr(context, "total_window", None)
    row = context_row_value(pane)

    print(f"planner             : {args.planner}")
    print(f"seam kwargs         : {sorted(seam.calls[0])}")
    print(f"port reported window: {WINDOW}")
    print(f"dto total_window    : {window!r}")
    print(f"rendered Context row: {row!r}")

    resolved = isinstance(window, int) and window > 0 and bool(row) and "???" not in row
    print(
        "RESULT              :",
        "PASS - the panel states a real window"
        if resolved
        else "FAIL - the panel states the unknown-window sentinel",
    )
    return 0 if resolved else 1


if __name__ == "__main__":
    raise SystemExit(main())
