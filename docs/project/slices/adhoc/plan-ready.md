# Slice: Plan-Ready Wait and Single Validation Pass
- **Status:** Completed
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [`04-plan-ready-wait-handoff-proof.py`](../../../../spikes/debug/spinner-plan-gap/04-plan-ready-wait-handoff-proof.py)
- **Component Docs:** [PlanningService](../../../architecture/core/services/planning_service.md), [ExecutionOrchestrator](../../../architecture/core/services/execution_orchestrator.md), [SessionOrchestrator](../../../architecture/core/services/session_orchestrator.md), [SessionPlanner](../../../architecture/core/services/session_planner.md), [SessionLifecycleManager](../../../architecture/core/services/session_lifecycle_manager.md)
- **Scope Slug:** `plan-ready`

## Goal
A user waiting on a slow model sees the single transient wait line keep running until the plan header appears, and the plan is validated exactly once per turn instead of twice, removing the silent pause between the last spinner frame and the reviewer.

## Context
- `docs/project/debugging/spinner-stops-before-plan-ready.md` (Resolved) is the specification: the wait is owned by `PlanningService._perform_generation_with_retry`, whose `finally` erases it the instant the completion returns, so parsing, validation, and the header render unspinnered; EDIT validation dominates that window and scales with file size and repeated structural lines.
- `PlanningService._run_interruptible_generation` runs the planning phase on the `interruptible-call` daemon worker and erases the region on the thread that catches `KeyboardInterrupt` before re-raising.
- `IUserInteractor.begin_waiting`/`end_waiting` are display-only and unbalanced-safe: `end_waiting` must never raise and is a no-op without an open region, so closing a held region from the main thread is legal. `WaitingIndicator.begin` on a live region replaces the label and returns before resetting the elapsed anchor, and `WaitingIndicator._claim_live` claims a region under one lock.
- `container.py` binds `IRunPlanUseCase` to a `SessionOrchestrator` factory. `SessionOrchestrator._validate_plan_with_context` validates the plan, `_print_header_bar` renders the status line, and only then does the concrete `ExecutionOrchestrator.execute` validate the same pre-review plan again at full cost.
- `SessionReplanner.trigger_replan_turn` re-enters `generate_plan` from the validation-failure arm while an outer held region may still be open; the nested `begin` only relabels the live region and the nested completion's own erase closes it.
- `tests/suites/unit/core/services/test_planning_service_waiting.py` already pins the single bracket across a retry, the erase on completion failure, the quit-thread erase, and the contracted turn header.

## Scenarios

> As a user waiting on a slow model, I want the wait line to keep running until the plan is ready so that a long generation is distinguishable from a hung process.

```gherkin
Given a terminal session and a model whose plan touches a large file
When the plan is generated, parsed, and validated
Then the transient line keeps running through parsing and validation
And it disappears only when the plan header is printed
```

> As a user, I want the plan validated once per turn so that the reviewer opens as soon as the header appears.

```gherkin
Given a session turn whose plan passed the session orchestrator's validation
When the execution orchestrator receives it
Then it executes the plan without re-running the validator
And the header-to-reviewer pause collapses to one silent window instead of two
```

> As a user who quits during planning, I want the interrupt notice on a clean line.

```gherkin
Given a generation in flight that holds the wait region
When I press q or Ctrl+C
Then the transient line is erased before the notice prints
And the interrupt re-raises unchanged
```

## Edge Cases
- **Held completion**: If a held generation succeeds, then the region stays open for the caller, because the caller prints the plan before it may end.
- **Held failure**: If a held generation raises, then the region is erased before the error propagates, because a failed turn has no header to wait for.
- **Held interrupt**: If a quit lands during a held generation, then the catching thread erases the region and re-raises, and the funnel guard is a no-op.
- **Cancelled hold**: If planning yields no plan path, then the held region is erased before `CANCELLED` returns, because no execution follows to close it.
- **Planning exception**: If generation raises after the region opened, then the planner erases it and re-raises, because the funnel cannot distinguish a closed region from a leaked one.
- **Replan while held**: If validation fails while the region is held, then the replan's generation relabels the live region and its own completion closes it, so the elapsed clock does not restart and no region leaks.
- **Default callers**: If a caller omits the hold (the replanner and stateless/test callers), then the region erases exactly once at completion as today.
- **Pre-validated skip**: If `ExecutionOrchestrator.execute` is called with `pre_validated=True`, then the validator is not called; with the default it validates and raises on errors.
- **Reviewer edits**: If the reviewer returns a modified plan, then the skip remains safe because validation always runs before review, so the skipped pass would have derived the same verdict.
- **Stateless execute**: If no planning ran, then no held region exists and the header-time erase is a session-mode no-op.
- **Interrupted execute**: If the reviewer interrupts after the header, then the funnel guard sees an already-closed region and issues a no-op.

## Key Unknowns
- None. The case file proves the ordering, the timer continuity, the nested-replan relabel, and the verdict equality in `spikes/debug/spinner-plan-gap/04-plan-ready-wait-handoff-proof.py`.

## Impact
1. `[EXTEND]` `IPlanningUseCase.generate_plan` — keyword-only `hold_wait: bool = False`; additive, and the two production callers (`SessionPlanner`, `SessionReplanner`) keep their current call shape.
2. `[EXTEND]` `PlanningService.generate_plan` and its private generation chain — thread the flag; hold the region on success, erase on failure and interrupt.
3. `[EXTEND]` `ExecutionOrchestrator.execute` — `pre_validated: bool = False`; skip the in-service validation when the caller already validated.
4. `[MIGRATE]` `registries/infrastructure.py` — bind `IUserInteractor` at `punq.Scope.singleton` (documented exception: one process owns one terminal) so the planner, session planner, session orchestrator, and lifecycle funnel share one adapter and one `WaitingIndicator`; without it the cross-service `end_waiting()` is a no-op in production and the held region leaks.
5. `[MIGRATE]` `SessionPlanner.trigger_new_plan` — request the hold, and erase it on the cancelled and refused arms before returning.
6. `[MIGRATE]` `SessionOrchestrator.execute` — erase the held region immediately after `_print_header_bar` in session mode and delegate with `pre_validated=True`.
7. `[MIGRATE]` `SessionLifecycleManager._handle_planning_and_execution` — erase a held region when planning or execution raises, so a CANCELLED return or exception cannot leak the spinner.
8. `[MIGRATE]` Planning doubles and `SessionPlanner` caller tests — accept the additive keyword while preserving coverage.
9. `[MIGRATE]` Component docs — record the held-wait seam and the pre-validated delegation on the five changed components.

**Excluded from this slice:** `core/ports/outbound/user_interactor.py`, `adapters/outbound/console_waiting_indicator.py`, and `adapters/outbound/console_interactor.py` are unchanged; the hold relies on the existing unbalanced-safe contract and the indicator's relabel/claim behavior.

## Deliverables
- [x] **Interface** — Declare both additive seams: keyword-only `hold_wait: bool = False` on `IPlanningUseCase.generate_plan`, mirrored on `PlanningService.generate_plan` (accepted but ignored, so behavior is unchanged); and `pre_validated: bool = False` on `ExecutionOrchestrator.execute`, accepted but ignored. Every existing caller, double, and suite stays green.
- [x] **Core** — Honor the hold: a successful held generation leaves the region open for the caller, while a raised failure or an interrupt still erases it; the default still erases exactly once at completion.
- [x] **Core** — Honor `pre_validated` in `ExecutionOrchestrator.execute`: skip the validator when the caller records a passing verdict; the default validates and raises on errors as today.
- [x] **Wiring** — Share the interactor: bind `IUserInteractor` at `punq.Scope.singleton` with a documented exception (one process owns one terminal, mirroring `InterruptGuard` and `IQuitKeyListener`) and add a composition test proving the funnel's consumers resolve one shared instance, so the held region opened during planning is erased after the header by the same indicator instead of a no-op on a closed one.
- [x] **Migration** — Request and close the hold across the session funnel: the planner holds while its caller executes and erases on cancel or failure, the session orchestrator erases right after the header and delegates pre-validated, and the lifecycle funnel erases on an escaping exception; migrate doubles and caller tests to the additive keyword.
- [x] **Wiring** — Acceptance: a session turn records exactly one begin/end pair spanning generation through the printed header.
- [x] **Wiring** — Integration: a port-mediated run observes exactly one validator call, while a directly constructed `ExecutionOrchestrator` still validates.
- [x] **Cleanup** — As-built component docs for the five changed components and a sweep for stale references to the old close-at-completion and double-validation behavior.

## Implementation Notes
- **Pre-validated skip delivered:** `ExecutionOrchestrator.execute` gates the validator behind `if not pre_validated:` and the validate-and-raise body moved into a `_validate_or_raise` helper, which keeps `execute` under `max-complexity = 9` by removing the branch and offending-node comprehension. `pre_validated=True` skips the pass; the default still validates once and raises `InvalidPlanError` on any reported error. Regression coverage: `tests/suites/unit/core/services/test_execution_orchestrator_pre_validated.py`.
- **Core hold delivered:** `hold_wait` threads `generate_plan` → `_run_interruptible_generation` → `_run_planning_phase` → `_perform_generation_with_retry`; `completed` is set after the retry loop and the erase funnels through the `_close_wait` staticmethod, which closes unless a held generation succeeded. Held success leaves the region open for the caller, held failure and held interrupt erase before the error propagates, and default callers erase exactly once. `_close_wait` keeps the retry body under `max-complexity = 9`. Regression coverage: `tests/suites/unit/core/services/test_planning_service_waiting.py`.
- **Interface seam delivered:** `hold_wait: bool = False` is keyword-only on `IPlanningUseCase.generate_plan` and mirrored on `PlanningService.generate_plan`; `pre_validated: bool = False` is keyword-only on `ExecutionOrchestrator.execute`. All three are accepted but behaviorally inert in this commit, so every existing caller and double stays green. `tests/suites/unit/core/services/test_plan_ready_seams.py` pins the declarations by signature (keyword-only, default `False`).
- Deliverable order deviates from Interface → Harness → Wiring → Core to Interface → Core → Core → Migration → Wiring → Wiring → Cleanup because each wiring assertion fails until both honoring cores land (the hold and the pre-validated skip); the deviation keeps every commit green.
- The lifecycle funnel's leak guard is written as `except BaseException: end_waiting(); raise` rather than an unconditional `finally`, so a successful turn issues exactly one `end_waiting` port call and the one-region regression is distinguishable from a double close on an interactor double.
- The replan arm relies on the nested generation's own erase; the planner does not close a region a successful replan already closed.
- **Interactor scope defect (blocked the Migration):** `registries/infrastructure.py` bound `IUserInteractor` at `punq.Scope.transient`, and `container.py` resolves it independently for `PlanningPorts.ui` (:306), `SessionPlanner` (:388), `SessionPorts.user_interactor` (:409), and the `SessionOrchestrator` factory (:435). Each `ConsoleInteractorAdapter` builds its own private `WaitingIndicator`, so a held region opened by the planner (one instance) would never be erased by the orchestrator or funnel (different instances) — a no-op on a closed region that leaks the spinner under the printed header in production. The single-instance harness masked it. A prepended Wiring deliverable binds `IUserInteractor` as a singleton and proves identity before the Migration edits land.
- **Shared-interactor Wiring delivered (prerequisite):** `IUserInteractor` is bound at `punq.Scope.singleton` with a documented-exception comment in `registries/infrastructure.py` (one process owns one terminal, mirroring `InterruptGuard`/`IQuitKeyListener`), so the planner that opens the transient wait and the session orchestrator / lifecycle funnel that erase it after the header reach the SAME `ConsoleInteractorAdapter` and thus the SAME private `WaitingIndicator`. Under the previous transient scope each resolve built a fresh adapter with its own indicator, so the erase landed on a closed region and the held wait leaked under the printed header in production; the single-instance harness masked it. `ConsoleAskLoop` keeps only construction-time collaborators plus `_history`/`_active_editor_path`, so sharing one adapter across the funnel is process-wide-safe and its shared prompt history is desirable. Regression coverage: `test_container_shares_one_interactor_across_the_session_funnel` in `tests/suites/integration/core/services/test_container_wiring.py` resolves the real `create_container()` graph and asserts `IUserInteractor`, `PlanningPorts.ui`, and `SessionPorts.user_interactor` are one instance.
- **Migration delivered:** `SessionPlanner.trigger_new_plan` requests `hold_wait=True` and erases the held region on the `CANCELLED` arm (`plan_path is None`), because no execution follows to close it. `SessionOrchestrator.execute` calls `self._user_interactor.end_waiting()` immediately after `_print_header_bar` inside session mode and delegates with `pre_validated=True`, so the region spans generation -> parse -> validation -> header and the execution orchestrator skips the identical second validation pass. `SessionLifecycleManager._handle_planning_and_execution` adds `except BaseException: end_waiting(); raise` before its Tee `finally`, so a raise during planning or execution cannot leak the region (idempotent when the orchestrator already erased it after the header). With the singleton interactor every erase targets the same `WaitingIndicator`. All three edits are additive at the call boundary, so the existing caller tests stay green and no double migration was required; the acceptance/integration regression coverage follows in the Wiring deliverables.
- **Acceptance Wiring delivered:** `tests/suites/acceptance/test_plan_ready_wait.py` drives one full `-y` session turn in-process (`CliTestAdapter.run_start` over `TestEnvironment`), recording `begin_waiting`, `end_waiting`, and the LLM `get_completion` call into one ordered event list. It asserts exactly one begin/end pair with `begin < generate < end`, and that the `🟢 Wait Span` header reached stdout. Because the post-header `end_waiting()` is the only erase on a successful session turn, the single-end assertion fails (drops to 0) if that teardown is removed, giving the guard teeth; the test passed on first run because the hold + post-header erase landed in earlier deliverables.
- **Integration Wiring delivered:** `tests/suites/integration/core/services/test_port_mediated_validation.py` pins the port-mediated single-pass invariant the unit suite only covered on the directly-constructed arm. It registers ONE counting `IPlanValidator` before resolving `IRunPlanUseCase`, so the real `SessionOrchestrator` (production binding) and its inner `ExecutionOrchestrator` share it; a single port-mediated `execute` then records exactly one `validate` call, proving the `pre_validated=True` delegation skipped the redundant second pass (a broken forwarding would surface as two). The second test builds a direct `ExecutionOrchestrator` over a spec-bound validator and confirms the default still validates once. Both passed on first run because the `pre_validated` skip (`91123f35`) and the forwarding (`663feaf6`) already landed; the guard's teeth come from the port-mediated count rising to 2 were the forwarding removed.
- **Cleanup delivered:** Brought the as-built component docs current for the plan-ready fix. `planning_service.md` records the `hold_wait` chain (`generate_plan` → `_run_interruptible_generation` → `_run_planning_phase` → `_perform_generation_with_retry`), the `_close_wait` funnel that erases unless a held generation succeeded, and a rewritten `waiting_bracket` invariant (no longer "the wait always ends"). `session_orchestrator.md` records the post-header `end_waiting()` erase and the `pre_validated=True` delegation through `pre_validated_delegation` and `wait_erased_after_header` invariants. `execution_orchestrator.md`, `session_lifecycle_manager.md`, and `session_planner.md` were updated in the prior pass, and the missing inbound-port page `planning_use_case.md` was created (Status `Implemented`) so its existing Component Map link now resolves. The stale sweep over `docs/architecture/` found no residual close-at-completion or double-validation claim; the case file and this slice keep the old wording as historical records by design.
- **Verification (slice completion):** The quality audit found no skeleton, stub, or production double in the touched services. The one `raise NotImplementedError` flagged by the broad grep is a legitimate pre-existing guard: `ExecutionOrchestrator.resume` rejects session resumption because the stateless orchestrator owns no session state (`SessionOrchestrator` wraps it for sessions), introduced in `38a8bc84`; the remaining `NotImplementedError` raises are `@abstractmethod` port bodies and `action_factory`'s missing-`execute` guard, not stubs. `hold_wait` and `pre_validated` are each defined once and reached only by their intended callers plus the tests that pin them; `_close_wait` and `_validate_or_raise` have live callers; every `begin_waiting`/`end_waiting` site is accounted for; and the `planning_use_case.md` Component Map link resolves. Tracked debts stay tracked (`cli_helpers.execute_valid_plan` under Milestone 05, mid-logic `TEDDY_DEBUG` reads under Milestone 07), not widened into this slice. All Acceptance, Integration, and Unit tests pass (3217 passed, 5 skipped). Slice complete.

## Verification
1. **Wait continuity:**
   Run `uv run teddy start -m "plan a small refactor"` against a slow or local model.
   Confirm the transient line keeps running through parsing and validation and disappears exactly when the `🟢 <title>` header prints.
2. **Single validation pass:**
   Run a session turn whose plan contains an EDIT on a large file.
   Confirm the reviewer opens immediately after the header with no second silent pause.
3. **Interrupt teardown:**
   Start a long generation and press `q`, then `Ctrl+C` on a second run.
   Confirm the interrupt notice starts on its own line and no spinner frame survives.
4. **Elapsed continuity:**
   Confirm the elapsed field keeps counting across the hold and is not reset when the header prints.
