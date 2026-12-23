# Component Design: PlanningService
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/planning_service.py`](/src/teddy_executor/core/services/planning_service.py)

## Purpose
Implements the `IPlanningUseCase` inbound port. It gathers project context, resolves the agent system prompt, calls the LLM, and persists the generated plan to the turn directory, following a pure context model with no injected instructions.

## Consumers
- [`SessionPlanner`](./session_planner.md): Calls `generate_plan` to start a turn's planning phase.
- [`SessionLifecycleManager`](/src/teddy_executor/core/services/session_lifecycle_manager.py): Consumes the planning use case through the session ports bundle.
- [CLI Adapter](../../adapters/inbound/cli.md): Drives planning for the interactive and manual flows.
- [Composition Root](/src/teddy_executor/container.py): Registers `PlanningService` and binds it to `IPlanningUseCase`.

## Dependencies
- [`IGetContextUseCase`](../ports/inbound/get_context_use_case.md): Gathers the project context payload.
- [`ILlmClient`](../ports/outbound/llm_client.md): Requests completions, token counts, and costs.
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Writes `input.md` and `plan.md`.
- [`IConfigService`](../ports/outbound/config_service.md): Resolves the `agents` block and model settings.
- ``resolve_agent_llm_overrides` and `resolve_effective_model``: Resolve the persona overlay and the effective model by the pinned precedence.
- [`IPromptManager`](/src/teddy_executor/core/ports/outbound/prompt_manager.py): Resolves the agent prompt and persists telemetry.
- ``resolve_action_mode`` and ``allowed_actions_for``: Resolve the turn's stored action mode and its allow-list projection, so the prompt fetch renders the active mode's MRP template.
- [`IUserInteractor`](../ports/outbound/user_interactor.md): Displays telemetry and renders the waiting region around the model call.
- [`ISessionManager`](../ports/outbound/session_manager.md): Resolves session and turn context manifests.
- ``Money``: Supplies `format_cost_usd`, `format_cached_share`, and `resolve_session_cost`, which render the telemetry money, its cache suffix, and the recorded-cost decision, so the terminal, the guardrail notice, and the reviewer share one answer.

## Class Invariants
- `pure_context_model`: The service never injects user instructions into the LLM `messages` or `input.md`.
- `single_gather_per_turn`: Project context is gathered exactly once and threaded to the caller.
- `empty_completion_records_then_raises`: A turn issues exactly one completion attempt — there is no empty-content retry loop — and an empty or whitespace-only response still persists its billed cost and an empty `plan.md` before `EmptyModelResponseError` is raised, so the lifecycle records a validation-failure turn carrying the canonical hint and auto-replans instead of discarding the attempt.
- `cost_accumulation`: Every billed attempt accumulates into the turn cost.
- `recorded_cost_signal`: `generate_plan` persists `meta["cost_recorded"]=True` when the adapter marked the response (`_teddy_cost_recorded is True`), so a later turn shows the accumulated figure even for an unpriced model.
- `display_gate`: `_display_telemetry` renders whatever `resolve_session_cost` returns, formatted by `format_cost_usd`, so the figure depends only on whether the turn recorded a cost or the model is priced — never on `cumulative_cost > 0` and never on whether the context window resolved. A recorded free-model `0.0` stays visible as `$0.0000` and a genuinely unpriced model stays `$???`, while the `• Context:` row keeps its own window gate because tokens against a window are a different fact from money.
- `primitive_serialization`: All metadata is cast to primitive types before serialization.
- `preflight_every_turn`: The local preflight check runs on every turn, so a persona switched mid-session is always validated. There is deliberately no process-wide cache.
- `effective_model_precedence`: The effective model resolves from `meta["model_override"]`, then the persona entry, then `llm.model`, through `resolve_effective_model`. The carried `meta["model"]` is display data only and never a resolution input.
- `telemetry_model_precedence`: `_display_telemetry` shows `meta["actual_model"]` first for an already-answered turn, then the freshly resolved effective model, then the carried `meta["model"]` as a display fallback, then `llm.model`, so a stale stamp from an earlier sitting never outranks the model the turn actually runs.
- `model_threaded_everywhere`: The single resolved model feeds the completion, the cost lookup, the budget check, telemetry, the token count, and the gathered context.
- `budget_guard`: A request that strictly exceeds the model context window raises before the LLM call.
- `image_budget_correction`: The counted request total is corrected through `correct_image_token_total(token_count, model, attachments)` before telemetry renders it and before `_check_context_budget` compares it, so the reviewer's `• Context:` figure and the guardrail total resolve to the same family-aware number instead of litellm's flat per-image charge. A text-only turn passes its count through unchanged.
- `interruptible_planning_phase`: The hydration, token count, image-total correction, telemetry, budget, and completion calls run on a daemon worker, so the calling thread waits on a future that a quit can interrupt.
- `cache_suffix_gate`: `_display_telemetry` appends the suffix `format_cached_share` returns, so the guard — a recorded positive figure plus two positive cumulative counts — and the `min(100, round(...))` rounding live in one function the reviewer's Session Cost row also calls, and the terminal cannot state a percentage the panel contradicts. `$???`, a recorded free-model `$0.0000`, a zero denominator, and an absent or zero cache all render suffix-free, because an unrecorded or zero cost has no spend for a ratio to attribute.
- `estimate_versus_usage`: The pre-call `token_count` stays the request estimate that feeds the context-budget check; provider accounting arrives separately through `get_token_usage` as a `TokenUsage` and never overwrites the estimate.
- `waiting_bracket`: `_perform_generation_with_retry` brackets its single completion attempt with `begin_waiting` and a `finally`-guarded `_close_wait`. `completed` flips true only on a non-blank success, and `_close_wait` erases with `end_waiting` on the default path — on success and on a completion failure where `completed` stays false — but a held generation that succeeds leaves the region open for the caller to erase once the plan is visible, and an `ImageRejectionCandidateError` leaves it open too (`keep_region`), because the image fallback retries immediately and its `begin_waiting` only relabels the open region instead of erasing and redrawing the spinner.
- `interrupt_erase`: That bracket runs on the interruptible worker, while a quit raises `KeyboardInterrupt` on the waiting thread, so `_run_interruptible_generation` erases there too, guarded on the injected interactor and before the boundary prints the quit notice. The worker's late `finally` then finds the region already claimed, so the second erase is a no-op rather than a second stop.
- `turn_banner`: `generate_plan` prints the turn header as `[{turn}] {natural_name}` only. The persona is stated once per run by the startup identity block, so no durable per-turn surface repeats it; the transient line names it live through `waiting_label`.
- `image_content_parts`: `generate_plan` sends the plain `full_context` string whenever `ProjectContext.attachments` is empty; otherwise the request body is one `text` part plus, per attachment, a `text` label naming the path and digest immediately followed by an `image_url` part carrying the bytes, so an image travels directly after its label and no attachment ever floats free of the name that identifies it.
- `image_bytes_from_context_or_disk`: `_build_user_content` sources an attachment's bytes from `ProjectContext.attachment_data` when the map holds them — a URL image whose bytes exist only in the fetch — and falls back to `IFileSystemManager.read_file_bytes` for a local image, so a URL attachment embeds without a byte source on the planning ports.
- `image_detail_placement`: A non-blank `read.image_detail` (`low` or `high`) is placed inside the `image_url` object as `detail`, and a blank one omits the key entirely, because `detail` is an image-request field rather than a completion-level parameter and the portable values are only `low`/`high`. A text-only request stays byte-identical.
- `image_degradation`: A completion failure that may be an image rejection degrades the turn instead of failing it. On an `ImageRejectionCandidateError`, the named digests are stripped, `input.md` is rewritten, and the request retried exactly once; only a passing confirmation records those digests for the model (`meta["images_unsupported"]`, a `(model → digests)` map, deduped), because the retry clearing the failure proves the image was the cause. A still-failing confirmation surfaces its own failure instead of the superseded image rejection, so an unrelated fault is reported as itself, and a second rejection on the confirmation is translated to `LlmApiError` from its own provider `cause`. The first attempt leaves the wait region open across the retry so the spinner is relabelled instead of erased and redrawn; the confirmation's failure erases the kept region before the error propagates. A digest the model already refused is degraded before sending — no bytes, no retry — while a different image in the same turn is still sent, because the record is keyed by `(model, digest)`. The record is session-scoped and cleared on resume so a provider that gained capability, or a model switched between sittings, is re-evaluated.
- `announce_once`: A turn renders its telemetry block exactly once. The degraded image retry re-enters the planning phase that owns the single render call, so it would otherwise print a second Model / Context / Session Cost block; instead `_run_generation_with_image_fallback` passes `display_telemetry=False` on that retry, so the block announces the request the user waited on and the silent continuation reuses the first announcement.
- `mode_aware_prompt_fetch`: `generate_plan` resolves the stored action mode from the turn metadata through `_fetch_system_prompt` and threads its allow-list into `fetch_system_prompt`, omitting the keyword for the unrestricted `execute` mode so existing call shapes stay unchanged.

## Inbound Ports
- **`IPlanningUseCase`**: Exposes `generate_plan(...)`.

## Outbound Ports
None declared directly — the service consumes the ports bundled in `PlanningPorts`, listed under Dependencies.

## Data Contracts
- **`PlanningPorts`** (`teddy_executor.core.domain.models.planning_ports`): The injected DTO bundling context, LLM, file system, config, prompts, user interactor, and session manager.
- **`ProjectContext`** (`teddy_executor.core.domain.models.project_context`): The gathered context returned to the caller.
- **Return tuple:** `(plan_path, turn_cost, project_context)`.
- **`read.image_detail`**: The optional image-request quality hint (`low` or `high` from `IConfigService`), placed inside each `image_url` object; a blank value omits the key.
- **`waiting_label(agent_name) -> str`**: The transient line's wording, `Waiting for {agent} to respond...`. It is the only per-turn surface naming the persona.
- **`TokenUsage`** (`teddy_executor.core.domain.models.token_usage`): The provider accounting read from the completion and persisted into `meta.yaml`; never the request estimate.
- **`ConfigurationError`** (`teddy_executor.core.domain.models.exceptions`): Raised when request strictly exceeds the model context window budget.
- **`ImageRejectionCandidateError`** (`teddy_executor.core.domain.models.exceptions`): Raised by the client when a permanent, non-auth failure hit a request that carried an image part, carrying the `model`, the `digests`, and the original `cause`; caught here to strip the named digests, retry once, and record them only on success.
- **`EmptyModelResponseError`** (`teddy_executor.core.domain.models.exceptions`): A `TeddyError` raised when the completion returns empty or whitespace-only content, carrying the canonical hint that reaches the model on the replan turn.

## Operations

### `generate_plan(user_message, turn_dir, context_files=None, *, hold_wait=False) -> tuple[str, float, ProjectContext]`
- **Preconditions:** `turn_dir` exists; the agent prompt file exists in the turn directory.
- **Postconditions:** Resolves the persona overlay and the effective model once, threads that model into the token count, the context gathering, the completion, the cost lookup, the budget check, and telemetry, writes `plan.md` and `input.md`, updates `meta.yaml` telemetry (including `cost_recorded` when the adapter marked the response), and returns the plan path, the turn cost, and the gathered `ProjectContext`. It also reads `get_token_usage(response)` off the same completion response the cost lookup inspects and threads the resulting `TokenUsage` into `update_meta`, so the turn's provider accounting persists beside its cost. The gather receives a `session_root` derived once from the turn directory, so the DTO carries the rendering session's root, and a `session_cost` resolved by `resolve_session_cost` from the turn's own `meta.yaml` before the completion runs, so the reviewer's Context row states what the session had spent up to this turn rather than a total for a turn that has not happened yet. When the gathered context carries image attachments, the request body is an ordered content-part list (text prefix, then a label plus image part per attachment) rather than one string; each attachment's bytes come from `ProjectContext.attachment_data` when present and from `read_file_bytes` otherwise, and a configured `read.image_detail` rides inside each `image_url` object while an unset one omits the key. If the completion raises `ImageRejectionCandidateError`, the turn degrades: the named digests are stripped, `input.md` is rewritten, and the request retried exactly once — a passing confirmation records those digests for the model, while a still-failing confirmation surfaces its own failure, translating only a second rejection from its own provider cause. The retry renders no second telemetry block, so the turn announces itself once. The returned `ProjectContext` reflects the degraded state actually sent. An empty or whitespace-only completion is not retried: the attempt's telemetry, `update_meta` cost, and empty `plan.md` persist before `EmptyModelResponseError` is raised, so the session records a billed validation-failure turn and auto-replans from the canonical hint. The blocking network phase runs on the interruptible daemon worker, so the calling thread waits on a future instead of a raw socket read. With `hold_wait` set, a successful generation leaves the transient wait region open for the caller to erase once the plan is visible, while a failure or interrupt still erases it.
- **Exceptions:**
  - `ConfigurationError`: Configuration is invalid or request exceeds context window budget.
  - `EmptyModelResponseError`: The completion returned empty or whitespace-only content; raised after the attempt's cost and empty `plan.md` persist, so the lifecycle records a validation-failure turn and replans from the canonical hint.
  - `FileNotFoundError`: System prompt file is missing in turn directory.
  - `KeyboardInterrupt`: User quits while the planning wait is pending.

### `_run_interruptible_generation(messages, model, meta, llm_overrides, *, agent_name, hold_wait=False, attachments=(), display_telemetry=True) -> tuple[Any, int, str, float]`
- **Preconditions:** `messages` holds the assembled system and context messages; `model` is the resolved effective model; `meta` carries the turn telemetry; `llm_overrides` is the persona overlay; `agent_name` names the persona the waiting label announces; `attachments` carries the turn's image attachments so the worker can correct the counted total.
- **Postconditions:** Runs `_run_planning_phase` through `run_interruptible`, so the blocking network phase happens on the `interruptible-call` daemon worker while this thread polls a future. It forwards `hold_wait`, `attachments`, and `display_telemetry` to `_run_planning_phase` unchanged and returns the worker's response, token count, plan content, and turn cost unchanged.
- **Exceptions:**
  - `KeyboardInterrupt`: A quit interrupted the wait. The region is erased on this thread first when an interactor is injected, so the boundary notice cannot land on the spinner line, and the interrupt is then re-raised unchanged.
  - Any completion failure: forwarded from the worker and re-raised unchanged, after the worker's own `finally` has handled the region — closed, unless an image retry keeps it open.

### `_run_planning_phase(messages, model, meta, llm_overrides=None, *, agent_name, hold_wait=False, attachments=(), display_telemetry=True) -> tuple[Any, int, str, float]`
- **Preconditions:** `messages` holds the assembled system and context messages; `model` is the resolved effective model; `meta` carries the turn telemetry; `llm_overrides` is the persona overlay (empty or `None` for a project without an `agents` block); `agent_name` names the persona whose response the waiting label announces; `attachments` carries the turn's image attachments.
- **Postconditions:** Hydrates through `get_context_window`, counts tokens, corrects the count through `correct_image_token_total` with the attachments, displays telemetry only when `display_telemetry` is set (the default; the degraded retry clears it), checks the context budget, and performs the single completion attempt, all on a daemon worker. The correction runs before both the telemetry display and the budget check, so the `• Context:` figure and the guardrail total read the same family-aware number. It forwards `agent_name` and `hold_wait` unchanged, so the wait opened below it names the answering persona and honours the caller's hold. Returns the response, the corrected token count, the plan content, and the turn cost.
- **Exceptions:**
  - `ConfigurationError`: Assembled request token count exceeds the context window.

### `_check_context_budget(token_count, model) -> None`
- **Preconditions:** `token_count` is the assembled request token count; `model` is the resolved model.
- **Postconditions:** Returns normally when the context window is unknown or the request fits; the guardrail never calls the LLM.
- **Exceptions:**
  - `ConfigurationError`: Token count strictly exceeds positive context window limit.

### `_perform_generation_with_retry(messages, model, llm_overrides=None, *, agent_name, hold_wait=False) -> tuple[Any, str, float]`
- **Preconditions:** `messages` holds the assembled system and context messages; `model` is the resolved effective model; `llm_overrides` is the persona overlay (empty or `None` for a project without an `agents` block), forwarded to the attempt; `agent_name` names the persona whose response the waiting label announces.
- **Postconditions:** Issues exactly one completion attempt; an empty completion is not retried here but returned with its cost and empty plan content so `generate_plan` can persist and raise. Opens one waiting region before the attempt and closes it in a `finally` through `_close_wait`, which erases with `end_waiting` on the default path — on success and on a completion failure where `completed` stays false — but leaves it open when `hold_wait` is set and the generation succeeded, or when the attempt raised `ImageRejectionCandidateError` (`keep_region`), because the image fallback retries immediately. `completed` flips true only on a non-blank success. Returns the response, the plan content, and the attempt's turn cost.
- **Exceptions:**
  - `KeyboardInterrupt`: The wait was quit; the wrapping seam erases the region on the interrupting thread before the interrupt propagates.
  - `ImageRejectionCandidateError`: Propagated unchanged while the region stays open, because the image fallback retries immediately and relabels the open region.
  - Any other completion failure: re-raised unchanged after the region closes, so a traceback never interleaves with the animation.
