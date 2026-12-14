# Bug: Resume Model Display Mismatch
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
On `teddy resume`, the configuration preamble prints one model while the resumed session's turn summary prints a different model.

Observed output:

```text
$ teddy resume -m 'please read banner.png file again'
Checking configurations...
...
Agent: Pathfinder
Model: openrouter/deepseek/deepseek-v4.1-flash-1017
Resuming session: .teddy/sessions/20261214_172139-heylo

User Message:
heylo
please read banner.png file again

[01] heylo
• Model: openrouter/deepseek/deepseek-chat-v3.1
• Context: 14.3k / 163.8k tokens
• Session Cost: $0.0000
```

Expected: a single consistent model identity, or clearly distinguished labels if the preamble shows the currently configured model and the `[01]` block shows the model a past turn actually used.

## Context & Scope
### Regressing Delta
Commit `8d662074` (`feat(agent-models): resolve effective model precedence and carry model_override`) introduced `resolve_effective_model` in `src/teddy_executor/adapters/inbound/session_cli_handlers.py` and carried `model_override` into per-turn metadata, while `_echo_config_success` resolved only the CLI `--model` flag, the persona overlay, and `llm.model`. The session's persisted `model_override` — the input the planner resolves for the resumed turn — was never passed to the banner.

### Environmental Triggers
Resuming an existing session whose prior turn recorded a different model than the current configuration resolves to.

### Ruled Out
- `_display_telemetry` feeding the LLM call: it is display-only; `get_completion` receives the resolved `model` argument.
- Stale `actual_model` masquerading as the resolved model: `_sync_and_display_session_meta` clears `actual_model` on resume, and the observed `[01]` line carries the `openrouter/` prefix of a persisted override model, not a served id.
- "Resolve to the config model" as intended behavior: `8d662074` and the resume tests (`test_resume_without_flag_does_not_stamp_the_config_model`) pin the persisted `model_override` as the planner's runtime input.

## Diagnostic Analysis
### Causal Model
Verified model-resolution facts:
- `resolve_effective_model(override, persona_model, global_model)` (`config_schema.py:318`) returns the first non-blank of override > persona > global.
- The planner (`planning_service.py:121`) resolves with `meta["model_override"]` and uses that value for the actual `get_completion` call.
- The preamble banner (`_echo_config_success`, called by `_sync_and_display_session_meta`) resolves with only the CLI `--model` flag; it never reads the session's persisted `model_override`.
- `_display_telemetry` (`planning_service.py:595-599`) is display-only and picks `meta["actual_model"] → meta["model"] → effective_model → llm.model`.
- On resume, `_sync_and_display_session_meta` clears `actual_model` but leaves persisted `model` and `model_override` untouched.

Confirmed causal model: a session created with `--model X` persists `model_override = X` (and `model = X`) via `_initialize_meta_data`. Turn 01 is EMPTY (no plan.md/report.md), so `_initialize_meta_data` is the only seeder of `model`/`model_override`. On resume without `--model`, the planner resolves `resolve_effective_model(meta["model_override"], persona, llm.model)` = `X` and calls `get_completion` with `X`; the `• Model:` telemetry line shows `X`. The preamble banner (`_echo_config_success`) resolves only `resolve_effective_model(cli_flag=None, persona, llm.model)` = the config model, ignoring the persisted override, so it displays the config model — the observed mismatch. Reproduction: a minimal MRE driving production `_sync_and_display_session_meta` + `_display_telemetry` + `resolve_effective_model` printed banner `flash-1017` vs planner/telemetry `v3.1` (`VERDICT: MISMATCH`); it was removed once the regression tests landed.

### Discrepancies
- [x] Preamble `Model:` differs from `[01]` block `• Model:` on resume. (Resolved: `_sync_and_display_session_meta` passed only the CLI `--model` flag to `_echo_config_success`, ignoring the session's persisted `model_override` that the planner resolves; fixed to pass `model=model or meta.get("model_override")`.)
- [x] (Latent, separate) With no persisted override, a config change between sittings leaves stale `meta["model"]` outranking the freshly resolved `effective_model` in `_display_telemetry`. (Resolved in analysis: real but distinct from this bug — the telemetry precedence in `planning_service.py` is intentionally left untouched and flagged to the user for scheduling.)

### Investigation History
1. Located display sites: `_echo_config_success` (`session_cli_handlers.py:970`) prints `resolve_effective_model(flag, persona, llm.model)`; `planning_service.py:607` prints `• Model:`; `resume` entry at `session_cli_handlers.py:1618`.
2. Traced resolution: planner uses `resolve_effective_model(meta["model_override"], persona, llm.model)` and passes the result to `get_completion`; preamble banner omits `meta["model_override"]`. The `[01]` header is printed from `turn_path.name` (`planning_service.py:88`); the resumed turn is turn 01. Since `meta["model"]` could not have been seeded by the planner unless `plan.md` was written (which would make the turn PENDING_PLAN/COMPLETE_TURN, not EMPTY), the seeded `model`/`model_override` must originate from `_initialize_meta_data` (i.e., `--model` passed at session start).
3. Built MRE `01-resume-banner-model-mre.py` driving production `_sync_and_display_session_meta` + `_display_telemetry` + `resolve_effective_model`; observed banner `flash-1017` while planner/telemetry resolve `v3.1` → `VERDICT: MISMATCH`, confirming the causal model.
4. Proved the fix in a sandbox replica (`replica_session_cli_handlers.py`, `02-resume-banner-model-sandbox-proof.py`): the banner mirrors the planner resolution in both the no-flag (persisted override) and explicit-flag scenarios (`VERDICT: OK`).
5. Applied the proven one-line fix to production `session_cli_handlers.py` and added three regression tests to `test_session_cli_handlers_resume_meta.py`; the MRE now reports `VERDICT: OK` and the full suite passes via `make test`.
6. Conclusion: deleted the linked spike folder (`spikes/debug/resume-model-display-mismatch/`) now that the permanent fix and regression tests landed; git history retains the MRE, replica, and sandbox proof.
7. Scheduled the two approved follow-ups as ad-hoc slices: [telemetry-model-precedence](../slices/adhoc/telemetry-model-precedence.md) and [model-override-controls](../slices/adhoc/model-override-controls.md).

## Solution
### Root Cause
`_sync_and_display_session_meta` invoked `_echo_config_success(container, agent=..., model=model)` with only the CLI `--model` flag, so on resume without `--model` the banner resolved the configured persona/global model while the resumed turn actually ran on — and reported — the session's persisted `model_override` (resolved by the planner as `resolve_effective_model(meta["model_override"], persona, llm.model)`). The fix was applied directly to production code: pass `model=model or meta.get("model_override")` so the banner resolves exactly what the planner resolves.

### Affected Components
- `src/teddy_executor/adapters/inbound/session_cli_handlers.py`: `_sync_and_display_session_meta` now forwards the persisted `model_override` when no `--model` flag is given; `_echo_config_success` itself and its `start` caller are unchanged.
- `tests/suites/unit/adapters/inbound/test_session_cli_handlers_resume_meta.py`: three regression tests pin the banner to the persisted override, the explicit flag, and the configured-model fallback.
- `PlanningService` and `resolve_effective_model`: unchanged; the planner already honored the persisted override and the banner now agrees.
- Follow-up (out of scope of this direct fix): `_display_telemetry` in `planning_service.py` still prefers a stamped `meta["model"]` over the freshly resolved `effective_model` when no override exists — scheduled as [telemetry-model-precedence](../slices/adhoc/telemetry-model-precedence.md).
- Follow-up (approved UX polish): the `--model` session-scoped override wording and a way to clear a persisted override — scheduled as [model-override-controls](../slices/adhoc/model-override-controls.md).
