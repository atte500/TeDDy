# Slice: Empty-Plan Generation Guard
- **Status:** In Progress
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [PlanningService](../../../architecture/core/services/planning_service.md)
- **Scope Slug:** `empty-plan-guard`

## Goal
Stop a session from persisting a zero-byte `plan.md` when a reasoning-class model returns empty completion content on every retry, by reporting exhausted generation as a loud `LlmApiError` instead of silently returning the empty string, so the user sees a clear error and can resume or switch models.

## Context
- `PlanningService._perform_generation_with_retry` resends the identical `messages` up to `llm.max_retries` (default 3) times, breaking only on non-blank content. On exhaustion it sets `completed = True` unconditionally and returns the last (possibly empty) `plan_content` without raising; `generate_plan` then writes that string to `plan.md`.
- `MarkdownPlanParser` rejects the empty file with `InvalidPlanError("Plan content cannot be empty.")`, so a generation failure surfaces as a misleading `Validation Failed` and the replan repeats against byte-identical context.
- Provider mechanism: on a reasoning-class model a response can carry a reasoning portion and no completion portion under `finish_reason: stop`, so `choices[0].message.content` is genuinely empty. With default temperature the retries are independent stochastic draws.
- The delta was proven in the now-deleted `spikes/debug/empty-plan-persist-replica/` sandbox (`PROOF OK`: production returned `""` after 3 all-empty attempts; the replica raised `LlmApiError` after 3; the recoverable path returned a later attempt's content in 2 calls). That spike and the case file were deleted in Cleanup per the user's instruction.
- `LlmApiError` is already imported and raised in `planning_service.py` (image fallback), so no new exception contract is introduced and the CLI's existing `_handle_startup_error` renders the raise as a clean `Error: <message>` with exit code 1.
- Blast radius (empirically 15 failures across 3 files when the raise was applied): 13 fixtures in `tests/suites/unit/core/services/test_planning_service.py` install a fresh `env.mock_port(ILlmClient)` whose `get_completion` returns a child mock with `choices` of length 0; `test_planning_service_logging.py::test_generate_plan_handles_zero_usage_gracefully` arranges a bare-string completion; `test_session_orchestrator_validation.py::test_session_orchestrator_validation_failure_read_already_in_context` drives an unarranged replanner `mock_llm`. Each must arrange a real completion via `tests/harness/setup/mocking.py::completion_response`.
- Ordering rationale: applying the Core raise first turns those 15 fixtures red. Pre-adapting them to a real completion is behavior-neutral (a real completion breaks the loop on attempt 1 under both the old and new code), so the suite stays green at every commit — the workflow's migrate -> change -> prune re-partitioning.

## Scenarios
> As a developer running a session, I want an unrecoverable empty plan to stop the session with a clear error instead of writing an empty `plan.md`, so that I can resume or switch models rather than debug a misleading validation failure.

```gherkin
Given an active session turn whose model returns reasoning-only (empty) completion content
And every configured retry returns empty content
When the turn plans its next step
Then the planning call raises an LlmApiError naming the attempt count
And no empty plan.md is written for that turn
And the CLI reports the failure as Error: <message> with exit code 1
```

## Edge Cases
- **All-empty streak**: If every attempt up to `llm.max_retries` returns empty or whitespace-only content, then raise `LlmApiError("LLM returned empty plan content after N attempt(s).")`, because an unrecoverable generation failure must never be persisted as a plan.
- **Recovered attempt**: If a later attempt returns non-blank content, then return that content unchanged and do not raise, because the retry loop exists to survive transient reasoning-only draws.
- **Whitespace-only content**: If an attempt returns whitespace-only content, then treat it as empty and keep retrying, because the parser rejects whitespace-only plans identically.
- **Cost accumulation**: If empty attempts are billed before a recovery, then the turn cost includes every billed attempt, because each completion is billed regardless of content.
- **Wait teardown on raise**: If the raise fires, then the waiting region is erased with `completed=False` in the `finally`, because the transient line must not survive the error.

## Key Unknowns
None — the delta is proven in the sandbox replica and the 15-fixture blast radius is confirmed by an empirical test run.

## Impact
1. `[MIGRATE]` `tests/suites/unit/core/services/test_planning_service.py` (13 fixtures), `tests/suites/unit/core/services/test_planning_service_logging.py` (`test_generate_plan_handles_zero_usage_gracefully`), and `tests/suites/integration/core/services/test_session_orchestrator_validation.py` (`test_session_orchestrator_validation_failure_read_already_in_context`) — arrange a real completion via `completion_response(...)` so they no longer ride the silent-empty return. Landed first so the suite stays green under both behaviors.
2. `[EXTEND]` `PlanningService._perform_generation_with_retry` — move `completed = True` into the success branch and raise the existing `LlmApiError` after the loop when no non-blank content was obtained. No signature change; `LlmApiError` already exists in this module.
3. `[PRUNE]` the silent-empty return (the unconditional `completed = True` after the loop) — replaced by the success-branch flag plus the explicit raise.
4. `[PRUNE]` `docs/project/debugging/empty-plan-persisted-instead-of-reattempt.md` and `spikes/debug/empty-plan-persist-replica/` — resolved artifacts deleted per the user's instruction.

## Deliverables
- [x] **Migration** - Pre-adapt the 15 fixtures named in Impact to arrange a real completion via `completion_response`, keeping the whole suite green under the current silent-empty behavior.
- [x] **Core** - Replace the silent-empty return with an explicit `LlmApiError` on exhaustion in `_perform_generation_with_retry`; update `test_planning_service_uses_configured_retries` to expect the raise and add a focused all-empty regression test; keep the full suite green.
- [x] **Cleanup** - Delete the resolved case file and spike folder; run `git grep` for stale references and resolve any that remain.

## Implementation Notes
- Deliverable order deviates from the template's canonical `... Core -> Migration ...` sequence: fixtures are migrated before the Core behavior change because applying the raise first breaks 15 fixtures. Pre-adapting them to a real completion is behavior-neutral and keeps every commit green (migrate -> change -> prune).
- Migration: each of the 13 `test_planning_service.py` fixtures now sets `env.get_service(ILlmClient).get_completion.return_value = completion_response("# Plan content")` immediately before its act call, so it arranges the same singleton instance the resolved `PlanningService` holds. The logging fixture arranges a structured completion via `completion_response("plan content")`, and the orchestrator-validation fixture arranges `get_token_count`/`get_context_window`/`get_completion_cost`/`get_completion` on its `mock_llm` so the transient replanner writes a real plan. Full suite green (3558 passed, 5 skipped) under the still-current silent-empty behavior.
- Core: `_perform_generation_with_retry` now sets `completed = True` only in the non-blank success branch and raises the already-imported `LlmApiError("LLM returned empty plan content after N attempt(s).")` after the loop when no attempt produced content. The raise fires before the `finally`, so `_close_wait` erases the wait region with `completed=False` on a failed turn. No signature change; `LlmApiError` is reused from the image-fallback path. `test_planning_service_uses_configured_retries` now wraps the call in `pytest.raises(LlmApiError)` and still asserts the configured 5 attempts; the new `test_an_exhausted_empty_streak_raises_instead_of_returning_an_empty_plan` pins the default 3 attempts and the message. Red confirmed `DID NOT RAISE` on both before the delta; Green passed 4 retry tests and 32 planning-service tests; full suite green (3559 passed, 5 skipped).
- Cleanup: deleted `docs/project/debugging/empty-plan-persisted-instead-of-reattempt.md` and `spikes/debug/empty-plan-persist-replica/` (both resolved), confirmed via `git grep` that no file outside this slice references either, and reworded this slice's proof note to past tense so no live link points at a deleted path. Full suite green (3559 passed, 5 skipped).

## Verification
1. **Regression guard:**
   Run `uv run pytest tests/suites/unit/core/services/test_planning_service_retries.py -q`.
   Verify all tests pass, including the all-empty regression asserting `LlmApiError` and the recoverable-path test returning a later attempt's content.
2. **Acquired artifacts removed:**
   Run `ls docs/project/debugging/ | grep -i empty-plan; ls spikes/debug/ | grep -i empty-plan`.
   Verify both commands print nothing.
3. **Live loud failure (where reproducible):**
   Point a session turn at a reasoning-class model or a stub that returns empty completion content on every retry.
   Verify the turn stops with `Error: LLM returned empty plan content after 3 attempt(s).` and that no zero-byte `plan.md` is written for that turn.
