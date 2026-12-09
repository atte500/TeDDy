"""Proof: one waiting region spans generation -> parse -> validate -> header.

The spinner-gap fix opens the waiting region once, keeps it open across the
plan's parse, its validation, and the header render, then erases it the instant
the plan becomes visible. The execution delegation that follows is told the plan
was already validated, so the redundant second pass disappears.

This probe reproduces that handoff with the REAL ``WaitingIndicator``,
``MarkdownPlanParser`` and ``PlanValidator`` and proves five behaviours:

  A. Success: one region opens, survives parse+validate+header, and is erased
     exactly once AFTER the header prints.
  B. The flag halves the validation budget: pre-validated runs one pass, the
     current unflagged path runs two.
  C. A cancelled planning return still erases the held region.
  D. A rejected plan still erases the held region.
  E. A generation failure erases the region before propagating unchanged.

Run:
    uv run python spikes/debug/spinner-plan-gap/04-plan-ready-wait-handoff-proof.py
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path

from rich.console import Console

from teddy_executor.adapters.outbound.console_waiting_indicator import (
    WaitingIndicator,
)
from teddy_executor.adapters.outbound.local_file_system_adapter import (
    LocalFileSystemAdapter,
)
from teddy_executor.core.services.edit_simulator import EditSimulator
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser
from teddy_executor.core.services.plan_validator import PlanValidator
from teddy_executor.core.services.validation_rules.edit import EditActionValidator

FENCE = "~" * 4
LABEL = "Waiting for Debugger to respond..."
TARGET = "target.py"

SOURCE = (
    "def handler_a(value):\n"
    "    return value\n"
    "\n"
    "def handler_b(value):\n"
    "    return value\n"
)

VALID_EDITS = [
    (
        "def handler_a(value):\n    return value",
        "def handler_a(value):\n    return value + 1",
    ),
    (
        "def handler_b(value):\n    return value",
        "def handler_b(value):\n    return value - 1",
    ),
]

MISSING_EDITS = [
    ("this text appears nowhere in the file\nsecond orphan line", "replacement"),
]


class FakeClock:
    """A monotonic clock the probe advances by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class RecordingLive:
    """Stands in for a rich ``Live`` region; records its lifecycle."""

    def __init__(self, get_renderable) -> None:
        self._get_renderable = get_renderable
        self.started = 0
        self.stopped = 0

    def start(self) -> None:
        self.started += 1

    def stop(self) -> None:
        self.stopped += 1

    def render_plain(self) -> str:
        return self._get_renderable().plain


class RecordingLiveFactory:
    """Builds one recording live region per fresh wait and keeps them."""

    def __init__(self) -> None:
        self.lives: list[RecordingLive] = []

    def __call__(self, console, get_renderable) -> RecordingLive:
        live = RecordingLive(get_renderable)
        self.lives.append(live)
        return live


class RecordingExitHooks:
    """Accepts the indicator's exit hooks without touching the interpreter."""

    def register(self, hook) -> None:
        pass

    def unregister(self, hook) -> None:
        pass


class StubConfig:
    """IConfigService stand-in: every key resolves to the caller's default."""

    def get_setting(self, key, default=None):
        return default


class RecordingInteractor:
    """Delegates the wait to the real indicator and records the call order."""

    def __init__(self, indicator: WaitingIndicator, order: list[str]) -> None:
        self._indicator = indicator
        self._order = order

    def begin_waiting(self, message: str) -> None:
        self._order.append("begin")
        self._indicator.begin(message)

    def end_waiting(self) -> None:
        self._order.append("end")
        self._indicator.end()


class CountingValidator:
    """Wraps the real PlanValidator and records every pass it runs."""

    def __init__(self, delegate: PlanValidator, order: list[str]) -> None:
        self._delegate = delegate
        self._order = order
        self.passes = 0

    def validate(self, plan, context_paths=None):
        self.passes += 1
        self._order.append("validate")
        return self._delegate.validate(plan, context_paths=context_paths)


class Harness:
    """One arm's real collaborators plus the recorded call order."""

    def __init__(self, workdir: Path) -> None:
        self.clock = FakeClock()
        self.factory = RecordingLiveFactory()
        self.order: list[str] = []
        self.indicator = WaitingIndicator(
            console=Console(file=io.StringIO(), force_terminal=True),
            live_factory=self.factory,
            exit_hooks=RecordingExitHooks(),
            monotonic=self.clock,
        )
        self.interactor = RecordingInteractor(self.indicator, self.order)
        file_system = LocalFileSystemAdapter(EditSimulator(), root_dir=str(workdir))
        file_system.write_file(TARGET, SOURCE)
        self.parser = MarkdownPlanParser()
        self.validator = CountingValidator(
            PlanValidator(
                file_system,
                validators=[EditActionValidator(file_system, StubConfig())],
            ),
            self.order,
        )
        session_dir = workdir / ".teddy" / "sessions" / "20260101_000000-proof" / "01"
        session_dir.mkdir(parents=True, exist_ok=True)
        self.plan_file = session_dir / "plan.md"
        self.plan_path = self.plan_file.as_posix()

    def write_plan(self, content: str) -> None:
        self.plan_file.write_text(content, encoding="utf-8", newline="")

    @property
    def region(self) -> RecordingLive:
        return self.factory.lives[0]


def build_plan_content(edits: list[tuple[str, str]]) -> str:
    blocks = []
    for index, (find, replace) in enumerate(edits):
        blocks.append(
            "### `EDIT`\n"
            f"- **File Path:** `{TARGET}`\n"
            f"- **Description:** edit {index}\n\n"
            "#### `FIND:`\n"
            f"{FENCE}\n{find}\n{FENCE}\n"
            "#### `REPLACE:`\n"
            f"{FENCE}\n{replace}\n{FENCE}\n\n"
        )
    header = (
        "# Proof Plan\n"
        "- **Agent:** Debugger\n"
        "- **Status:** Unresolved\n\n"
        "## Rationale\n"
        f"{FENCE}\nProbe plan for the wait handoff.\n{FENCE}\n\n"
        "## Action Plan\n\n"
    )
    return header + "".join(blocks)


def _generate(harness: Harness, produce):
    """The planner half: open the region, call the model, hold it open."""
    harness.interactor.begin_waiting(LABEL)
    try:
        content = produce()
        harness.order.append("completion")
    except Exception:
        harness.interactor.end_waiting()
        raise
    return content


def _delegate(harness: Harness, plan, pre_validated: bool) -> None:
    """The execution delegation: re-validates only when not told otherwise."""
    if not pre_validated:
        harness.validator.validate(plan)
    harness.order.append("delegate")


def _handle_turn(harness: Harness, produce, pre_validated: bool) -> str:
    """The funnel half: one ``try/finally`` owns the whole turn."""
    try:
        content = _generate(harness, produce)
        if content is None:
            return "cancelled"
        plan = harness.parser.parse(content, plan_path=harness.plan_path)
        harness.order.append("parse")
        errors = harness.validator.validate(
            plan, context_paths={"Session": [], "Turn": [TARGET]}
        )
        if errors:
            return "rejected"
        harness.clock.advance(2.0)
        harness.order.append("header")
        harness.interactor.end_waiting()
        _delegate(harness, plan, pre_validated)
        return "executed"
    finally:
        harness.interactor.end_waiting()


def _arm_single_pass(workdir: Path) -> list[tuple[str, bool]]:
    harness = Harness(workdir)
    content = build_plan_content(VALID_EDITS)
    harness.write_plan(content)

    def produce() -> str:
        harness.clock.advance(5.0)
        return content

    status = _handle_turn(harness, produce, pre_validated=True)
    region = harness.region
    expected = [
        "begin",
        "completion",
        "parse",
        "validate",
        "header",
        "end",
        "delegate",
        "end",
    ]
    return [
        ("A success arm executes the plan", status == "executed"),
        (
            "A one region spans the whole turn",
            region.started == 1 and len(harness.factory.lives) == 1,
        ),
        ("A region erased exactly once", region.stopped == 1),
        (
            "A erase follows the header",
            harness.order.index("header") < harness.order.index("end"),
        ),
        ("A call order is begin..header..end..delegate", harness.order == expected),
        ("A elapsed clock keeps counting to 7s", "7s" in region.render_plain()),
        ("A exactly one validation pass", harness.validator.passes == 1),
    ]


def _arm_double_pass(workdir: Path) -> list[tuple[str, bool]]:
    harness = Harness(workdir)
    content = build_plan_content(VALID_EDITS)
    harness.write_plan(content)

    def produce() -> str:
        harness.clock.advance(5.0)
        return content

    status = _handle_turn(harness, produce, pre_validated=False)
    return [
        ("B unflagged arm still executes", status == "executed"),
        ("B unflagged arm re-validates (two passes)", harness.validator.passes == 2),
    ]


def _arm_cancel(workdir: Path) -> list[tuple[str, bool]]:
    harness = Harness(workdir)
    harness.write_plan(build_plan_content(VALID_EDITS))

    def produce():
        return None

    status = _handle_turn(harness, produce, pre_validated=True)
    return [
        ("C cancellation returns without executing", status == "cancelled"),
        ("C held region erased by the funnel guard", harness.region.stopped == 1),
        ("C no header printed", "header" not in harness.order),
    ]


def _arm_reject(workdir: Path) -> list[tuple[str, bool]]:
    harness = Harness(workdir)
    content = build_plan_content(MISSING_EDITS)
    harness.write_plan(content)

    def produce() -> str:
        harness.clock.advance(5.0)
        return content

    status = _handle_turn(harness, produce, pre_validated=True)
    return [
        ("D rejected plan is reported", status == "rejected"),
        ("D held region erased by the funnel guard", harness.region.stopped == 1),
        ("D no header printed", "header" not in harness.order),
        ("D only the pre-flight pass ran", harness.validator.passes == 1),
    ]


def _arm_failure(workdir: Path) -> list[tuple[str, bool]]:
    harness = Harness(workdir)
    harness.write_plan(build_plan_content(VALID_EDITS))

    def produce():
        raise RuntimeError("provider unreachable")

    raised = False
    try:
        _handle_turn(harness, produce, pre_validated=True)
    except RuntimeError:
        raised = True
    return [
        ("E failure propagates unchanged", raised),
        ("E region erased before propagating", harness.region.stopped == 1),
        ("E no plan was parsed", "parse" not in harness.order),
    ]


def main() -> int:
    checks: list[tuple[str, bool]] = []
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        checks.extend(_arm_single_pass(workdir))
        checks.extend(_arm_double_pass(workdir))
        checks.extend(_arm_cancel(workdir))
        checks.extend(_arm_reject(workdir))
        checks.extend(_arm_failure(workdir))

    print("plan-ready wait handoff proof\n")
    for label, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {label}")

    failed = [label for label, ok in checks if not ok]
    if failed:
        print(f"\nRESULT: FAIL -- {len(failed)} check(s) failed.")
        return 1
    print(
        "\nRESULT: PASS -- one region spans generation -> parse -> validate -> "
        "header, is erased once when the plan is visible, every exit arm closes "
        "it, and the pre-validated delegation halves the validation budget."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
