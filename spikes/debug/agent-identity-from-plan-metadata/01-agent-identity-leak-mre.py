"""MRE: a title-shaped plan header breaks the fallback prompt resolution.

Symptom observed in a live session::

    PromptManager: Failed to resolve system prompt for agent 'General Assistant' (searched None)

``SessionOrchestrator._gather_fallback_context`` derives the agent identity
from the plan's model-authored ``- **Agent:**`` header instead of the turn's
canonical ``meta.yaml`` record. The persona prompt offers the model two names
(``Agent Name: Assistant`` and ``Role: General Assistant.``), so a plan can
legitimately carry the role line. The lookup then misses, logs a warning whose
"searched" field is ``None`` by construction, returns an empty prompt, and
resolves the persona LLM overlay against a name no ``agents`` block can match.

The same code runs twice with one varying input — the plan header — so the
difference between the two runs is the proof. Before the fix the second run
reproduced the live symptom; after the fix in ``src/`` both runs converge,
because the plan header no longer decides the identity. This script now asserts
that convergence, and ``ORCHESTRATOR=replica`` re-runs it against the preserved
sandbox replica so the proof stays reproducible after the fix landed.

Run:
    uv run python spikes/debug/agent-identity-from-plan-metadata/01-agent-identity-leak-mre.py
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
from importlib import resources
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))

from teddy_executor.core.domain.models import ProjectContext
from teddy_executor.core.domain.models.config_schema import (
    resolve_agent_llm_overrides,
    resolve_effective_model,
)
from teddy_executor.core.services.prompt_manager import PromptManager

# ``ORCHESTRATOR=replica`` swaps in the sandbox replica carrying the candidate
# fix, so one script proves both the defect and the repair by re-running the
# same two cases against a different identity source.
ORCHESTRATOR = os.environ.get("ORCHESTRATOR", "production")
if ORCHESTRATOR == "replica":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from replica_session_orchestrator import SessionOrchestrator  # noqa: E402
else:
    from teddy_executor.core.services.session_orchestrator import (  # noqa: E402
        SessionOrchestrator,
    )

PERSONA_MODEL = "persona/cheap-model"
GLOBAL_MODEL = "global/default-model"
AGENTS_BLOCK = {"assistant": {"model": PERSONA_MODEL}}
CANONICAL_NAME = "Assistant"
PLAN_HEADER_NAME = "General Assistant"
TURN_META = {"agent_name": CANONICAL_NAME}
PROMPT_LOGGER = "teddy_executor.core.services.prompt_manager"


class _DiskFS:
    """Minimal filesystem port over ``pathlib`` for a temp workspace."""

    def path_exists(self, path: str) -> bool:
        return Path(path).exists()

    def list_directory(self, path: str) -> list[str]:
        return sorted(p.name for p in Path(path).iterdir() if p.is_file())

    def read_file(self, path: str) -> str:
        return Path(path).read_text(encoding="utf-8")

    def write_file(self, path: str, content: str) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


class _SessionStub:
    """Records the canonical identity the turn's ``meta.yaml`` holds."""

    def __init__(self, turn_meta: dict[str, Any]) -> None:
        self._turn_meta = turn_meta

    def resolve_context_paths(self, _plan_path: str) -> dict[str, list[str]]:
        return {}

    def load_turn_meta(self, _turn_dir: str) -> dict[str, Any]:
        return dict(self._turn_meta)


class _ConfigStub:
    def get_setting(self, key: str, default: Any = None) -> Any:
        if key == "agents":
            return AGENTS_BLOCK
        if key == "llm.model":
            return GLOBAL_MODEL
        return default


class _LlmStub:
    """Records every prompt it is asked to count and every model it resolves."""

    def __init__(self) -> None:
        self.counted_prompts: list[str] = []
        self.window_models: list[str] = []

    def get_context_window(self, model: str = "") -> int:
        self.window_models.append(model)
        return 128_000

    def get_text_token_count(self, text: str, model: str = "") -> int:
        self.counted_prompts.append(text)
        return len(text) // 4

    def supports_pricing(self, model: str = "") -> bool:
        return True


class _ContextStub:
    """Records the identity the context payload is assembled with."""

    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def get_context(self, **kwargs: Any) -> ProjectContext:
        self.kwargs = kwargs
        return ProjectContext(
            header="H", content="C", scoped_paths={}, agent_name=kwargs["agent_name"]
        )


class _LifecycleStub:
    """Deliberately has no ``get_agent_name``: the production guard is dead."""

    tee_active = False


def read_persona_prompt() -> str:
    root = resources.files("teddy_executor.resources")
    return root.joinpath("config", "prompts", "assistant.md").read_text(encoding="utf-8")


def build_workspace(root: Path, agent_header: str) -> Path:
    """Materialise a session turn whose plan declares ``agent_header``."""
    turn_dir = root / ".teddy" / "sessions" / "20260101_120000-demo" / "01"
    turn_dir.mkdir(parents=True)
    (turn_dir / "plan.md").write_text(
        f"- **Agent:** {agent_header}\n", encoding="utf-8"
    )
    prompts_dir = root / ".teddy" / "prompts"
    prompts_dir.mkdir(parents=True)
    (prompts_dir / "assistant.md").write_text(
        read_persona_prompt(), encoding="utf-8"
    )
    return turn_dir


class _Collector(logging.Handler):
    """Captures the records the prompt manager actually emits."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def run_case(root: Path, agent_header: str) -> dict[str, Any]:
    turn_dir = build_workspace(root, agent_header)
    llm = _LlmStub()
    context = _ContextStub()

    logger = logging.getLogger(PROMPT_LOGGER)
    collector = _Collector()
    logger.addHandler(collector)
    previous_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        orchestrator = SessionOrchestrator.__new__(SessionOrchestrator)
        orchestrator._session_service = _SessionStub(TURN_META)
        orchestrator._config_service = _ConfigStub()
        orchestrator._llm_client = llm
        orchestrator._context_service = context
        orchestrator._prompt_manager = PromptManager(file_system_manager=_DiskFS())
        orchestrator._lifecycle_manager = _LifecycleStub()
        project_context = orchestrator._gather_fallback_context(
            (turn_dir / "plan.md").as_posix()
        )
    finally:
        logger.removeHandler(collector)
        logger.setLevel(previous_level)

    return {
        "agent_header": agent_header,
        "warnings": [record.getMessage() for record in collector.records],
        "levels": [record.levelname for record in collector.records],
        "system_prompt": llm.counted_prompts[-1] if llm.counted_prompts else None,
        "effective_model": llm.window_models[-1] if llm.window_models else None,
        "context_agent_name": context.kwargs.get("agent_name"),
        "rendered_agent_name": getattr(project_context, "agent_name", None),
    }


def report(case: dict[str, Any]) -> None:
    prompt = case["system_prompt"] or ""
    print(f"  plan header    : {case['agent_header']!r}")
    print(f"  warning levels : {case['levels']}")
    print(f"  warnings       : {case['warnings']}")
    print(f"  system prompt  : {len(prompt)} chars")
    print(f"  effective model: {case['effective_model']!r}")
    print(f"  context agent  : {case['context_agent_name']!r}")
    print(f"  rendered agent : {case['rendered_agent_name']!r}")


def main() -> int:
    persona = read_persona_prompt()
    assert "Agent Name: Assistant" in persona, "persona lost its canonical name line"
    assert "Role: General Assistant." in persona, "persona lost its role line"

    print("The persona prompt offers the model two names:")
    for line in persona.splitlines():
        if line.startswith(("Agent Name:", "Role:")):
            print(f"  {line}")
    print()

    print("Persona overlay resolution, by identity:")
    for name in (CANONICAL_NAME, PLAN_HEADER_NAME):
        overlay = resolve_agent_llm_overrides(AGENTS_BLOCK, name)
        effective = resolve_effective_model(None, overlay.get("model"), GLOBAL_MODEL)
        print(
            f"  {name!r:<20} overlay={overlay!r:<38} effective model={effective!r}"
        )
    print()

    with tempfile.TemporaryDirectory() as tmp:
        control = run_case(Path(tmp) / "control", CANONICAL_NAME)
        bug = run_case(Path(tmp) / "bug", PLAN_HEADER_NAME)

    print("=== CONTROL: plan header matches the canonical meta.yaml identity ===")
    report(control)
    print()
    print("=== BUG: plan header carries the persona's Role line ===")
    report(bug)
    print()

    assert control["warnings"] == [], control["warnings"]
    assert control["system_prompt"], "control resolved no system prompt"
    assert control["effective_model"] == PERSONA_MODEL, control["effective_model"]
    assert control["rendered_agent_name"] == CANONICAL_NAME

    for case in (control, bug):
        assert case["warnings"] == [], case["warnings"]
        assert case["system_prompt"], "no system prompt resolved"
        assert case["effective_model"] == PERSONA_MODEL, case
        assert case["rendered_agent_name"] == CANONICAL_NAME, case

    print(f"FIX VERIFIED ({ORCHESTRATOR}): the plan header no longer decides identity")
    print("  both cases resolve the prompt, keep the persona overlay and")
    print("  report the canonical 'Assistant'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
