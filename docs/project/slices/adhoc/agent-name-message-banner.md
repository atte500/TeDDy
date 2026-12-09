# Slice: Agent Name in the Message Banner
- **Status:** Completed
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [ConsoleInteractor](../../../architecture/adapters/outbound/console_interactor.md), [SessionOrchestrator](../../../architecture/core/services/session_orchestrator.md), [SessionLifecycleManager](../../../architecture/core/services/session_lifecycle_manager.md), [ActionDispatcher](../../../architecture/core/services/action_dispatcher.md)
- **Scope Slug:** `agent-name-banner`

## Goal
Render the active agent persona's name in the console message banner (`--- MESSAGE from <Persona> ---`) instead of the product name `TeDDy`, so the operator can tell which specialized persona is speaking on every surface that echoes an agent's MESSAGE action.

## Context
- `ConsoleInteractorAdapter._display_ask_header` already builds `f"\n--- MESSAGE from {display_name} ---"` and defaults `display_name` to `TeDDy` when `agent_name` is `None`, so the interactive renderer needs no signature change.
- `ActionDispatcher.dispatch_and_execute` accepts `agent_name` but never forwards it: `_prepare_execution_params` and `_execute_and_process_result` build handler kwargs only from `action_data.params`, so the argument is dropped and `ask_question` always receives `agent_name=None`.
- `ActionFactory._handle_message_protocol` already maps `kwargs.get("agent_name")` into `ask_question(prompt, resources=..., agent_name=...)`; the factory contract is ready and only the dispatcher must inject the key.
- `SessionOrchestrator._print_message_from_teddy(content, console=None)` (module-level, imported by `SessionLifecycleManager`) hardcodes `"--- MESSAGE from TeDDy ---"` for the pipeline-start MESSAGE and the `resume -p` stop-again re-print; `console` is the existing injection seam, so `agent_name` is added as a further keyword and every existing call site keeps working.
- Canonical identity source is the turn's `meta.yaml` `agent_name` (canonicalized by `canonical_agent_name`, e.g. `pathfinder` → `Pathfinder`). The plan's model-authored `- **Agent:**` header is unreliable: `assistant.md` offers both `Agent Name: Assistant` and `Role: General Assistant.`, and a spike proved the header can name a role that resolves neither a prompt nor a persona overlay. `SessionOrchestrator._gather_fallback_context` already reads `turn_meta["agent_name"]`, establishing the precedent.
- `ProjectContext.agent_name` is populated canonically on every session turn: `PlanningService` passes the resolved `agent_name`, and `_gather_fallback_context` overrides it from `meta.yaml` for the PENDING_PLAN fallback path.
- `SessionLifecycleManager._consume_awaiting_reply` receives the turn's `meta.yaml` record as its `turn_meta` parameter, so the stop-again re-print passes `turn_meta["agent_name"]` with no extra metadata read.
- No report template or outbound adapter reads `plan.metadata["Agent"]`, so overriding that key with the canonical name in session mode is unobservable in `report.md`.
- `ActionExecutor.confirm_and_dispatch` short-circuits a MESSAGE action in pipeline mode with a synthetic `ActionLog` and never dispatches it, so the pipeline surface is the printer alone and only interactive and YOLO turns reach `ActionDispatcher`.
- `ActionDispatcher._prepare_execution_params` builds handler kwargs from `ActionData.params` and strips `metadata_*` keys, so the dispatcher must inject `agent_name` on that prepared dict, and only for a MESSAGE action with a non-empty name — any other handler raises `TypeError` on the unexpected keyword.
- Structural guard: `tests/suites/unit/test_message_framing_renderer_invariant.py` requires every module printing `--- MESSAGE from` through `typer` to also reference `render_message_body`; both surfaces comply and must continue to.
- `__main__._resolve_agent` maps an absent `-a/--agent` to `assistant` for `-p/--pipeline` runs and to `pathfinder` otherwise, so a pipeline session's canonical persona is `Assistant` and an interactive session's is `Pathfinder`; the demo drives `-a developer` (`Developer`). The acceptance suite drives pipeline runs without `-a`, so its banner expectation becomes `--- MESSAGE from Assistant ---`.

## Scenarios
> As a session operator, I want the message banner to name the persona that authored the MESSAGE, so I know whether Pathfinder, Architect, Developer, or Debugger is talking.

```gherkin
Given a session started with the Developer persona
When the active persona ends its turn with a MESSAGE action in interactive mode
Then the console prints `--- MESSAGE from Developer ---` above the message body
And the body renders through the Markdown renderer on a terminal
```

```gherkin
Given a pipeline session (`-p`) whose turn ends with a MESSAGE action
When the turn stops awaiting the user's reply
Then the stop print shows `--- MESSAGE from <Persona> ---`
And a later `resume -p` without a message re-prints the same persona banner
```

## Edge Cases
- **No canonical persona in a session turn**: If neither `ProjectContext.agent_name` nor `meta.yaml` yields a non-empty string outside the `Unknown` placeholder, then fall back to the plan's `- **Agent:**` header, then to `TeDDy`, because a stateless or unplanned run has no canonical session identity and something must still frame the message.
- **Non-MESSAGE dispatch**: If the action is not MESSAGE, then the dispatcher MUST NOT inject `agent_name` into handler kwargs, because filesystem and shell handlers accept no such parameter and would raise `TypeError`.
- **Non-string metadata in tests**: If the resolved canonical name is not a non-empty string (e.g. an unstubbed `Mock`), then skip the override, because a mock must never leak into `plan.metadata`.
- **System-initiated prompts**: The prompts `What are we working on?`, the next-instruction prompt, and the interrupt prompt keep the `TeDDy` banner, because the system, not a persona, is speaking.
- **Pipeline default persona**: A `-p` run without `-a` carries `Assistant`, not `Pathfinder`, because `_resolve_agent` maps the pipeline default to `assistant`; an assertion must name the persona the run actually resolves, or it encodes the same stale copy as the literal it replaces.

## Key Unknowns

None. The single `[Domain]` decision is resolved with the user: system-initiated prompts (`What are we working on?`, the next-instruction prompt, and the interrupt prompt) keep the `TeDDy` banner because the system, not a persona, is speaking; only agent-authored MESSAGE surfaces carry the persona.

## Impact
1. `[EXTEND]` `ActionDispatcher.dispatch_and_execute` — inject `agent_name` into the prepared MESSAGE execution params, only when the type is MESSAGE and the name is a non-empty string, so it reaches `ActionFactory._handle_message_protocol`.
2. `[EXTEND]` `SessionOrchestrator._print_message_from_teddy` — add a keyword `agent_name: Optional[str] = None` alongside the existing `console` seam and render `--- MESSAGE from <name> ---`, defaulting to `TeDDy`.
3. `[MIGRATE]` `SessionOrchestrator.execute` — resolve the canonical persona from `project_context.agent_name` (whose session value both the planning path and `_gather_fallback_context` derive from `meta.yaml`), fall back to the plan's `- **Agent:**` header, override `plan.metadata["Agent"]` before dispatch when the resolved name is canonical, and pass that name to the pipeline MESSAGE print.
4. `[MIGRATE]` `SessionLifecycleManager._consume_awaiting_reply` — pass `turn_meta["agent_name"]`, already received as a parameter, to the shared printer in the `resume -p` stop-again branch.
5. `[MIGRATE]` `tests/suites` — update every `--- MESSAGE from TeDDy ---` assertion to the persona the run resolves: `Assistant` for the pipeline acceptance flows and the stop-again unit test (their `meta.yaml` carries `assistant`), and keep the wiring tests' no-name case on the `TeDDy` fallback while adding an explicit-persona case plus the dispatcher-forwarding and canonical-override tests.
6. `[MIGRATE]` `scripts/demo/drive.py` — expect `--- MESSAGE from Developer ---` (the demo starts with `-a developer`).
7. `[REFACTOR]` `_print_message_from_teddy` — rename to `_print_agent_message` and update the imports in `session_lifecycle_manager.py`, `test_message_rendering_wiring.py`, and `test_session_orchestrator.py`.
8. `[MIGRATE]` Component docs — update `console_interactor.md`, `session_orchestrator.md`, `session_lifecycle_manager.md`, and `action_dispatcher.md` to describe the persona banner and the dispatcher forwarding.

## Deliverables
- [x] **Interface** — Extend `_print_message_from_teddy` with a keyword `agent_name` parameter beside `console`; the `IUserInteractor.ask_question` port already accepts `agent_name`, so no port change.
- [x] **Wiring** — Forward `agent_name` through `ActionDispatcher.dispatch_and_execute` into the prepared MESSAGE execution params (MESSAGE type and non-empty name only), and resolve the canonical persona in `SessionOrchestrator.execute`, overriding `plan.metadata["Agent"]` before dispatch.
- [x] **Core** — `_print_message_from_teddy` renders the supplied name with a `TeDDy` fallback; `SessionLifecycleManager._consume_awaiting_reply` passes the turn meta name.
- [x] **Migration** — Update the banner assertions across the acceptance and unit suites and the demo driver, and refresh the four component docs.
- [x] **Refactor** — Rename `_print_message_from_teddy` to `_print_agent_message` and update its imports.

## Implementation Notes
Canonical identity is the turn's `meta.yaml` `agent_name`; the plan's `- **Agent:**` header is used only as a stateless fallback, because the persona prompt can name itself by a role that matches no prompt file or persona overlay.

- **Interface:** `_print_message_from_teddy` now accepts an `agent_name` keyword beside `console`. A supplied non-empty name is canonicalized via `canonical_agent_name` (`developer` → `Developer`, `assistant` → `Assistant`); an absent, empty, or blank name renders the `TeDDy` product name verbatim (never capitalized to `Teddy`). The change is additive — every existing call site omits the keyword, so the banner is unchanged until Wiring/Core forward a persona. Covered by the parametrized `test_banner_names_the_supplied_persona` in `tests/suites/unit/core/services/test_message_rendering_wiring.py`.
- **Wiring:** `ActionDispatcher.dispatch_and_execute` injects `agent_name` into the prepared execution params ONLY when the action is MESSAGE and the name is a non-empty string, so filesystem/shell handlers never receive the unexpected keyword. `SessionOrchestrator._resolve_canonical_persona` prefers the canonical `project_context.agent_name` (canonicalized, rejecting blank / `Unknown` / non-string identities so an unstubbed double never leaks into `plan.metadata`), falls back to the plan's `- **Agent:**` header verbatim for a stateless run, and `SessionOrchestrator.execute` overrides `plan.metadata["Agent"]` before dispatch and passes the persona to the pipeline MESSAGE print. The pipeline-start banner now resolves `Assistant`; the acceptance assertion at `test_resume_pipeline_without_message_stays_awaiting` was flipped in the same commit, while the `resume -p` stop-again print stays `TeDDy` until Core forwards the turn identity. Covered by `tests/suites/unit/core/services/test_action_dispatcher_message_agent_name.py` and the `test_execute_overrides_plan_agent_with_canonical_context_persona` / `test_resolve_canonical_persona` cases in `test_session_orchestrator.py`.
- **Core:** `SessionLifecycleManager._consume_awaiting_reply` forwards the turn's already-loaded `meta.yaml` identity (`turn_meta.get("agent_name")`) to the shared printer in the `resume -p` stop-again branch, guarding a non-string or blank value so an unstubbed double never reaches the printer. The printer canonicalizes `assistant` → `Assistant`, so the stop-again banner now names the persona that authored the message instead of the product. The unit test derives its expectation from a `PERSONA_FRAME` constant (`--- MESSAGE from Assistant ---`), and the acceptance assertion at `test_resume_pipeline_without_message_stays_awaiting` flipped to `Assistant` in the same commit, keeping the suite green.
- **Migration:** The demo driver now expects `--- MESSAGE from Developer ---`, the persona its `teddy start -a developer` invocation resolves and the interactive ask header renders, so a recorded demo matches the shipped banner. The four component docs describe behavior already in code rather than prospective design: `ActionDispatcher` gains `message_persona_forwarded` and a postcondition naming the MESSAGE-only injection; `ConsoleInteractorAdapter.ask_question` states the name is rendered verbatim so the caller supplies the canonical persona and a blank name falls back to `TeDDy`; `SessionOrchestrator` gains `canonical_persona_source` and describes the `--- MESSAGE from <Persona> ---` framing with its canonicalize-then-fallback rule; `SessionLifecycleManager.resume` states a pipeline stop-again re-print names the turn's `meta.yaml` persona. No assertion flipped here: the persona assertions landed with the Interface, Wiring, and Core commits, and the surviving `TeDDy` literals are the deliberate no-name fallback cases the wiring tests pin.
- **Refactor:** Renamed `_print_message_from_teddy` → `_print_agent_message` across its definition and pipeline call in `session_orchestrator.py`, the import and `resume -p` stop-again call in `session_lifecycle_manager.py`, the wiring-test import and calls, the orchestrator test method (`test_print_message_from_teddy` → `test_print_agent_message`) and its docstring, and the module-helper paragraph in `session_orchestrator.md`. The rename is behavior-preserving — no test imports the old name and the suite stayed at 3381 passed, 5 skipped. A repo-wide `git grep` confirms no old-name reference survives in `src/` or `tests/`; the only remaining hits are this slice's own task description and the frozen debug case files under `docs/project/debugging/`, which are historical snapshots slated for release-time deletion. The linked spike folder `spikes/debug/agent-identity-from-plan-metadata/` was deleted with this commit, per the archiving policy, because the canonical-source code and the rename are now permanent.
- **Verification:** The quality audit found no stub markers in the persona-path modules, no hardcoded persona literal (both `--- MESSAGE from` occurrences are runtime f-strings), the `TeDDy` fallback intact, and `_print_agent_message` called only from the orchestrator and lifecycle. The Upstream/Downstream audit confirmed the two dispatch callers: `ActionExecutor` forwards `agent_name` for a MESSAGE, while the Textual reviewer's `_execute_silently` redirects `stdout`/`stderr` around `dispatch_and_execute`, so a hand-executed MESSAGE never displays a persona banner — the reviewer is a silent single-action runner, not a sibling banner surface, and needs no forwarder. The bare `Mock()` in the new dispatcher test mirrors the pre-existing `test_action_dispatcher_normalization.py` style (not `MagicMock`, no `mock.patch`, no mock hook), so it is tolerated established style rather than slice-introduced debt. Suite green at 3381 passed, 5 skipped.

## Verification
1. **Interactive banner with an explicit persona**:
   Run `teddy start -a developer -m 'Say hello'`.
   Confirm the agent's MESSAGE prints `--- MESSAGE from Developer ---`.
2. **Pipeline stop and re-print**:
   Run `teddy start --pipeline -m 'Say hello' demo-session`, then `teddy resume -p demo-session`.
   Confirm both prints show `--- MESSAGE from Assistant ---`, the persona a pipeline run defaults to.
3. **Default persona**:
   Run `teddy start -m 'Say hello' demo-session`.
   Confirm the agent's MESSAGE prints `--- MESSAGE from Pathfinder ---`.
