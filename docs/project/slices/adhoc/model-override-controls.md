# Slice: Session Model Override Controls
- **Status:** Planned
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** None
- **Scope Slug:** `model-override-controls`

## Goal
Make the session-scoped `--model` override discoverable and reversible: the `--model` help and README state that the override persists across resumes, and a user can clear a persisted override so resolution returns to the persona/global configuration.

## Context
- `--model` sets a session's `model_override`, which is carried across turns and resumes; `PlanningService` resolves `meta["model_override"]` first and the resume banner forwards it to the preamble.
- The current `--model` help text and README describe overriding the configured model but do not say the override persists across resumes.
- `start` and `resume` route the `--model` value through `_sync_and_display_session_meta`, whose `if model:` guard ignores blank values, so there is no way to remove a persisted `model_override`.
- `resolve_effective_model(override, persona_model, global_model)` returns the first non-blank of override > persona > global, so clearing an override falls through to the persona/global model automatically.

## Scenarios
> As a user, I want to know that a `--model` I pass persists for the whole session, and I want a way to drop that override so the session follows my configured model again.

```gherkin
Given a user reading the --model help or the README
When they look up what --model does
Then the wording states the override persists for the session across resumes
```

```gherkin
Given a session that persisted a model override
When I clear the override with the chosen mechanism
Then the session resolves to the persona/global configured model on the next turn
```

## Edge Cases
- **Blank or cleared override**: If the override is cleared, then resolution falls through to `agents.<persona>.model` then `llm.model`, because `resolve_effective_model` returns the first non-blank of override > persona > global.
- **Clearing with no override set**: If no override exists, then clearing is a no-op and the banner still reflects the resolved config model, because there is nothing to remove.
- **Setting an override on resume**: If `--model X` is passed on resume, then `model_override` is written as `X`, unchanged from today's set behavior.

## Key Unknowns
- [ ] [Functional] Clearing mechanism: a dedicated `--no-model-override` flag versus treating an empty `--model` as a clear, and how each reads in help. Design Sensitivity: a dedicated flag adds a new option and a distinct clear branch; an empty-value clear changes the `if model:` absent-versus-empty semantics. Resolve with the user or via a looks-like prototype before implementing.

## Impact
1. [EXTEND] Inbound CLI adapter that declares `--model` for `start`/`resume` — clarify the help text and add the clearing mechanism once the mechanism is settled.
2. [MIGRATE] `_sync_and_display_session_meta` — add the clear branch that removes a persisted `model_override`, keeping `--model X` writing `X`.
3. [MIGRATE] `README.md` — state the session-scoped persistence and how to clear the override.

## Deliverables
- [ ] **Interface** - Define the clearing mechanism for a persisted model override once the mechanism is settled.
- [ ] **Adapter** - Update the `--model` help text and implement the clear path, keeping a passed `--model X` writing `model_override = X`.
- [ ] **Migration** - Update the README to document the session-scoped persistence and the clearing mechanism.

## Implementation Notes
None yet.

## Verification
1. **Help wording:**
   Run `teddy start --help` and `teddy resume --help`; confirm the `--model` help states the override persists for the session.
2. **Clear a persisted override:**
   Resume a session with a persisted override using the chosen clear mechanism, run a turn, and confirm the banner and `[01]` line resolve to the persona/global configured model.
