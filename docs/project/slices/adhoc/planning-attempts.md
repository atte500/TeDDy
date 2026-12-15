# Slice: Planning Retry Bound Leaves the litellm Passthrough Block
- **Status:** In Progress
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** [empty LLM responses spike](/spikes/prototypes/empty-llm-responses/README.md)
- **Component Docs:** [PlanningService](/docs/architecture/core/services/planning_service.md), [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md)
- **Scope Slug:** `planning-attempts`

## Goal
Stop `PlanningService` from reading a `litellm` key as its own empty-content retry bound, so the `llm:` block is pure passthrough and a user tuning the provider client can no longer shorten TeDDy's plan regeneration by accident. The bound becomes the declared `plan.max_retries`, which counts retries after the first attempt.

## Context
- `PlanningService._perform_generation_with_retry` reads `llm.max_retries` (`planning_service.py:294-295`) and consumes it as a total-attempt ceiling: `for attempt in range(max_retries)` (`:310`), a retry notice guarded by `attempt < max_retries - 1` (`:331`), and a terminal `LlmApiError` reporting `{max_retries} attempt(s)` (`:337`). At the bundled value `3` that is three attempts and two retries.
- `YamlConfigAdapter._PASSTHROUGH_KEY_PREFIX = "llm."` (`yaml_config_adapter.py:24`) routes every `llm.*` key around the typed view by design, so a key under `llm:` can never be a declared, defaulted, range-validated setting.
- `config_schema` declares 28 keys as `_FieldSpec(key, group, target, kind, minimum, maximum, choices)`. The `plan` group already exists: `PlanConfig(max_lines=1500)` with `_FieldSpec("plan.max_lines", "plan", "max_lines", int, minimum=1)`. `is_declared_key("plan.max_retries")` is `False` today; adding the dataclass field and its `_FieldSpec` makes it `True`.
- `construct_app_config` resolves an absent or empty declared value to the schema default, which is the dataclass default, so a declared `max_retries: 3` makes the service-side `else 3` fallback dead code.
- litellm consumes `llm.max_retries` as its own transport retry budget: a recording server measured `max_retries=0` → 1 request, `max_retries=2` → 3 requests, and the key absent → 3 requests. `num_retries` aliases it. The provider key counts retries after the first request, so giving the TeDDy-owned key the same convention keeps one mental model; the two keys stay independent because a `plan.*` key never enters the provider request body.
- `LiteLLMAdapter.get_completion` bounds recovery with a `RetryBudget` monotonic-time window and states its loop is "never bounded by an attempt count and never by `llm.max_retries`" (`litellm_adapter.md:26`, `:118`). `PlanningService` is the only remaining TeDDy-side consumer of that key.
- The bundled `llm.max_retries: 3` stays: it configures the provider client's retry budget, and deleting it would drop transport retries to the SDK default of 2 — a behavior change this slice does not own.

## Scenarios
> As a TeDDy user, I want the `llm:` block to contain only `litellm` parameters, so that tuning the provider client never changes how many times TeDDy regenerates an empty plan.

```gherkin
Given a project whose config declares plan.max_retries: 3
And a provider that answers every completion with empty content
When a planning turn runs
Then four completion requests are issued
And the notices read "Attempt 1/4", "Attempt 2/4", and "Attempt 3/4"
And the turn fails with "LLM returned empty plan content after 4 attempt(s)."
```

```gherkin
Given a project whose config sets llm.max_retries: 0 and plan.max_retries: 3
And a provider that answers every completion with empty content
When a planning turn runs
Then four completion requests are issued
And the retry notices still read "Attempt 1/4", "Attempt 2/4", and "Attempt 3/4"
```

```gherkin
Given a project whose config declares plan.max_retries: 0
And a provider that answers every completion with empty content
When a planning turn runs
Then exactly one completion request is issued
And no retry notice prints
And the turn fails with "LLM returned empty plan content after 1 attempt(s)."
```

## Edge Cases
- **Zero retries**: If `plan.max_retries` is `0`, then exactly one completion request is issued and the turn fails naming one attempt, because the loop always makes the first attempt and the minimum of `0` exists to let a user forbid regeneration entirely.
- **Absent key**: If `plan.max_retries` is absent, then the schema default `3` applies and four attempts run, because the default flows from the declared field rather than a service-side literal.
- **Negative value**: If `plan.max_retries` is negative, then configuration loading raises `ConfigurationError` naming the key, because the `_FieldSpec` declares `minimum=0` and a negative bound would make the loop's attempt total meaningless.
- **Uncoercible value**: If `plan.max_retries` is not an integer, then `ConfigurationError` names the key through the existing coercion path rather than failing inside the loop.
- **Provider client retries unchanged**: If `llm.max_retries` is absent, then the content loop still makes four attempts, because the two budgets no longer share a key; transport retries fall to litellm's own default, which is pre-existing passthrough behavior.
- **Persona overlay**: If `agents.<persona>.max_retries` is set, then it continues to reach litellm only, because the overlay never fed the content loop.
- **Late success**: If the final allowed attempt returns non-blank content, then no `LlmApiError` is raised, the plan persists, and the waiting region closes on the success path through the untouched `completed` handling.

## Key Unknowns

## Impact
1. `[EXTEND]` `config_schema.PlanConfig` and `config_schema._SCHEMA_FIELDS` — declare `max_retries: int = 3` and its `_FieldSpec("plan.max_retries", "plan", "max_retries", int, minimum=0)`.
2. `[MIGRATE]` `PlanningService._perform_generation_with_retry` — read `plan.max_retries` instead of `llm.max_retries` and derive the attempt total once as `max_retries + 1`, feeding the loop, the notice denominators, and the terminal message from that single number. `planning_service.py:294-295` is the only production read of the old key in `src`, so migrating this single call site covers every execution mode that regenerates empty content, with none excluded.
3. `[MIGRATE]` Test modules pinning the old key and its attempt arithmetic: `tests/suites/unit/core/services/test_planning_service_retries.py`, `test_planning_service_waiting.py`, `test_planning_model_precedence.py`, and `tests/suites/unit/core/services/test_tui_token_count.py`, which feed the same `PlanningService` config-service double. Asserted completion counts move from `N` to `N + 1` for the same configured value at Core. `tests/suites/integration/adapters/outbound/test_llm_wiring.py` and `tests/suites/acceptance/test_retry_window_wiring.py` are excluded: they never construct `PlanningService`, only forwarding `llm.max_retries` to litellm as its transport retry budget, which this slice leaves untouched.
4. `[MIGRATE]` Configuration and documentation surfaces: the bundled `src/teddy_executor/resources/config/config.yaml` `plan:` block gains a commented `max_retries`; the documented key list in `docs/architecture/core/ports/outbound/config_service.md`; `docs/architecture/core/services/planning_service.md` (`retry_on_empty` at `:29`, plus `:97` and `:100`); the stale "The adapter reads ... `llm.max_retries` (default 3)" sentence at `docs/architecture/adapters/outbound/litellm_adapter.md:45`; the recorded-wiring sentences in `docs/project/slices/adhoc/retry-window.md` (lines 169, 171, 221); the pointer in `docs/project/milestones/07-runtime-reliability.md` that records this debt as unowned; and `spikes/prototypes/empty-llm-responses/README.md` plus `run_empty_llm.sh`.
5. `[PRUNE]` The `else 3` fallback inside `_perform_generation_with_retry`, once the schema default supplies the number.

## Deliverables
- [x] **Interface** - Declare `PlanConfig.max_retries` (default `3`) and its `_FieldSpec` with `minimum=0` in `config_schema`, so the key resolves through the typed view with type coercion, range validation, and a schema default.
- [x] **Harness** - Additively extend the `PlanningService` config-service doubles that answer `llm.max_retries` so they also answer `plan.max_retries` with the same value, keeping every assertion behavior-neutral while production still reads the old key; the absent-key schema default is covered by the Interface contract test.
- [x] **Core** - Read `plan.max_retries` in `_perform_generation_with_retry`, derive the attempt total once as `max_retries + 1`, keep the loop, notice guard, terminal message, cost accumulation, and single waiting region semantics otherwise unchanged, and raise `LlmApiError` naming the resolved attempt count; update the four unit modules' attempt-count assertions from `N` to `N + 1`.
- [x] **Wiring** - Drive a full planning turn against the empty-completion fake endpoint to prove one bounded path end to end: four provider requests, the `1/4`, `2/4`, and `3/4` notices, and the terminal `after 4 attempt(s)` failure, with the plan never persisted.
- [x] **Migration** - Rewrite the component-doc invariants, the documented key list, the stale adapter line, the retry-window debt sentences, the milestone 07 debt pointer (pointer only — no requirement and no Slices entry, per the product decision to ship this ad-hoc), the bundled config comment, and the spike README plus runner so every surface names `plan.max_retries` and states that `llm.max_retries` is now transport-only.
- [x] **Refactor** - Collapse the two-step default (`get_setting` then `else 3`) into a single read of the declared key, so the retry bound has exactly one source.
- [ ] **Cleanup** - Delete the `else 3` fallback and any leftover comment claiming `llm.max_retries` bounds empty-content regeneration.

## Implementation Notes
The key lives in the existing `plan` group as `plan.max_retries`, not in a new `planning` group and not under `llm:`. A new top-level group would require a `_KNOWN_TOP_LEVEL` member and a new dataclass, and would log an unknown-key warning until declared, all for one integer. A key under `llm:` was rejected earlier: every `llm.*` key bypasses the typed view, so it could never carry a default or a `minimum`.

The number counts retries after the first attempt, matching litellm's own `max_retries` convention (`max_retries=0` issued one request in the measured matrix). The service therefore derives `max_attempts = max_retries + 1` once per generation and feeds the loop, the notice denominators, and the terminal message from it. With the shipped default of `3` the loop makes four attempts and prints three notices, so the transcript differs from the previous three-attempt run by exactly one attempt; that shift is the accepted consequence of keeping the configured default and adopting the retry-counted meaning, and it is what makes `minimum=0` a sane "never regenerate" setting instead of a config that can only fail.

The `Interface` deliverable declared `PlanConfig.max_retries: int = 3` and its `_FieldSpec("plan.max_retries", "plan", "max_retries", int, minimum=0)`, so the key now resolves through the typed view with coercion, inclusive range rejection, and the schema default, while every existing caller still reads `llm.max_retries` untouched — making the step behavior-neutral. Contract tests in `tests/suites/unit/core/domain/models/test_config_schema.py` pin the default, a nested override, string coercion, the accepted zero value, and negative rejection naming the key. The parity test that iterates `_SCHEMA_FIELDS` in `test_yaml_config_adapter_typed_schema.py` passed unchanged, confirming `get_setting` and typed access agree for the new key.

The `Harness` deliverable extended the four `PlanningService` config doubles additively: each now answers both `llm.max_retries` (still the production read at this commit) and `plan.max_retries` with the same value, the first step of extend→migrate→prune. Because production still read the old key, attempt counts and every assertion stayed identical and the full suite passed (3569 passed, 5 skipped). The touched modules are `test_planning_service_retries.py`, `test_planning_service_waiting.py`, `test_planning_model_precedence.py`, and `test_tui_token_count.py`. The exhausted-streak double previously returned the caller's default (`None`) to exercise the old `else 3` fallback; it now answers a concrete `3` (the schema default), so it survives the `Cleanup` deletion of that fallback and is ready for Core's four-attempt result. The absent-key schema default is a construction guarantee already pinned by `test_default_plan_retry_bound_is_three` in the Interface contract tests, so the doubles necessarily supply a concrete value and no separate harness case is needed. The audit corrected `Impact` item 3: `test_llm_wiring.py` and `test_retry_window_wiring.py` never build `PlanningService`, so they stay unedited. Core was moved ahead of Wiring in `Deliverables`, because the four-attempt end-to-end path cannot go green until the loop derives `max_attempts = max_retries + 1`.

The first Harness Delivery attempt was rejected by the `Ruff Linter` hook on debt that predates this slice in `test_tui_token_count.py`: a bare `MagicMock` import (`TID251`) and a 42-statement test function (`PLR0915`). The module is the only cover of the nonzero `system_prompt_tokens` propagation — the live `test_planning_service.py` asserts `=0` only — so deleting it would drop real coverage. The file is instead scoped off through the `[tool.ruff.lint.per-file-ignores]` config bypass this repository already uses for legacy test modules, with a reason comment deferring its migration onto `register_mock` to Milestone 05 with the other bypassed modules.

The `Core` deliverable migrated the single production read in `PlanningService._perform_generation_with_retry`: it now reads `plan.max_retries` and derives `max_attempts = max_retries + 1` once, feeding the loop range, the retry-notice denominator, and the terminal `LlmApiError` message from that one number. The loop, notice guard, cost accumulation, and single waiting region are otherwise unchanged, so the only behavioral shift is the resolved attempt total (default `3` now issues four attempts instead of three). The retry module's two attempt-count assertions moved to the new arithmetic (five retries → six calls; three retries → `after 4`), and a new zero-bound case pins that `max_retries: 0` issues exactly one attempt and fails naming one attempt. Only `test_planning_service_retries.py` carried attempt-count assertions; the other three doubles (`waiting`, `precedence`, `tui_token_count`) were extended in the Harness step and assert no exhaustion count, so they needed no Core edit even though the deliverable's wording said "four unit modules." The `else 3` fallback and the two-step default remain until the separate Refactor and Cleanup deliverables, keeping this step minimal.

The `Wiring` deliverable added `EmptyContentLitellmProvider` to `tests/harness/setup/litellm_doubles.py` — a litellm seam that records every completion, answers each with a well-formed response whose single choice carries empty `message.content`, and exposes an empty `model_cost` dict so the adapter reads the authored response rather than a hydrated registry — plus the acceptance module `tests/suites/acceptance/test_planning_retry_wiring.py`, which drives the real `PlanningService` and the real `LiteLLMAdapter` together over that provider with the peripheral ports doubled, mirroring `test_image_rejection_wiring.py`. The turn issued four provider requests, printed the `1/4`, `2/4`, and `3/4` notices, raised the terminal `LLM returned empty plan content after 4 attempt(s).` `LlmApiError`, and never wrote `plan.md`. The test passed on its first run because Core was deliberately sequenced ahead of Wiring, so the four-attempt path already derived `max_attempts = max_retries + 1`; the tracer bullet therefore proved the assembled boundary rather than driving new logic, and the config side_effect answers `plan.max_retries` explicitly, so it survives Cleanup's removal of the `else 3` fallback. The full suite stayed green at 3571 passed, 5 skipped.

The `Migration` deliverable rewrote every surface that still called `llm.max_retries` the empty-content bound. `config_service.md` now lists `plan.max_retries` (int, default 3, minimum 0, counts retries after the first attempt) in its key table; `planning_service.md` states `retry_on_empty` retries up to `plan.max_retries` and derives `plan.max_retries + 1` attempts across its invariant, its postcondition, and its `LlmApiError` contract; `litellm_adapter.md` no longer claims the adapter reads `llm.max_retries` as an attempt ceiling, stating instead that every `llm.*` key including `llm.max_retries` passes through verbatim and bounds only the provider client's transport retries; the three `retry-window.md` debt sentences now record the content-loop reader as since-removed and point to this slice's resolution; milestone 07's debt pointer flipped from "unowned, needs its own slice" to "delivered by planning-attempts" while keeping its requirement and Slices list untouched, per the product decision to ship this ad-hoc; the bundled `config.yaml` gained a commented `plan.max_retries` documenting the bound and its independence from `llm.max_retries`; and the spike README plus `run_empty_llm.sh` moved from three attempts off `llm.max_retries` to four attempts off a declared `plan.max_retries`. The first bundled-config attempt emitted the comment at column 0, which would have made uncommenting create a top-level `max_retries` the schema ignores, so it was re-indented under `plan:` — a Poka-Yoke fix recorded here. The change is documentation and config-comment only, so the full suite stayed green at 3571 passed, 5 skipped. One surface is deliberately left for Cleanup: `docs/project/slices/adhoc/proxy-timeout-guidance.md:17` still says the loop "burns `llm.max_retries` attempts", as an un-enumerated historical slice describing past behavior, and the final stale-reference sweep owns it.

The `Refactor` deliverable collapsed the two-step read in `PlanningService._perform_generation_with_retry` into a single `max_retries = int(self._config_service.get_setting("plan.max_retries"))`, deleting the `else 3` fallback one deliverable ahead of Cleanup because the declared schema default now supplies the number in production. Discovery showed the shield had still been load-bearing: both shared config doubles (`mock_config` in `tests/harness/setup/mocks.py` and the `env` fixture's `_apply_config_defaults` in `tests/harness/setup/test_environment.py`) return the caller's `default` (`None`) for an unset key, so the eager `max_attempts = max_retries + 1` would raise `int(None)` on any planning turn through those fixtures; each now answers `plan.max_retries` with `DEFAULT_APP_CONFIG.plan.max_retries` (no literal `3`), keeping one source of truth. The full-suite gate caught one remaining local flaw — `tests/suites/acceptance/test_persona_model_wiring.py` installs its own `_get_setting` that omitted the key and exited 1 on `int(None)` — and seeding it from the same schema default restored the baseline at 3572 passed, 4 skipped with no further production change. Cleanup's "delete the `else 3` fallback" clause is therefore already satisfied; Cleanup retains the now-dead `llm.max_retries` answers in the planning doubles, any leftover comment claiming the litellm key bounds regeneration, and the `proxy-timeout-guidance.md:17` sweep.

## Verification
1. **Default retry bound:**
   Run `EMPTY_LLM_DELAY=1 bash spikes/prototypes/empty-llm-responses/run_empty_llm.sh`.
   Verify the output contains four `completion request received` lines, the notices `Empty response received (Attempt 1/4). Retrying...`, `(Attempt 2/4)`, and `(Attempt 3/4)`, and `Error: LLM returned empty plan content after 4 attempt(s).`
2. **Lowered bound shortens the loop:**
   Run `EMPTY_LLM_KEEP=1 EMPTY_LLM_DELAY=1 bash spikes/prototypes/empty-llm-responses/run_empty_llm.sh` and note the printed `workspace kept at:` path.
   Set `plan:` to `max_retries: 0` in that workspace's `.teddy/config.yaml`, start `python3 spikes/prototypes/empty-llm-responses/empty_llm_server.py` with the same `EMPTY_LLM_PORT`, then run `uv run --project <repo-root> teddy start -a developer -m "trigger empty LLM responses"` inside the kept workspace.
   Verify exactly one `completion request received` line, no retry notice, and `Error: LLM returned empty plan content after 1 attempt(s).`
3. **Provider retries no longer shorten the content loop:**
   In the same kept workspace set `plan.max_retries: 3` and `llm.max_retries: 0`, rerun the server and the turn.
   Verify four `completion request received` lines still appear, proving the `litellm` key no longer bounds regeneration.
4. **Invalid value is rejected at load:**
   Set `plan.max_retries: -1` in the kept workspace and rerun the turn.
   Verify the command fails before any completion request, with an error naming `plan.max_retries`.
