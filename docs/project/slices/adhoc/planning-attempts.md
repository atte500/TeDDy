# Slice: Planning Attempt Bound Leaves the litellm Passthrough Block
- **Status:** Planned
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** [empty LLM responses spike](/spikes/prototypes/empty-llm-responses/README.md)
- **Component Docs:** [PlanningService](/docs/architecture/core/services/planning_service.md), [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md)
- **Scope Slug:** `planning-attempts`

## Goal
Stop `PlanningService` from reading a `litellm` key as its own empty-content attempt ceiling, so the `llm:` config block is pure passthrough and a user tuning the provider client can no longer shorten TeDDy's plan regeneration by accident.

## Context
- `PlanningService._perform_generation_with_retry` reads `llm.max_retries` (`planning_service.py:291-292`) and consumes it as a total-attempt ceiling: `for attempt in range(max_retries)` (`:307`), a retry notice guarded by `attempt < max_retries - 1` (`:328`), and a terminal `LlmApiError` reporting `{max_retries} attempt(s)` (`:334`). At the bundled value `3` that is three attempts and two retries.
- `YamlConfigAdapter._PASSTHROUGH_KEY_PREFIX = "llm."` (`yaml_config_adapter.py:24`) routes every `llm.*` key around the typed view by design, so a key under `llm:` can never be a declared, defaulted, range-validated setting.
- `config_schema` declares 28 keys as `_FieldSpec(key, group, target, kind, minimum, maximum, choices)`. The `plan` group already exists: `PlanConfig(max_lines=1500)` with `_FieldSpec("plan.max_lines", "plan", "max_lines", int, minimum=1)`. `is_declared_key("plan.max_attempts")` is `False` today; adding the dataclass field and its `_FieldSpec` makes it `True`.
- `build_app_config` resolves an absent or empty declared value to the schema default, which is the dataclass default, so a declared `max_attempts: 3` makes the service-side `else 3` fallback dead code.
- litellm consumes `max_retries` as its own transport retry budget and strips it before serialization: a recording server measured `max_retries=0` → 1 request, `max_retries=2` → 3 requests, and the key absent → 3 requests. `num_retries` aliases it. An unrecognized `max_attempts` leaks into the provider request body, which is why the TeDDy-owned key must not carry that name either.
- `LiteLLMAdapter.get_completion` bounds recovery with a `RetryBudget` monotonic-time window and states its loop is "never bounded by an attempt count and never by `llm.max_retries`" (`litellm_adapter.md:26`, `:118`). `PlanningService` is the only remaining TeDDy-side consumer of that key.
- The bundled `llm.max_retries: 3` stays: it configures the provider client's retry budget, and deleting it would drop transport retries to the SDK default of 2 — a behavior change this slice does not own.

## Scenarios
> As a TeDDy user, I want the `llm:` block to contain only `litellm` parameters, so that tuning the provider client never changes how many times TeDDy regenerates an empty plan.

```gherkin
Given a project whose config declares plan.max_attempts: 3
And a provider that answers every completion with empty content
When a planning turn runs
Then three completion requests are issued
And the notices read "Attempt 1/3" and "Attempt 2/3"
And the turn fails with "LLM returned empty plan content after 3 attempt(s)."
```

```gherkin
Given a project whose config sets llm.max_retries: 0 and plan.max_attempts: 3
And a provider that answers every completion with empty content
When a planning turn runs
Then three completion requests are issued
And the retry notices still read "Attempt 1/3" and "Attempt 2/3"
```

```gherkin
Given a project whose config declares plan.max_attempts: 1
And a provider that answers every completion with empty content
When a planning turn runs
Then exactly one completion request is issued
And no retry notice prints
And the turn fails with "LLM returned empty plan content after 1 attempt(s)."
```

## Edge Cases
- **Zero attempts**: If `plan.max_attempts` is `0`, then configuration loading raises `ConfigurationError` naming the key, because the `_FieldSpec` declares `minimum=1` and a zero-length loop would raise a terminal generation error without ever contacting the model.
- **Absent key**: If `plan.max_attempts` is absent, then the schema default `3` applies and the transcript is byte-identical to today's, because the notice denominators and the terminal message both derive from the same number.
- **Uncoercible value**: If `plan.max_attempts` is not an integer, then `ConfigurationError` names the key through the existing coercion path rather than failing inside the loop.
- **Provider client retries unchanged**: If `llm.max_retries` is absent, then the content loop still makes three attempts, because the two budgets no longer share a key; transport retries fall to litellm's own default, which is pre-existing passthrough behavior.
- **Persona overlay**: If `agents.<persona>.max_retries` is set, then it continues to reach litellm only, because the overlay never fed the content loop.
- **Late success**: If the final allowed attempt returns non-blank content, then no `LlmApiError` is raised, the plan persists, and the waiting region closes on the success path through the untouched `completed` handling.

## Key Unknowns

## Impact
1. `[EXTEND]` `config_schema.PlanConfig` and `config_schema._SCHEMA_FIELDS` — declare `max_attempts: int = 3` and its `_FieldSpec("plan.max_attempts", "plan", "max_attempts", int, minimum=1)`.
2. `[MIGRATE]` `PlanningService._perform_generation_with_retry` — read `plan.max_attempts` instead of `llm.max_retries`. `planning_service.py:291` is the only production read of that key in `src`, so migrating this single call site covers every execution mode that regenerates empty content, with none excluded.
3. `[MIGRATE]` Test modules pinning the old key: `tests/suites/unit/core/services/test_planning_service_retries.py`, `test_planning_service_waiting.py`, `test_planning_model_precedence.py`, `test_tui_token_count.py`, plus `tests/suites/integration/adapters/outbound/test_llm_wiring.py` and `tests/suites/acceptance/test_retry_window_wiring.py` where they configure the same config-service double.
4. `[MIGRATE]` Configuration and documentation surfaces: the bundled `src/teddy_executor/resources/config/config.yaml` `plan:` block gains a commented `max_attempts`; `docs/architecture/core/services/planning_service.md` (`retry_on_empty` at `:29`, plus `:97` and `:100`); the stale "The adapter reads ... `llm.max_retries` (default 3)" sentence at `docs/architecture/adapters/outbound/litellm_adapter.md:45`; the recorded-wiring sentences in `docs/project/slices/adhoc/retry-window.md` (lines 169, 171, 221); the pointer in `docs/project/milestones/07-runtime-reliability.md` that records this debt as unowned; and `spikes/prototypes/empty-llm-responses/README.md` plus `run_empty_llm.sh`.
5. `[PRUNE]` The `else 3` fallback inside `_perform_generation_with_retry`, once the schema default supplies the number.

## Deliverables
- [ ] **Interface** - Declare `PlanConfig.max_attempts` (default `3`) and its `_FieldSpec` with `minimum=1` in `config_schema`, so the key resolves through the typed view with type coercion, range validation, and a schema default.
- [ ] **Harness** - Update the config-service doubles and fixtures that answer `llm.max_retries` so they answer `plan.max_attempts`, and add the case where the key is absent and the schema default supplies `3`.
- [ ] **Wiring** - Drive a full planning turn against the empty-completion fake endpoint to prove one bounded path end to end: three provider requests, the `1/3` and `2/3` notices, and the terminal `after 3 attempt(s)` failure, with the plan never persisted.
- [ ] **Core** - Read `plan.max_attempts` in `_perform_generation_with_retry`, keep the loop, notice guard, terminal message, cost accumulation, and single waiting region semantics unchanged at the default, and raise `LlmApiError` naming the resolved attempt count.
- [ ] **Migration** - Rewrite the component-doc invariants, the stale adapter line, the retry-window debt sentences, the milestone 07 debt pointer (pointer only — no requirement and no Slices entry, per the product decision to ship this ad-hoc), the bundled config comment, and the spike README plus runner so every surface names `plan.max_attempts` and states that `llm.max_retries` is now transport-only.
- [ ] **Refactor** - Collapse the two-step default (`get_setting` then `else 3`) into a single read of the declared key, so the attempt bound has exactly one source.
- [ ] **Cleanup** - Delete the `else 3` fallback and any leftover comment claiming `llm.max_retries` bounds empty-content regeneration.

## Implementation Notes
The key lives in the existing `plan` group as `plan.max_attempts`, not in a new `planning` group and not renamed under `llm:`. A new top-level group would require a `_KNOWN_TOP_LEVEL` member and a new dataclass, and would log an unknown-key warning until declared, all for one integer. A renamed `llm:` key was rejected earlier by measurement: every `llm.*` key bypasses the typed view, so it could never carry a default or a `minimum`, and an unrecognized name leaks into the provider request body.

The name states what the number measures. `range(max_attempts)` counts total attempts, so with `3` the loop makes three attempts and two retries, and both the notice denominators and the terminal message already say `3`. The value `3` is therefore kept deliberately: the slice changes where the number comes from and what it is called, never how many attempts happen, so no shipped transcript changes.

## Verification
1. **Default attempt bound unchanged:**
   Run `EMPTY_LLM_DELAY=1 bash spikes/prototypes/empty-llm-responses/run_empty_llm.sh`.
   Verify the output contains three `completion request received` lines, the notices `Empty response received (Attempt 1/3). Retrying...` and `(Attempt 2/3)`, and `Error: LLM returned empty plan content after 3 attempt(s).`
2. **Lowered bound shortens the loop:**
   Run `EMPTY_LLM_KEEP=1 EMPTY_LLM_DELAY=1 bash spikes/prototypes/empty-llm-responses/run_empty_llm.sh` and note the printed `workspace kept at:` path.
   Add `plan:` with `max_attempts: 1` to that workspace's `.teddy/config.yaml`, start `python3 spikes/prototypes/empty-llm-responses/empty_llm_server.py` with the same `EMPTY_LLM_PORT`, then run `uv run --project <repo-root> teddy start -a developer -m "trigger empty LLM responses"` inside the kept workspace.
   Verify exactly one `completion request received` line, no retry notice, and `Error: LLM returned empty plan content after 1 attempt(s).`
3. **Provider retries no longer shorten the content loop:**
   In the same kept workspace set `plan.max_attempts: 3` and `llm.max_retries: 0`, rerun the server and the turn.
   Verify three `completion request received` lines still appear, proving the `litellm` key no longer bounds regeneration.
4. **Invalid value is rejected at load:**
   Set `plan.max_attempts: 0` in the kept workspace and rerun the turn.
   Verify the command fails before any completion request, with an error naming `plan.max_attempts`.
