# Bug: Reviewer Context Panel Shows "/ ??? Tokens" for Every Model
- **Status:** Resolved
- **Milestone:** [07-runtime-reliability](../milestones/07-runtime-reliability.md)
- **Vertical Slice:** [04-05-context-metadata](../slices/04-05-context-metadata.md)
- **Specs:** None

## Symptoms
Expected: the reviewer's Context row states the model's real context window beneath the used budget, e.g. `12.4k / 200k tokens`.

Actual: on every turn of every session the window half renders the unknown sentinel, e.g. `12.4k / ??? tokens`, whatever model `llm.model` names. The panel's zero is model-independent, which is the reported "on all models" property; a model id that no catalog resolves keeps the sentinel even after the wiring is repaired.

Minimal reproduction: start a session with any configured model and open the plan reviewer; the Context root's detail pane shows `??? tokens` while the client port already reports a real window for that model.

## Context & Scope
### Regressing Delta
Not a regression. The omission predates the sentinel: `04-05-context-metadata` extended this very call with `session_cost` and never added a window, and `937fba5f refactor(ui): display ??? sentinel for unknown context window and cost` only made the pre-existing zero visible. The seam and the DTO have defaulted `total_window` to `0` since they were introduced.

### Environmental Triggers
None required: the panel's zero is produced by the call site, not by the environment. One per-model condition overlays it — the workspace's `llm.model` (`openrouter/~deepseek/deepseek-flash-latest`, local-only configuration, since `.gitignore` ignores `.teddy`) is absent from LiteLLM's 7214-entry registry in both spellings, so its window also depends on OpenRouter hydration resolving the id.

### Ruled Out
- The reviewer formatter: `populate_context_detail` renders the sentinel only when `ProjectContext.total_window` is `0` or less, so the string is an honest report of a zero.
- The port implementation as the sole cause: `LiteLLMAdapter.get_context_window` is model-dependent (hydrate, then `max_input_tokens` or `max_tokens`, `0` on a miss), so it cannot make every model unknown at once.
- Lost plumbing: `ContextService.get_context` forwards `total_window` to the DTO verbatim, and the funnel threads the planner's own context into the reviewer untouched.

## Diagnostic Analysis
### Causal Model
Verified:
1. The renderer is honest. `populate_context_detail`'s aggregate branch builds the Context row from `total_tokens` and a `window_val` that is `"???"` unless `app.project_context.total_window > 0` (`textual_plan_reviewer_helpers.py:109-117`).
2. One seam, two producers, only one supplies the window. `IGetContextUseCase.get_context` declares `total_window: int = 0`. `session_orchestrator.py:507-517` passes `total_window=total_window`; `planning_service.py:112-122` passes `context_files`, `agent_name`, `current_turn`, `system_prompt_tokens`, `session_root`, `model`, and `session_cost`, and omits `total_window`.
3. The omission is sufficient and model-independent. `ContextService.get_context` forwards the keyword into `ProjectContext(total_window=...)` (`context_service.py:84,148`), whose field defaults to `0`, so the planner's DTO is born with a zero window on every turn for every model.
4. Provenance on a fresh turn routes through that DTO. `SessionLifecycleManager` calls `SessionPlanner.trigger_new_plan` (`session_lifecycle_manager.py:716`), receives the `gathered_context` that `PlanningService.generate_plan` returns, and passes it as `project_context` when it is not `None` (`:725-728`). `SessionOrchestrator._gather_fallback_context` builds a DTO only when none was gathered — a resumed PENDING_PLAN turn — and that path does pass the keyword, so a resumed turn is the one case that would have looked correct.
5. No window value is ever in scope at the seam. `generate_plan` reaches `get_context_window` only at `:192` (pre-emptive hydration, gated on the user interactor), `:339` (the terminal telemetry line), and `:379` (the budget check), all inside `_run_planning_phase`, i.e. after the context was assembled at `:112` and the messages built at `:124`.
6. The terminal surface is a different call. `_display_telemetry` asks the port directly at `:339`, after the hydration at `:192`, so the `• Context:` line is not fed by the DTO at all. The panel's zero and the terminal's value are independent observations of the same port.
7. The port is model-dependent. `LiteLLMAdapter.get_context_window` (`:729`) returns `0` when the resolved id is missing from `litellm.model_cost` after one hydration attempt, otherwise `max_input_tokens` or `max_tokens`.

Root cause: the primary producer never hands the reviewer's DTO a window, so the panel reports the sentinel for every model by construction. The adapter and the registry only decide whether a repaired wiring has a real number to show for a given id.

### Discrepancies
- [x] The reviewer showed an unresolved window for every model while the catalog claims per-model lengths. (Resolved: `PlanningService` omits `total_window` at the shared seam, so the DTO takes its `0` default regardless of the model.)
- [x] Two surfaces rendered the same zero. (Retracted and resolved: they are independent calls to the same port. The panel reads the DTO the planner omits the window from; the terminal asks the port itself after hydration, so the terminal can be right while the panel is wrong.)
- [x] The propagation path could have dropped the value. (Resolved: nothing is dropped; the value is never supplied.)
- [x] `LiteLLMAdapter.get_context_window` could be failing widely. (Resolved: it is model-dependent, so it cannot explain universality; it remains the per-id condition.)
- [x] Whether the workspace's own `llm.model` resolves through OpenRouter hydration once the wiring is repaired. (Resolved: it is an environmental condition, not a defect in this wiring. The id is local-only configuration absent from LiteLLM's registry, so it decides whether a repaired producer has a figure to show for that one id; the structural omission remains the cause of the model-independent sentinel.)
- [x] Whether `PlanningService` can be assembled from doubles for an end-to-end MRE. (Resolved: `PlanningPorts` is a flat seven-field dataclass, and the MRE drives the real `generate_plan` through a seam double that mirrors the single forwarding hop.)
- [x] Which assertion the MRE lands the reproduction on. (Resolved: the panel's own row. With the reader corrected to walk `DetailItem.data`, both the production planner and the untouched replica render `1.3k / ??? tokens` while the client port reported `128000`, so the reproduction is stated in the surface the bug was reported against.)

### Investigation History
1. Searched production source for the literal `??? tokens` shape; observed the only production render site is `textual_plan_reviewer_helpers.py:116`, with test assertions in `test_context_display_helpers.py` and `test_planning_service.py`, which establishes the sentinel as a deliberate unknown-window placeholder rather than a typo.
2. Searched for token-aware rendering and context-window references; observed `ILlmClient.get_context_window` with implementations in `litellm_adapter.py` and catalog hydration in `openrouter_hydrator.py`, narrowing the search space to the lookup and its propagation into `ProjectContext`.
3. Inspected the DTO plumbing and every `total_window` reference in `src/` and `tests/`; observed one production assignment (`session_orchestrator.py:492`) and one pass-through (`context_service.py:84,148`), which rules out a lost field and points at the port implementation.
4. Inspected the adapter's hydration machinery; observed that the hydrator supplies `max_input_tokens` only on a `NotFoundError` retry, which means an unpriced or unregistered model id never receives a window before the reviewer reads one.
5. Compared the keyword list of every production `get_context` call; observed that `planning_service.py:112` is the only reviewer-feeding caller omitting `total_window`, while `session_orchestrator.py:507` supplies it and the `context` export path bypasses both.
6. Read `generate_plan` in full; observed that all three `get_context_window` calls sit after the context assembly at `:112`, inside `_run_planning_phase`, so the value is computed repeatedly per turn and never reaches the DTO.
7. Traced the fresh-turn funnel and checked configuration provenance; observed that `session_lifecycle_manager.py:716-728` threads the planner's `gathered_context` straight into the reviewer, and that `.teddy/` is git-ignored with the workspace's model absent from LiteLLM's registry in both spellings.
8. Built the MRE (`spikes/debug/tui-context-window-unknown/01-context-window-unknown-mre.py`) to drive the real `generate_plan` from a module path through a seam double that mirrors `ContextService`'s single forwarding hop, then render the returned DTO through the real reviewer helper; observed the seam's keyword list was `agent_name, context_files, current_turn, model, session_cost, session_root, system_prompt_tokens` with no `total_window`, and the DTO carried `0` while the port reported `128000`, identically for production and a byte-faithful replica. This both reproduced the defect and established replica fidelity.
9. Corrected the MRE's pane reader after its first run reported `None`; observed that `DetailItem` keeps its row in `self.data` (`{"key", "val", "display_val"}`) and the suite's `read_detail_rows` observer walks exactly that, so the row was read from `data` and both modules then rendered `1.3k / ??? tokens`, landing the reproduction on the surface the bug was reported against.
10. Applied the keyword fix to the replica in its bare form (direct lookup, `_safe_float`, `int` cast); observed the same MRE flip to `dto total_window = 128000` and row `1.3k / 128k tokens` at exit 0 while production stayed on the sentinel, which proved the omission was the whole defect with one file changed.
11. Audited every `total_window` consumer and every seam binding across `src/` and `tests/`; observed the reviewer helper is the only real consumer, every other test mention constructs a DTO by hand, `test_tui_token_count.py` reads `call_args[1]` as a membership dict, `test_planning_service.py:109` asserts only `call_count == 1`, and exactly one binding — `test_planning_service.py:310` — pins the whole call with seven keywords.
12. Read the off-thread invariant and the pre-emptive hydration gate; observed `test_planning_service.py:568-593` requires `get_context_window` to run off the calling thread so a quit can interrupt the wait, and that the author had gated the hydration lookup on `self._user_interactor`. A bare main-thread lookup would therefore freeze silently on an unregistered id — the workspace's own case — before any waiting indicator exists, so the shipped fix wraps the lookup instead of hoisting it.
13. Read the interruptible-call utility and the phase's own call convention; observed `run_interruptible(func: Callable[[], T]) -> T` takes a plain zero-argument callable, forwards results and errors unchanged, and is already imported at module scope, so the final shape is `int(self._safe_float(run_interruptible(lambda: self._llm_client.get_context_window(model=model))))`.
14. Re-expressed the replica in that interruptible shape and re-ran the MRE; observed the row flip to `1.3k / 128k tokens` at exit 0, which proved the shape that ships rather than the bare one and avoided shipping a fix whose replica proved something else.
15. Applied the proven fix to `src/teddy_executor/core/services/planning_service.py`, extended the seam's whole-call equality with `total_window=128000`, and added `test_generate_plan_hands_the_reviewer_dto_the_model_context_window`; observed the MRE pass against production and `make test` report `3139 passed, 5 skipped`, confirming the audit's claim that only one existing binding moved.

## Solution
### Root Cause
`PlanningService.generate_plan` assembled the reviewer's `ProjectContext` at the shared `IGetContextUseCase.get_context` seam without `total_window`, so the DTO took that field's `0` default on every fresh turn and `populate_context_detail` rendered its honest unknown-window sentinel for every model. The orchestrator's rival producer at `session_orchestrator.py:507` did pass the keyword, but the fresh-turn funnel hands the planner's own DTO straight to the reviewer (`session_lifecycle_manager.py:716-728`), so the omission was the entire defect: the adapter's per-model lookup only decides whether a repaired wiring has a real figure to show for a given id.

The fix was proven in the sandbox replica (`spikes/debug/tui-context-window-unknown/replica_planning_service.py`) and then applied directly to production (`src/teddy_executor/core/services/planning_service.py:111-127`): resolve the window once immediately before the seam through `_safe_float` over an interruptibly-run `get_context_window`, and pass `total_window=total_window`. The preserved MRE (`spikes/debug/tui-context-window-unknown/01-context-window-unknown-mre.py`) drives the same verdict on either module, flipping from `1.3k / ??? tokens` (exit 1) to `1.3k / 128k tokens` (exit 0).

The lookup is wrapped in `run_interruptible` rather than called bare, and the reason is measured rather than stylistic. `get_context_window` is a dictionary read for a registered model, but an unregistered id — the workspace's own configuration — triggers the hydrator's catalog fetch, and a bare call on the main thread would block there before any waiting indicator exists, which reads as a silent freeze. The pre-emptive hydration block at `:190` already treats that call as unsafe to run unconditionally, which is why it sits behind an interactor gate; the panel, however, renders whether or not an interactor is present, so gating was not available and wrapping was. The cost is one daemon thread per turn beside the completion's own.

Recurrence guard: this is a producer silently omitting a seam keyword whose DTO field defaults to zero. No new structural hook was added, because such a check has no declared per-seam contract to read and would report healthy producers as violations. The deterministic guard instead lives where the contract already is: the seam's whole-call equality in `test_planning_service.py` now pins `total_window=128000`, so any future omission reddens the suite, and `test_generate_plan_hands_the_reviewer_dto_the_model_context_window` states the invariant in domain terms so a reader knows why the field belongs there.

Deferred cleanup: the pre-emptive hydration block at `planning_service.py:190-192` is now redundant for the interactor path, because this lookup warms the same catalog cache earlier and unconditionally. Its comment stays factually true and retiring it changes worker-phase behaviour, so it was left standing rather than folded into this fix. The residual cost once the cache is warm is one dictionary read, so it is recorded here against milestone 07 instead of being treated as blocking.

### Affected Components
- `PlanningService` (`src/teddy_executor/core/services/planning_service.py`): resolves the model's window on the interruptible worker and threads it at the seam. One additional `get_context_window` call per turn, off the calling thread.
- `IGetContextUseCase.get_context` / `ContextService.get_context`: contract unchanged. The keyword already existed with a `0` default and is forwarded verbatim, so the `context` export path and the orchestrator producer are untouched.
- `populate_context_detail` (`adapters/inbound/textual_plan_reviewer_helpers.py`): unchanged. On the fresh-turn path it now receives a positive window and renders `128k` instead of the sentinel; an unregistered id still renders the sentinel honestly.
- `LiteLLMAdapter.get_context_window`: unchanged. Called once more per turn, and its per-model answer now reaches the reviewer's DTO instead of being discarded.
- `_display_telemetry` and `_check_context_budget`: unchanged. Both still ask the port directly, so the terminal line and the budget check keep their existing behaviour.
- `tests/suites/unit/core/services/test_planning_service.py`: the seam's `assert_called_once_with` gained `total_window=128000`, and the new regression test asserts the window the planner hands the DTO.
