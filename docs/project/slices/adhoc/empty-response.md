# Slice: Record Empty Model Responses as Validation Failures
- **Status:** In Progress
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [PlanningService](/docs/architecture/core/services/planning_service.md), [IConfigService](/docs/architecture/core/ports/outbound/config_service.md)
- **Scope Slug:** `empty-response`

## Goal
Record an empty model completion as a finalized validation-failure turn carrying a canonical hint, persist its billed cost, and auto-replan like any validation failure — while removing the empty-content retry loop and retiring the `plan.max_retries` config key.

## Context
- `PlanningService.generate_plan` currently retries an empty or whitespace-only completion `plan.max_retries + 1` times in `_perform_generation_with_retry`, re-sending identical messages each attempt. The "Empty response received (Attempt N/M)" notice is console-only and never reaches the model. On exhaustion it raises `LlmApiError` before `plan.md` is written and before `log_telemetry`/`update_meta`, so the turn leaves only `input.md`, resume reads it as EMPTY, and the billed cost of the attempts is discarded.
- `SessionLifecycleManager.trigger_replan` builds a plan-less failure report (`SessionReplanner.build_failure_report`), finalizes the turn with `is_validation_failure=True` (reading `turn_cost` from `meta.yaml`), transitions to the next turn, then calls `trigger_replan_turn` to plan it synchronously. `SessionOrchestrator._prepare_plan_parsing` already routes a missing `plan.md` through this with `original_plan_content=""`, so a plan-less failure report has an established precedent.
- `SessionPlanner.trigger_new_plan` and `SessionReplanner.trigger_replan_turn` are the only production callers of `generate_plan`. Both run inside the CLI turn loop (`_orchestrate_session_loop`), which continues after a validation-failure report and is bounded by `SessionLoopGuard` (`max_turns` / `max_cost`).
- `execution_report.md.j2` renders `validation_result` entries under `## Validation Errors:`; `finalize_turn` appends the report to the next turn's context before `trigger_replan_turn` plans, so the hint reaches the model on the replan turn through the usual route.
- Existing hint convention: `**Hint:** <sentence>` appended in validation messages (the structural parser hint reads "Parsing often fails due to improper Code Block Formatting.").
- Config surfaces: `core/domain/models/config_schema.py` (`PlanConfig.max_retries` + `_FieldSpec("plan.max_retries", …)`), `resources/config/config.yaml` (`plan.max_retries`), harness defaults/mocks, and architecture docs. `llm.max_retries` is the unrelated provider-transport key and stays.

## Scenarios
> As a TeDDy user, I want an empty model response recorded as a failed turn with actionable feedback so that I can see what happened, keep accurate cost, and let the session recover automatically.

```gherkin
Given a session turn whose LLM returns an empty completion
When the turn is planned
Then the turn's report.md records a validation failure containing the empty-response hint
And the turn's billed cost is persisted in meta.yaml
And the session automatically plans the next turn
```

```gherkin
Given an empty-response failure turn has been recorded
When the model returns a valid plan on the replan turn
Then the session executes that plan without a manual resume
```

## Edge Cases
- **Single attempt only**: If the model returns an empty or whitespace-only completion, then planning makes exactly one provider call (no retry), because the empty-content retry loop is removed.
- **Cost persisted before recording**: If the single attempt returns empty content but reports a cost, then `turn_cost` is written to the turn's `meta.yaml` before the failure is raised, because the failed turn must record what was billed.
- **Hint in report**: If an empty response is recorded, then `report.md`'s `## Validation Errors:` section contains the canonical hint, because the model reads it from the replan context.
- **Hedged observation plus directive**: The hint reads `Empty model response. **Hint:** This often happens due to exhausting the model's thinking budget. Focus on the highest-priority item only for this turn.` — an observation, not an asserted cause, matching the existing structural-hint style.
- **Failed-turn file set**: The failure report is finalized through the existing `trigger_replan` seam, so the failed turn folder holds `input.md`, `meta.yaml`, an empty `plan.md`, and `report.md`, and the turn resolves `COMPLETE_TURN` because `get_session_state` checks `report.md` before `plan.md`.
- **Empty plan.md keeps turn-context references valid**: Because `transition_to_next_turn` adds the finalized turn's `plan.md` and `report.md` paths to the next turn's `turn.context` without an existence check, the empty `plan.md` keeps that reference pointing at an existing file and renders as an empty `### Turn 1: Plan` block under Session History.
- **Console parity**: The empty response enters the same `trigger_replan` seam as any other validation failure, so the console prints the same "Validation failed... replanning" line; session-mode report output is silent (`silent=True`), so the hint reaches the model only through `report.md` context, not the console.
- **Nested replan generation also empty**: If `trigger_replan_turn`'s own generation returns empty, then it does not crash the session; it leaves the next turn with an empty `plan.md` and the CLI loop's next iteration retries planning under `SessionLoopGuard`.
- **Repeated attempts in one turn accumulate cost**: If more than one planning attempt lands in the same turn directory, then `meta.yaml`'s `turn_cost` sums them rather than overwriting, so cost stays honest.
- **Non-empty unaffected**: A non-empty completion still writes `plan.md` and keeps the image-rejection fallback behavior unchanged.
- **Retired key**: `plan.max_retries` no longer exists in the schema or template; `llm.max_retries` and the web-scraper retry settings remain untouched.
- **Existing configs keep loading**: An existing `.teddy/config.yaml` that still carries `plan.max_retries` loads without error, because `construct_app_config` ignores undeclared keys; no migration prompt or validation rejection is needed.

## Key Unknowns
None — all domain decisions were settled with the user, and the seams and contracts were verified by reading the codebase.

## Impact
1. `[NEW]` `EmptyModelResponseError(TeddyError)` in `core/domain/models/exceptions.py` — carries the canonical empty-response hint; the single source of the wording.
2. `[EXTEND]` `PlanningService.generate_plan` — remove the empty-content retry loop, keep one generation attempt, persist telemetry/meta cost for that attempt regardless of content, write `plan.md` for the single attempt (empty content included), and raise `EmptyModelResponseError` when the content is empty.
3. `[EXTEND]` `SessionLifecycleManager._handle_planning_and_execution` — catch `EmptyModelResponseError` from `trigger_new_plan` and route it through `trigger_replan` with `title="Empty Model Response"` and the hint error, returning the failure report so the CLI loop continues.
4. `[EXTEND]` `SessionReplanner.trigger_replan_turn` — tolerate a nested `EmptyModelResponseError`, leaving the next turn's plan empty for the loop to retry.
5. `[MIGRATE]` Config and docs — retire `plan.max_retries` from `config_schema.PlanConfig`, `_FieldSpec`, `resources/config/config.yaml`, harness defaults/mocks, tests, and architecture docs (`planning_service.md`, `config_service.md`, `litellm_adapter.md`). The only production surfaces producing the empty-response artifact are `SessionPlanner.trigger_new_plan` (session start/resume) and `SessionReplanner.trigger_replan_turn` (auto-replan), both migrated above.
6. `[PRUNE]` Retry-loop code and tests — delete the empty-content retry structure, the "Empty response received (Attempt…)" notice and its tests, and the retry-specific unit/acceptance cases.

## Deliverables
- [x] **Interface** - Add `EmptyModelResponseError(TeddyError)` in `core/domain/models/exceptions.py` whose message is the canonical empty-response hint.
- [x] **Harness** - Extend the shared `EmptyContentLitellmProvider` so it reports a configurable non-zero completion cost (the Wiring test asserts the persisted `turn_cost`). Do not remove the `plan.max_retries` harness answers yet: production `PlanningService` still reads `plan.max_retries` until Core, so removing them at this commit would raise `TypeError` in planning-driving tests.
- [x] **Wiring** - Drive an empty completion through the real `PlanningService` + `LiteLLMAdapter` and the session lifecycle: script a provider returning one empty completion (with cost) then a valid plan, run the CLI session loop over the real filesystem, and assert the recorded validation failure with the canonical hint in `report.md`, the persisted `turn_cost`, the empty `plan.md`, and the auto-replan turn executing. To connect the seam, reduce generation to a single attempt whose empty content is still persisted (`plan.md` + telemetry/meta cost written) before raising `EmptyModelResponseError`, and catch it in `SessionLifecycleManager._handle_planning_and_execution` to route through `trigger_replan(title="Empty Model Response", is_session=True)`. Add the scripted empty→valid provider double, replace `test_planning_retry_wiring.py`, and delete the superseded retry unit tests that pinned the removed loop.
- [x] **Core** - Harden the empty-response edge cases: make `SessionReplanner.trigger_replan_turn` tolerate a nested empty response (leaving the next turn's plan empty for the loop to retry); sum `turn_cost` across repeated planning attempts landing in the same turn directory instead of overwriting; confirm whitespace-only content is treated as empty and non-empty/image-fallback behavior is unchanged.
- [x] **Migration** - Retire `plan.max_retries` across schema, `_FieldSpec`, `resources/config/config.yaml`, harness answers (`tests/harness/setup/mocks.py`, `tests/harness/setup/test_environment.py`, and any factory seeding the retired key), tests, and architecture docs, leaving `llm.max_retries` intact.
- [x] **Cleanup** - Delete the remaining empty-content retry remnants — the "Empty response received (Attempt N/M)" console notice and its test — once the loop is gone.

## Implementation Notes
- Single-source the hint string as the exception's default message; do not restate it in templates, the replanner, or the lifecycle catch.
- The primary structural change is reordering `PlanningService` so `log_telemetry`/`update_meta` persist the attempt's cost and the empty `plan.md` is written before the empty-response raise; removing the retry loop reduces `_perform_generation_with_retry` to a single attempt.
- The lifecycle catch passes `title="Empty Model Response"` to `trigger_replan`; the default report title would otherwise be `Unknown Plan`.
- Plan-audit re-partition: the `plan.max_retries` harness answers are removed in Migration, not Harness, because real `PlanningService` tests read `int(get_setting("plan.max_retries"))` (no default) until the Core deliverable stops reading the key; removing them earlier would raise `TypeError` at the Harness commit.
- Interface delivered: `EmptyModelResponseError(TeddyError)` carries the canonical hint as the class attribute `DEFAULT_MESSAGE`, used as the `__init__` default argument so the wording is single-sourced; contract tests in `tests/suites/unit/core/domain/models/test_empty_model_response_error.py` pin hierarchy membership and the exact observation-plus-directive text.
- Harness delivered: `EmptyContentLitellmProvider(response_cost: float = 0.0)` threads the configured cost through `_empty_completion` into `_hidden_params["response_cost"]`; the default of `0.0` keeps the existing no-argument caller unchanged. `LiteLLMAdapter.get_completion_cost` reads that reported cost before any hydration or pricing recompute, so the Wiring test can assert a persisted `turn_cost` without a hydrated `model_cost`. Unit tests in `tests/suites/unit/test_llm_harness.py` pin both the default zero and the configured cost.
- Wiring delivered: `_perform_generation_with_retry` performs the single completion attempt (no `plan.max_retries` read, no retry notice) and keeps its name/parameters for the API-key contract test; `generate_plan` raises `EmptyModelResponseError` after telemetry, the empty `plan.md`, and `update_meta` persist the attempt so the failed turn records its billed cost; `SessionLifecycleManager._handle_planning_and_execution` catches it and routes through `trigger_replan(title="Empty Model Response", is_session=True)`. Acceptance test `tests/suites/acceptance/test_empty_response_wiring.py` drives `ScriptedLitellmProvider` (empty-with-cost, then valid plan) through the real CLI session loop; `test_planning_retry_wiring.py`, `test_planning_service_retries.py`, the waiting retry case, and the telemetry retried-cost case were deleted. Full suite: 3578 passed, 4 skipped.
- Core delivered: `SessionReplanner.trigger_replan_turn` catches `EmptyModelResponseError` and logs the tolerated failure at WARNING with no `exc_info` (compliant with `check_core_tolerated_tracebacks.py`), leaving the next turn's empty `plan.md` for the CLI loop to retry under `SessionLoopGuard`; `PromptManager.update_meta` accumulates `turn_cost` as `float(meta.get("turn_cost", 0.0)) + float(turn_cost)`, so repeated planning attempts in the same turn directory add their bill instead of overwriting; whitespace-only content is confirmed empty via `test_generate_plan_treats_whitespace_only_completion_as_empty`, and non-empty/image-fallback paths are untouched. Unit tests: `test_nested_empty_response_is_tolerated` (`test_session_replanner.py`), `test_update_meta_accumulates_turn_cost_in_same_turn_directory` (`test_prompt_manager.py`). Full suite: 3581 passed, 4 skipped.
- Migration delivered: retired `plan.max_retries` from `PlanConfig`, `_SCHEMA_FIELDS`, the bundled `resources/config/config.yaml`, the harness answers (`mock_config` fixture and `TestEnvironment._apply_config_defaults`), and the planning-driving test seeds (`test_persona_model_wiring.py`, `test_planning_model_precedence.py`, `test_planning_service_waiting.py`, `test_tui_token_count.py`), while `llm.max_retries` stays. `test_config_schema.py` now pins the retirement with `test_retired_plan_retry_key_is_no_longer_declared` (`is_declared_key` plus `hasattr(PlanConfig(), "max_retries")`) and `test_legacy_config_carrying_the_retired_plan_retry_key_still_loads` (`construct_app_config({"plan": {"max_retries": 5}}) == DEFAULT_APP_CONFIG`), proving an obsolete key is ignored. Docs updated in lockstep: `config_service.md` key table (parsed by the doc-sync test), `planning_service.md` (`empty_completion_records_then_raises` replaces `retry_on_empty`, single-attempt `waiting_bracket`, `EmptyModelResponseError` contract and exception, dependency wording, `_perform_generation_with_retry` operation), and `litellm_adapter.md` (dropped the regeneration-loop clause). Full suite: 3577 passed, 4 skipped.
- Cleanup delivered: removed the remaining empty-response retry remnants — the sample string and comment in `test_console_interactor_waiting.py` (now a neutral message for the still-live suspend/resume bracket), the `display_message` docstring parenthetical in `console_interactor.py`, the `presentation_console` "retry notices" wording in `console_waiting_indicator.py` and its component doc, the relabel comment in `test_console_waiting_indicator.py`, and the stale "retry loop" docstrings in `test_planning_service_waiting.py` and `test_planning_service_logging.py`; live retry loops (adapter retry budget, session claim retry) stay untouched. As-built docs: created `session_replanner.md` (linked from the Component Map) and updated `session_lifecycle_manager.md`, `prompt_manager.md`, `session_planner.md`, `planning_use_case.md`, and `session_orchestrator.md` for the empty-response catch, nested tolerance, and `turn_cost` accumulation. Full suite: 3577 passed, 4 skipped.

## Verification
1. **Config key retired:**
   Run `grep -n "max_retries" .teddy/config.yaml` in an initialized workspace.
   Verify output contains only the `llm.max_retries` line and no `plan.max_retries`.
2. **Empty response recorded with hint:**
   Trigger a session turn whose model returns an empty completion, then run `grep -n -A4 "Validation Errors" .teddy/sessions/*/01/report.md`.
   Verify the report header reads `# Execution Report: Empty Model Response`, the hint text (observation + directive) appears, and `.teddy/sessions/*/01/` holds `input.md`, `meta.yaml`, an empty `plan.md`, and `report.md`.
3. **Cost persisted:**
   Run `grep -n "turn_cost" .teddy/sessions/*/01/meta.yaml`.
   Verify a non-zero cost is recorded for the failed turn.
4. **Auto-replan continues:**
   Observe the CLI after the validation-failure notice.
   Confirm the session proceeds to plan the next turn without a manual resume.
