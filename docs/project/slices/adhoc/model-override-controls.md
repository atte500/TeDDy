# Slice: Session Model Override Discoverability
- **Status:** Completed
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** None
- **Scope Slug:** `model-override-controls`

## Goal
Make the session-scoped `--model` override discoverable: the `--model` help and README state that the override persists for the session across resumes, while `--model X` simply overrides with no clearing mechanism.

## Context
- `--model` sets a session's `model_override`, which is carried across turns and resumes; `PlanningService` resolves `meta["model_override"]` first and the resume banner forwards it to the preamble.
- The `--model` help text is declared twice in `src/teddy_executor/__main__.py` — `start` (line 267) and `resume` (line 555) — both reading "LLM model override." with no persistence wording.
- The README row for `--model` (line 298) reads "Override the default configured model." and does not state the session-scoped persistence.
- Decision: `--model X` simply overrides for the session across resumes; no clearing mechanism is added. `_sync_and_display_session_meta` keeps its `if model:` guard, so a resume without `--model` keeps the persisted override, and `resolve_effective_model` continues to resolve override > persona > global.
- No test currently pins the `--model` help text; the change is CLI-output and README wording only.

## Scenarios
> As a user, I want to know that a `--model` I pass persists for the whole session, so I am not surprised when a resumed session keeps using it.

```gherkin
Given a user reading the --model help or the README
When they look up what --model does
Then the wording states the override persists for the session across resumes
```

## Edge Cases
- **Setting an override on resume**: If `--model X` is passed on resume, then `model_override` is written as `X`, unchanged from today's set behavior.
- **Resuming without `--model`**: If a session persisted a `model_override` and resume omits `--model`, then the persisted override remains in effect, because the metadata write is guarded by `if model:`.
- **No clearing mechanism**: If a user wants the session to follow the configured persona/global model again, then they start a new session without `--model`, because `--model` has no clear behavior.

## Key Unknowns
None.

## Impact
1. [EXTEND] `start` and `resume` command declarations in `src/teddy_executor/__main__.py` — clarify the `--model` help text to state the session-scoped persistence across resumes.
2. [MIGRATE] `README.md` — state that the `--model` override persists for the session across resumes.

## Deliverables
- [x] **Adapter** - Update the `--model` help text on `start` and `resume` to state that the override persists for the session across resumes.
- [x] **Migration** - Update the README to state the session-scoped persistence.

## Implementation Notes
- Both `start` and `resume` `--model` options in `src/teddy_executor/__main__.py` now read "Override the configured model for this session; the override persists across resumes."
- The README `--model` row states the same session-scoped persistence, keeping the table column widths intact.
- No behavior change: `_sync_and_display_session_meta` keeps its `if model:` guard and `resolve_effective_model` keeps the override > persona > global order.

## Verification
1. **Help wording:**
   Run `teddy start --help` and `teddy resume --help`; confirm the `--model` help states the override persists for the session across resumes.
2. **README wording:**
   Read the `--model` row in `README.md`; confirm it states the session-scoped persistence.
