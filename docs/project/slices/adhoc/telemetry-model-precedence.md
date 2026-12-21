# Slice: Telemetry Model Precedence
- **Status:** Completed
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [PlanningService](/docs/architecture/core/services/planning_service.md)
- **Scope Slug:** `telemetry-model-precedence`

## Goal
Show the model the resumed turn actually resolves to in the per-turn `• Model:` telemetry line, closing the latent case where a stamped `meta["model"]` from an earlier sitting outranks the freshly resolved model after a configuration change.

## Context
- `PlanningService._display_telemetry` in `src/teddy_executor/core/services/planning_service.py` is display-only and currently selects the shown model from `meta["actual_model"] → meta["model"] → effective_model → llm.model`.
- `PlanningService` resolves the model used for `get_completion` from `meta["model_override"]` when present, otherwise the persona/global model via `resolve_effective_model`.
- `meta["model"]` is stamped per turn; with no override it records the model resolved at the previous sitting, so a config change between sittings leaves it stale while the resumed turn runs the freshly resolved model.
- With an override present, `meta["model"]` and the resolved model agree, so the precedence only diverges for override-less sessions.
- The applied resume banner fix forwards `model or meta.get("model_override")` so the preamble banner already mirrors the planner; this slice closes the matching precedence gap in the telemetry line.
- Decision: override-less resumed turns show the freshly resolved model; sessions with a persisted `model_override` keep showing the override, which is the first resolution input.

## Scenarios
> As a user resuming a session that never set `--model`, I want the `• Model:` telemetry line to show the model the resumed turn uses after I changed my configured model, so I am not misled about behavior and spend.

```gherkin
Given a session with no persisted model_override and a stamped meta["model"] from a prior sitting
When the configured persona or global model changes and I run teddy resume
Then the resumed turn's telemetry line shows the freshly resolved model, not the stale stamped model
```

## Edge Cases
- **Explicit override present**: If `meta["model_override"]` exists, then the telemetry keeps showing that override, because it outranks persona/global resolution and matches the dispatched model.
- **Served id captured**: If `meta["actual_model"]` is present, then the telemetry still prefers it, because it is the id that actually answered.
- **Nothing resolved**: If no override, stamp, or resolved model exist, then the display falls back to `llm.model`, preserving the last-resort value.

## Key Unknowns
None.

## Impact
1. [EXTEND] `PlanningService._display_telemetry` — prefer the freshly resolved `effective_model` over a stamped `meta["model"]` when no override exists, keeping `actual_model` highest and `meta["model"]`/`llm.model` as last resort.
2. [MIGRATE] Planning-service component doc and unit tests — record the telemetry display precedence in `planning_service.md` and pin the override-less config-change precedence alongside the existing fallbacks.

## Deliverables
- [x] **Core** - Correct the telemetry precedence in `PlanningService._display_telemetry` so a stale stamped `meta["model"]` no longer outranks the freshly resolved `effective_model` when no override exists.
- [x] **Tests** - Pin the override-less config-change precedence alongside the existing fallbacks.

## Implementation Notes
- `_display_telemetry` ranks `meta["actual_model"]` first, then the freshly resolved `effective_model`, then the carried `meta["model"]`, then `llm.model`, then `"unknown"`, so a stale stamp from an earlier sitting never outranks the model the turn runs.
- Added `test_telemetry_prefers_freshly_resolved_model_over_stale_stamp` in `tests/suites/unit/core/services/test_model_display.py`; the existing actual-model and fallback tests stay green.
- Recorded the `telemetry_model_precedence` invariant in `docs/architecture/core/services/planning_service.md`; dynamic per-turn resolution is unchanged (Option A).

## Verification
1. **Override-less resume after config change:**
   Prepare a session with no `model_override` and a stale stamped `meta["model"]`, change the configured persona/global model, run `teddy resume`, and confirm the `[01]` `• Model:` line shows the newly resolved model.
2. **Override still wins:**
   Resume a session that persisted `--model X` and confirm the telemetry still shows `X`.
