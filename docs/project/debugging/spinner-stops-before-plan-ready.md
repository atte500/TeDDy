# Bug: Waiting Indicator Stops Before the Plan Is Ready
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
In an interactive session the transient wait line `Waiting for <Agent> to respond...` disappears, then the terminal sits idle for a perceptible beat before the plan's status line (`🟢 <title>`) and the reviewer appear. The gap sits between the LLM completion returning and the parsed/validated plan being rendered.

Minimal reproduction: `spikes/debug/spinner-plan-gap/01-spinner-plan-gap-mre.py` times the unspinnered work — parse plus the validation passes — against real production objects and scales the edited file, reproducing the silent tail without needing a live model call.

## Context & Scope
### Regressing Delta
Not a regression but a structural ordering: the wait line is torn down in `PlanningService._perform_generation_with_retry`'s `finally` (`src/teddy_executor/core/services/planning_service.py:301`) immediately after `get_completion` returns, while parsing and validation run later inside `SessionOrchestrator.execute`.

### Environmental Triggers
Session mode (`plan_path` inside `.teddy/sessions/<name>/<turn>/plan.md`). Cost is expected to scale with the number of plan actions and the size of files touched by EDIT actions.

### Ruled Out
- LLM latency: the wait line is erased only after `get_completion` returns.
- Waiting-indicator plumbing: `ConsoleInteractor.begin_waiting`/`end_waiting` delegate directly to `ConsoleWaitingIndicator`, and one wait spans every retry attempt.
- Parsing cost: `MarkdownPlanParser` stays under 1 ms even for a 3000-line file with five EDIT actions (`spikes/debug/spinner-plan-gap/01-spinner-plan-gap-mre.py`).
- Thread parallelism as a speedup: the matcher is CPU-bound `difflib` (`SequenceMatcher` plus pure-Python candidate loops), so validating concurrently under the GIL cannot reduce wall-clock time.
- Cross-thread teardown as a blocker for the hold: `WaitingIndicator._claim_live` clears `_live` under a lock, so the worker's `finally` and a main-thread teardown cannot stop the same region twice; the quit arm already erases from the calling thread, and `test_planning_service_waiting.py` asserts exactly that.

## Diagnostic Analysis
### Causal Model
Verified statement ordering for one interactive session turn:
1. `SessionLifecycleManager._handle_planning_and_execution` calls `SessionPlanner.trigger_new_plan`, which calls `PlanningService.generate_plan`.
2. `generate_plan` runs `_run_interruptible_generation` on a worker. The worker calls `_perform_generation_with_retry`, which calls `interactor.begin_waiting(...)`, runs the completion retry loop, and calls `interactor.end_waiting()` in `finally`.
3. Back on the calling thread, `generate_plan` persists `plan.md` and telemetry metadata.
4. `_handle_planning_and_execution` calls `SessionOrchestrator.execute(plan_path=...)`.
5. `SessionOrchestrator.execute` calls `_prepare_plan_parsing`, which reads and parses `plan.md` with `MarkdownPlanParser` (mistletoe AST).
6. `_validate_plan_with_context` calls `PlanValidator.validate(plan, context_paths=...)` (per-action strategy loop).
7. `_print_header_bar` prints the status line.
8. `_execution_orchestrator.execute(plan=plan, ...)` reaches `ExecutionOrchestrator.execute`, which validates the same plan a second time (`self._plan_validator.validate(plan)`, no context paths), then opens the reviewer.

Steps 5-7 run with the wait line already erased, producing the first silent window (parse + first validation). Step 7 prints the header, then step 8 repeats step 6's work before the reviewer opens, producing a second silent window. Because `IRunPlanUseCase` is bound to a `SessionOrchestrator` factory (`container.py`), steps 5-8 run identically for the stateless CLI `execute` path and for a session turn; the duplicate validation is redundant on every port-mediated call, not only in sessions.

### Discrepancies
- [x] The wait indicator is erased before the plan is parsed, validated, and rendered, so the user sees a silent gap (Resolved: the wait is scoped to the LLM call, so parse + first validation run unspinnered; measured silent tail 27 ms / 167 ms / 848 ms for 1 EDIT on 500 lines, 1 EDIT on 3000 lines, and 5 EDITs on 3000 lines). The fix keeps one wait region open across parse + validation and erases it once the header is printed.
- [x] A plan is validated twice per turn (Resolved: both call shapes return byte-identical verdicts on clean and genuinely failing plans, so the full-cost second pass re-derives the first pass's verdict). `IRunPlanUseCase` binds to `SessionOrchestrator`, which validates in `_validate_plan_with_context` and only then delegates to `ExecutionOrchestrator.execute`; the duplicate is therefore redundant on every port-mediated call. It is skipped via an explicit `pre_validated` signal whose default stays `False`, so a direct/test caller of `ExecutionOrchestrator` still validates.
- [x] `ExecutionOrchestrator`'s validation pass receives no `context_paths` (Resolved: no behavioral divergence — every active validator accepts the parameter for signature compatibility and ignores it).
- [x] The plan header bar prints BEFORE `ExecutionOrchestrator` runs its duplicate validation, opening a second silent window (Resolved: removing the duplicate collapses this window; keeping the wait open until the header means the plan is visible the instant the spinner clears).

### Investigation History
1. Grepped for the waiting-indicator lifecycle and parse/validate call sites; found `begin_waiting` at planning_service.py:273 and `end_waiting` at :301 inside the retry helper, and parsing/validation in the orchestrators. This localized the gap to the code between generation and header rendering.
2. Read `planning_service.py`, `session_lifecycle_manager.py`, `session_orchestrator.py`, `execution_orchestrator.py`, `session_planner.py`, `markdown_plan_parser.py`, `plan_validator.py`, `cli_helpers.py`, and `validation_rules/edit.py`; observed that the wait spans only the LLM calls and that the session path validates twice.
3. Measured the tail with `spikes/debug/spinner-plan-gap/01-spinner-plan-gap-mre.py`: parse is 0.3-0.9 ms and irrelevant, while EDIT validation dominates (84 ms per EDIT on a 3000-line file, 432 ms for five EDITs) and scales with file size and repeated structural lines; the duplicate pass costs the same as the first (`val2 ≈ val1`).
4. Proved verdict equality between the two validation call shapes with `spikes/debug/spinner-plan-gap/02-plan-ready-wait-proof.py`, including a corrected genuine-failure case that rejects the plan; the second pass costs the same as the first (`dup ≈ val1`).
5. Read the orchestration bodies to place the fix seam: `SessionLifecycleManager._handle_planning_and_execution` runs `trigger_new_plan` then `orchestrator.execute` in one function whose only `finally` disposes the Tee (it owns no wait); `generate_plan` has exactly two production callers (`SessionPlanner.trigger_new_plan`, `SessionReplanner.trigger_replan_turn`); the replan path returns without entering the orchestrator, so a planning-side wait hold must default closed and be leak-guarded.
6. Proved timer continuity against the real `WaitingIndicator` with `spikes/debug/spinner-plan-gap/03-waiting-timer-continuity.py`: relabeling an already-open region keeps the elapsed clock counting (5s → 7s), while `end` then `begin` resets it to 0s. This forces the fix to span generation → parse → validate → header with a single open region.
7. Settled the dedup scope: `container.py` binds `IRunPlanUseCase` to a `SessionOrchestrator` factory (handed the concrete `ExecutionOrchestrator`), so every port-mediated call validates in `SessionOrchestrator` before delegating. The duplicate pass is therefore redundant universally and must be skipped via an explicit `pre_validated` flag rather than removed outright. The same sweep found `cli_helpers.execute_valid_plan` has no callers (dead code carrying a stray `print(..., file=sys.stderr)`), recorded as debt.
8. Settled the hold's thread model: `run_interruptible` runs the planning phase on a daemon worker the main thread polls, so `begin_waiting`/`end_waiting` execute on that worker; `WaitingIndicator._teardown` claims the open region under `_lock` and documents the worker's `finally` and the quit-receiving thread as its two reachable callers, and `tests/suites/unit/core/services/test_planning_service_waiting.py` asserts the interrupted wait is erased on the calling thread. Closing a held region from the main thread therefore needs no ownership change. The same sweep measured mid-logic `TEDDY_DEBUG` reads at roughly eight sites across three core services and several adapters, which makes a dedicated lint premature and the cleanup a scheduled item.
9. Proved the fixed ordering end to end with `spikes/debug/spinner-plan-gap/04-plan-ready-wait-handoff-proof.py`, driving the real `WaitingIndicator` (recording live region, fake clock), the real `MarkdownPlanParser`, and the real `PlanValidator` with a counting wrapper: one region spans generation → parse → validate → header with the elapsed clock preserved (5s → 7s), it is erased exactly once after the header, all three non-success arms (cancellation, rejection, generation failure) close it through the funnel guard, and a pre-validated delegation runs one validation pass where the unflagged path runs two. All nineteen checks pass. The two same-shape orchestration halves are modelled in the probe rather than imported, because the hold seam does not exist in `src/` yet.

## Solution
### Root Cause
The waiting indicator is owned by `PlanningService._perform_generation_with_retry`, which erases it in a `finally` the instant the LLM call returns — before the plan is parsed, validated, and rendered. The perceptible pause is that unspinnered work, dominated by EDIT validation (84 ms per EDIT on a 3000-line file; 848 ms for five EDITs), and it is only intermittently visible because the cost scales with file size and with repeated structural lines. A redundant second validation pass in `ExecutionOrchestrator.execute` — reached only after `SessionOrchestrator` already validated the same plan — adds a second silent window at full cost. Parsing is sub-millisecond and not a factor.

The fix has two parts, both proven in the sandbox (NOT applied to `src/`; the change spans multiple files and needs Developer implementation):
1. Keep ONE `WaitingIndicator` region open across generation → parse → first validation, and erase it exactly when the header prints (plan visible). A single open region preserves the elapsed timer; a close-then-reopen resets it, so it must never close early. The funnel's `finally` and the planner's non-session/replan paths must close any held region, so a CANCELLED or replan return cannot leak a spinner.
2. Skip the redundant validation in `ExecutionOrchestrator.execute` via an explicit `pre_validated` flag that `SessionOrchestrator` sets, keeping `pre_validated=False` as the default for direct/test callers. Both call shapes were proven to return byte-identical verdicts, so this halves the validation cost without changing any verdict.

Sandbox evidence: `spikes/debug/spinner-plan-gap/01-spinner-plan-gap-mre.py` (magnitude and scaling), `02-plan-ready-wait-proof.py` (dedup verdict equality and cost, including a genuine rejection), `03-waiting-timer-continuity.py` (single-region timer continuity on the real indicator), `04-plan-ready-wait-handoff-proof.py` (the full ordering: one region across generation → parse → validate → header, erased once after the header, every exit arm guarded by the funnel, and one validation pass under the flag versus two unflagged).

### Affected Components
- `src/teddy_executor/core/services/planning_service.py`: `generate_plan` / `_perform_generation_with_retry` must optionally leave the wait region open (a hold) instead of erasing it, and must still erase it when generation fails; the caller owns closing a held region. The wait currently begins and ends on the interruptible worker, but `WaitingIndicator._teardown` claims the region under `_lock` and is documented as reachable from both the worker's `finally` and the thread that receives a quit — a path the quit arm already exercises and the waiting test asserts — so closing a held region from the main thread is supported and `begin`/`end` need no ownership change.
- `src/teddy_executor/core/services/session_planner.py`: `trigger_new_plan` requests the hold, because its caller executes next.
- `src/teddy_executor/core/services/session_orchestrator.py`: erase the held wait right after `_print_header_bar`; pass `pre_validated=True` to `ExecutionOrchestrator.execute`.
- `src/teddy_executor/core/services/execution_orchestrator.py`: add `pre_validated: bool = False` to `execute` and skip `self._plan_validator.validate(plan)` when set. The default keeps direct/test callers validating.
- `src/teddy_executor/core/services/session_lifecycle_manager.py`: `_handle_planning_and_execution` closes any held wait in its `finally` (idempotent no-op otherwise), so a CANCELLED return or exception cannot leak a spinner.
- `src/teddy_executor/core/ports/outbound/user_interactor.py`: no contract change; the fix relies on the existing unbalanced-safe `begin_waiting`/`end_waiting` guarantee.
- Tests: add regression coverage that one begin/end pair spans generation through the header, and that a validator spy observes exactly one `validate` call for a port-mediated run while a direct `ExecutionOrchestrator` construction still validates.
- Debt (out of scope, tracked in milestones): `src/teddy_executor/adapters/inbound/cli_helpers.py::execute_valid_plan` is dead code carrying a stray stderr `print`, already tracked as Milestone 05's dead-code requirement. Mid-logic `os.environ` reads — roughly eight `TEDDY_DEBUG` sites across `validation_rules/edit.py`, `validation_rules/edit_matcher.py`, `core/services/markdown_plan_parser.py`, and several adapters, plus `TEDDY_TESTING`/`LITELLM_LOG`/`PYTEST_CURRENT_TEST` branches — violate the composition-root-toggle rule broadly enough that a dedicated lint is premature; the cleanup belongs in Milestone 07's runtime-reliability scope.
