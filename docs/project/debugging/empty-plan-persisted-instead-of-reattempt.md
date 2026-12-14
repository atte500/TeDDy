# Bug: Empty Plan Persisted and Validated Instead of Reattempted
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
Expected: when the LLM returns empty plan content, the session reattempts generation until it obtains a non-empty plan, and never persists an empty `plan.md`.

Actual: occasionally a turn's `plan.md` is written as a zero-byte file. The orchestrator then parses it, the parser raises `InvalidPlanError("Plan content cannot be empty.")`, and the turn ends with a `Validation Failed` report (session `20261214_132752-currently-widespread-issues-macos-runner`, turn `21`). The underlying LLM call itself completed normally (`finish_reason: stop`).

## Context & Scope
### Regressing Delta
The definitive delta is the silent-empty return in `PlanningService._perform_generation_with_retry` (`src/teddy_executor/core/services/planning_service.py`): after the `for attempt in range(max_retries)` loop it sets `completed = True` and returns the last (possibly empty) `plan_content` without raising, and `PlanningService.generate_plan` writes that string to `plan.md` unconditionally. A `git log -S "Empty response received"` search surfaced only `77524fe8` (a mixed test/service commit) and could not pin the exact introducing change; the unconditional `completed = True` return is the definitive code location regardless of when it was introduced.

### Environmental Triggers
Session mode (a `.teddy/sessions/...` turn with a `meta.yaml`). Observed on model `openrouter/~deepseek/deepseek-flash-latest` (actual `deepseek/deepseek-v4.1-flash-1017`) via OpenRouter. Intermittent: other turns in the same session produced valid plans. Provider-side (OpenRouter) logs show the empty responses carry a **reasoning portion and no completion portion** — the model emitted chain-of-thought and no final answer, with `finish_reason: stop`. Both observed zero-byte plans occurred at the largest context in the dataset (~88k prompt tokens).

### Ruled Out
- Emptiness-criterion mismatch between the retry loop (`plan_content.strip()`) and the parser (`normalized_content.rstrip()`): both treat whitespace-only content as empty.
- `max_retries` resolving to 1 by default: the default is 3.

## Diagnostic Analysis
### Causal Model
Verified observations so far:
1. `PlanningService._perform_generation_with_retry` loops `max_retries` (default 3) times, resending the identical `messages`, and breaks only when `plan_content.strip()` is truthy.
2. On exhaustion the loop sets `completed = True` and returns the last (empty) `plan_content` and accumulated `turn_cost` without raising.
3. `PlanningService.generate_plan` writes `plan_content` to `plan.md` unconditionally.
4. `MarkdownPlanParser._normalize_plan_content` raises `InvalidPlanError("Plan content cannot be empty.")` on empty content.
5. In session mode the orchestrator's parse-failure branch emits `errors=[f"Structural error: {str(e)}"]` and writes the turn's `Validation Failed` report.
6. Provider-side (OpenRouter) logs for the failing turns show the response carries a **reasoning portion and no completion portion**: the model spent its output in the reasoning channel and emitted no final answer under `finish_reason: stop`, so `choices[0].message.content` is genuinely empty.
7. With no `temperature` set, the provider default applies (typically > 0), so the three retries are independent stochastic draws; turns 21/22 landing empty three times is three reasoning-only draws, not one cached body replayed.
8. The adapter sends no reasoning/sampling parameter and never inspects `finish_reason`, and the `llm` config block passes arbitrary keys straight to litellm, so the only provider-side lever is the reasoning control (a config experiment); the only defensible in-code guarantee is to raise on exhaustion rather than persist the empty.

### Discrepancies
- [x] Expected a reattempt (or a loud failure) on empty content; observed an empty `plan.md` persisted and then rejected by the parser. (Resolved: the in-turn loop exhausts its identical resends, then returns the empty string silently; `generate_plan` writes it unconditionally, so the parser—not a generation guard—rejects it.)
- [x] Retry loop returns empty silently on exhaustion (Failure Transparency violation). (Resolved: `completed = True` is set unconditionally after the loop and the empty `plan_content` is returned; nothing raises.)
- [x] Number of attempts that actually ran in turn 21 was unknown from the artifacts. (Resolved: `history.log` records `Attempt 1/3` + `Attempt 2/3` for turns 21/22, proving all three attempts ran; turn 19 shows only `Attempt 1/3`, proving attempt 2 can recover, so the empty is stochastic.)
- [x] Replan does not recover the empty. (Resolved: the replan turn regenerates against byte-identical context, so a stochastic-empty streak simply repeats—turn 22 is a replan `is_replan: true` that also produced a zero-byte `plan.md`.)
- [x] Model-side extraction drops text. (Resolved out: `_extract_plan_content` reads only `message.content`, and the *completion* portion is genuinely empty even though the provider returns a reasoning portion. A reasoning-text fallback is rejected by construction: chain-of-thought is not a plan, so writing it to `plan.md` would persist garbage.)
- [x] The empty is a random fluke rather than a reproducible mechanism. (Resolved: it is the reasoning-only output a reasoning-class model emits under `finish_reason: stop`. The retries are independent stochastic draws, so a streak of three is simply an unlucky run; it is not a deterministic replay, and appending a nudge is not proven to change the outcome.)

### Investigation History
1. Located the empty-plan guard (`markdown_plan_parser.py:83-84`) and confirmed the retry loop already retries on empty content. (turn 3)
2. Confirmed turn 21 meta (`finish_reason: stop`) and the persisted zero-byte `plan.md`. (turn 3)
3. Confirmed the retry-loop/parser emptiness rules are equivalent and located the `Structural error:` prefix in `session_orchestrator.py`. (turn 4)
4. Confirmed turn 22 is a replan (`is_replan: true`) that also wrote a zero-byte `plan.md`, so the replan loop fires but re-fails identically. (turn 5)
5. Read `history.log`: turns 21/22 show `Attempt 1/3` + `Attempt 2/3` then `Validation failed... replanning`, proving the three identical resends ran and then the empty was returned silently; turn 19 shows only `Attempt 1/3` before failing, proving a later attempt can recover, so the empty is stochastic. (turn 7)
6. Confirmed no `reasoning_content`/`reasoning` extraction exists in the response path; `_extract_plan_content` reads `choices[0].message.content`, so the empty is genuine model output. (turn 8)
7. Confirmed `get_session_state` classifies a meta-only/no-plan/no-report turn (turn 23 shape) as `EMPTY` (re-enterable) and `_handle_startup_error` renders a raised exception as a clean `Error: {error}` + exit 1, so a loud-fail fix surfaces cleanly and leaves no stranded turn. (turn 10)
8. Confirmed silent-empty-on-exhaustion is not a pinned return-value contract: `test_planning_service_retries.py` asserts only `call_count` and accumulated cost. (turn 11)
9. Proved the fix in the sandbox replica via `spikes/debug/empty-plan-persist-replica/prove_fix.py`: production returned `""` after 3 all-empty calls while the replica raised `LlmApiError` after 3, and the recoverable path (attempt 2 returns content) was byte-identical (`PROOF OK`). (turn 12)
10. Impact audit: `_perform_generation_with_retry` has a single production caller (`planning_service.py:236`); `generate_plan` is called only by `session_planner.trigger_new_plan` and `session_replanner.trigger_replan_turn`; `trigger_replan_turn` has no swallowing `except`, so a raise propagates to the CLI's `except Exception` → `_handle_startup_error` (clean `Error:` + exit 1). (turn 13)
11. Applied the proven delta to production and ran `make test`: 15 failed / 3534 passed — 13 in `test_planning_service.py`, 1 in `test_planning_service_logging.py`, 1 in `test_session_orchestrator_validation.py`. (turn 14)
12. Diagnosed the failures: each failing case drives an all-empty (or unarranged, empty) LLM completion through the retry loop, so the new `LlmApiError` fires before its real assertion; the fixtures had silently ridden the removed silent-empty bug. (turn 15)
13. Confirmed the uniform cause by direct runs: a representative from each failing file all raise `LlmApiError` at `planning_service.py:333`. (turn 16)
14. Small-change rule triggered (the fix breaks 15 tests across three files, one an orchestrator integration test): halted direct execution and reverted the production + retry-test edits to restore a green tree, preserving the fix in the sandbox replica for handoff. (turn 17)
15. Re-verified the raise proof against the reverted production tree: `PROOF OK` (production returns `""` after 3 all-empty calls; replica raises; recover path identical). (turn 18)
16. User feedback (turn 20 reply): drop the "; refusing to persist an empty plan" wording; ask whether empties can be *prevented*; ask what the provider is actually doing (truncating during reasoning?). (turn 20)
17. Read the adapter and config: `get_completion` merges the global `llm` block + persona overlay and passes arbitrary keys to litellm; no reasoning/sampling parameter is sent; `messages` is assembled once and resent byte-identically; `finish_reason` is recorded to `meta.yaml` but never used in any guard; no sampling keys set in config. (turn 23)
18. User-supplied OpenRouter logs confirm the mechanism: the failing responses carry a reasoning portion and no completion portion — reasoning-only output, not truncation (`length` turns never produced an empty plan). (turn 23)
19. Attempted a prevention proof: a replica that appends a per-retry nudge appeared to "recover" under a fake provider. (turn 24)
20. Retracted the nudge as unproven: the fake provider was written to answer only when the nudge marker was present (circular), and with default temperature > 0 the identical resends already yield independent draws, so "breaking a replay" addresses nothing. The only defensible, provider-independent fix is the loud raise; user chose raise-only (interrupt the session with an error, no nudge). (turn 31)
21. Stripped the nudge from the replica and proof and re-ran the raise-only proof against the reverted production: production returns `""` after 3 all-empty attempts, the replica raises `LlmApiError` after 3, and both return a recovered attempt's content in 2 calls (`PROOF OK`). (turn 34)

## Solution
### Root Cause
Two facts combine into one symptom:

1. **Why the plan is empty (provider mechanism).** On a reasoning-class model, the provider occasionally returns a response whose output went entirely into the reasoning channel with **no final answer** and `finish_reason: stop`, so `choices[0].message.content` is genuinely empty. `_extract_plan_content` reads only `content`, so it correctly sees "". This is model/provider behavior, not a bug in our extraction. With no `temperature` set, each retry is an independent draw, so occasionally all retries land reasoning-only.
2. **Why it is persisted and repeated (our defect).** `PlanningService._perform_generation_with_retry` resends the `messages` up to `llm.max_retries` (3) times and, on exhaustion, sets `completed = True` and returns the last empty `plan_content` **without raising**. `PlanningService.generate_plan` then writes that empty string to `plan.md` unconditionally. Because an empty generation is a *generation* failure, not a plan-quality failure, the parser—not any generation guard—rejects it (`InvalidPlanError("Plan content cannot be empty.")`), the orchestrator emits a `Structural error:` replan, and the replan repeats the same request against the same context.

The fix is a single **safety net** inside `_perform_generation_with_retry`: raise `LlmApiError` on exhaustion instead of returning the last empty `plan_content`, so an unrecoverable empty plan is never persisted and the true failure is reported as a generation error instead of a misleading `Validation Failed`. The existing three retries already provide independent stochastic re-draws; when all three land reasoning-only, the session stops with a clear error and the user can `resume` (the incomplete turn is re-enterable) or switch model. A message nudge was prototyped and **rejected as unproven**: with default temperature the identical resends already vary, and a retry nudge could not be shown to change the provider's behavior.

Fix status: **proven in the sandbox replica, not applied to production.** `spikes/debug/empty-plan-persist-replica/prove_fix.py` shows `PROOF OK` across three scenarios — production returns `""` silently after 3 all-empty attempts (the bug); the replica raises `LlmApiError` after 3 (the fix); and both return a recovered attempt's content in 2 calls (no regression on the recoverable path). Applying the delta to production turned 15 tests red across three files (turn 14), so the small-change rule disqualified a Direct Resolution; the change is handed to the Developer with the replica proof and the migration path below.

### Affected Components
Verified fix scope is one production method; the Direct Resolution is disqualified only by the fixture migration spanning three test files.

- `PlanningService._perform_generation_with_retry` (`src/teddy_executor/core/services/planning_service.py`): on exhaustion, raise `LlmApiError(f"LLM returned empty plan content after {max_retries} attempt(s).")` after the loop instead of returning the last empty `plan_content`, moving `completed = True` into the success branch so the `finally` erases the wait with `completed=False` on the raise. Nothing else changes: the loop still resends the caller's `messages` up to `max_retries`. `LlmApiError` is already imported and already raised in this module (image fallback); no new exception contract. The exact delta exists in `spikes/debug/empty-plan-persist-replica/planning_service_replica.py`.

Test fixtures that silently relied on the removed empty-return (each needs a real completion such as `completion_response("# Plan\nContent")` wired into its `ILlmClient` double):
- `tests/suites/unit/core/services/test_planning_service.py` (13): `test_generate_plan_delegates_to_llm_client`, `test_generate_plan_returns_plan_path_cost_and_project_context`, `test_generate_plan_writes_standardized_input_md`, `test_generate_plan_displays_telemetry_before_llm_call`, `test_generate_plan_displays_sentinel_for_unknown_model_telemetry`, `test_generate_plan_displays_sentinel_for_missing_pricing_telemetry`, `test_generate_plan_auto_resolves_context_from_turn_dir_when_missing`, `test_generate_plan_hands_the_reviewer_dto_the_model_context_window`, `test_generate_plan_suppresses_overwriting_user_request_if_is_replan_is_true`, `test_generate_plan_overwrites_user_request_if_not_replan`, `test_generate_plan_does_not_pass_provider_to_llm`, `test_generate_plan_shows_recorded_cost_for_unpriced_model`, `test_generate_plan_shows_recorded_zero_cost_for_free_model`.
- `tests/suites/unit/core/services/test_planning_service_logging.py` (1): `test_generate_plan_handles_zero_usage_gracefully` — its `get_completion.return_value = "plan content"` is a bare string, not a response carrying `choices`.
- `tests/suites/integration/core/services/test_session_orchestrator_validation.py` (1): `test_session_orchestrator_validation_failure_read_already_in_context` resolves `IPlanningUseCase` and monkeypatches `generate_plan`, but the replanner holds a separate transient instance; arrange a valid completion on its `ILlmClient` mock (as its sibling test `test_session_orchestrator_validation_replan_preserves_user_request_integration` already does) so the replan turn writes a real plan instead of an empty one.

`tests/suites/unit/core/services/test_planning_service_retries.py` changes: `test_planning_service_uses_configured_retries` currently drives 5 all-empty responses and asserts only `call_count == 5`; it must now also expect the `LlmApiError` raised after the configured attempts. Add a regression test asserting an all-empty streak exhausts `max_retries` and raises `LlmApiError`, while a later non-empty attempt returns its content unchanged. `spikes/debug/empty-plan-persist-replica/prove_fix.py` documents the exact expected behavior.
