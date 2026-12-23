# Component Design: PromptManager
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/prompt_manager.py`](/src/teddy_executor/core/services/prompt_manager.py)

## Purpose
Implements the `IPromptManager` outbound port. It resolves agent prompts, composes the final system prompt by appending the shared MRP base prompt rendered for the active action mode, resolves the user request for a turn, and persists turn telemetry metadata into `meta.yaml`.

## Consumers
- [`SessionService`](./session_service.md): Calls `fetch_system_prompt` when composing the session-root prompt and `update_meta` when persisting turn telemetry.
- [`PlanningService`](./planning_service.md): Calls `fetch_system_prompt` to build the LLM system prompt.
- [`SessionOrchestrator`](./session_orchestrator.md): Calls `fetch_system_prompt` during the turn transition.
- [`SessionPorts`](/src/teddy_executor/core/domain/models/planning_ports.py): Declares `prompts: IPromptManager` in the session ports bundle.
- [CLI Adapter](../../adapters/inbound/cli.md): Resolves the composed prompt for the `get-prompt` command and the session handlers.
- [Composition Root](/src/teddy_executor/container.py): Registers `PromptManager` against `IPromptManager`.

## Dependencies
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Reads agent prompt files, re-persists a deleted session-root prompt, and persists `meta.yaml`.
- [`IUserInteractor`](../ports/outbound/user_interactor.md): Optional collaborator for prompting the user when instructions are missing.
- `importlib.resources` (stdlib): Loads the bundled `MRP.md.j2` template through the `Traversable` contract.
- `jinja2` (external): Renders the bundled MRP template with the active allow-list as the `actions` set (`trim_blocks`, `lstrip_blocks`, `keep_trailing_newline`, strict undefined variables), imported lazily on first render.
- `yaml` (external): Serializes the turn metadata dictionary.
- ``Shared Path Utilities``: Supplies `match_prompt_stem`, so both prompt lookups resolve a file by its casefolded stem and prefer Markdown instead of constructing an expected filename.

## Class Invariants
- `verbatim_session_prompt`: When a session-root prompt file exists, `fetch_system_prompt` returns it unchanged and never re-composes it.
- `session_heal_on_fallback`: When the session-root prompt file is absent but the canonical `.teddy/prompts/` source resolves, `fetch_system_prompt` re-persists the composed value at the session root under the source basename, so the Option A invariant heals after a manual deletion.
- `mrp_appended_once`: The MRP base prompt is appended only on the lazy-compose fallback path, after the agent content and separated by a `---` rule.
- `mode_filtered_template`: The bundled `MRP.md.j2` template renders with the active allow-list as the `actions` set; an omitted `allowed_actions` renders the seven actionable actions, and an empty set renders the message-only envelope. A template compile or render failure surfaces as `PromptTemplateError` (a `TeddyError`).
- `legacy_short_circuit`: A resolved prompt that already carries `<response_format>` is returned unchanged, without the MRP block.
- `single_sourced_assembly`: Both composition entry points delegate to `_assemble_composed_prompt`, so the composed prompt cannot drift.
- `mrp_fail_fast`: A missing `MRP.md.j2` resource raises `FileNotFoundError` rather than returning a degraded prompt.
- `verbatim_session_prompt`: `fetch_system_prompt` returns an existing session-root prompt verbatim; `force_recompose=True` skips that read, re-resolves the prompt from `.teddy/prompts/` with the active allow-list, and re-persists it — the seam `SessionService.set_session_agent` uses on a persona or mode switch.
- `usage_int_coercion`: `update_meta` coerces `prompt_tokens` and `cached_tokens` to `int` inside its numeric guard and defaults absent usage to a zeroed `TokenUsage`, so a provider that reports nothing persists `0` rather than a mock repr or a guess.
- `casefolded_stem_lookup`: Both lookups select a prompt file through `match_prompt_stem` rather than by building a filename from the agent name, because the session keeps the casing it recorded and a case-insensitive filesystem would answer a wrong guess instead of failing.
- `turn_cost_accumulation`: `update_meta` adds the attempt's `turn_cost` to any already-recorded value in `meta`, so repeated planning attempts in the same turn directory accumulate their billed cost instead of overwriting the earlier attempt.

## Inbound Ports
None — this is a concrete implementation of an outbound port.

## Outbound Ports
- **`IPromptManager`**: The driven contract this service implements. The interface lives in `src/teddy_executor/core/ports/outbound/prompt_manager.py`.

## Data Contracts
- **`meta.yaml` mapping**: `agent_name`, `turn_cost`, `token_count`, `model`, `actual_model`, `finish_reason`, plus the provider usage counters `prompt_tokens` and `cached_tokens` (integers; absent provider data persists as `0`). The `cumulative_*` pair is added later by `SessionService` when it advances the turn.
- **`TokenUsage`** (`teddy_executor.core.domain.models.token_usage`): The optional sixth argument of `update_meta`; absent means a zeroed `TokenUsage`.
- **Return of `fetch_system_prompt`**: The composed system prompt string, or an empty string when no agent prompt resolves.

## Operations

### `fetch_system_prompt(agent_name, turn_path) -> str`
- **Preconditions:** `agent_name` is a non-empty string; `turn_path` is the current turn directory.
- **Postconditions:** Returns the session-root prompt verbatim when it exists. Otherwise resolves the agent content from `.teddy/prompts/`, re-persists the composed prompt at the session root under the source basename, and returns the assembled prompt. Returns an empty string when no agent prompt resolves.
- **Exceptions:**
  - `FileNotFoundError`: Required `MRP.md.j2` protocol template is missing when composition is required.
  - `PromptTemplateError`: The bundled MRP template failed to compile or render.

### `compose_system_prompt(agent_name) -> Optional[str]`
- **Preconditions:** `agent_name` is a non-empty string.
- **Postconditions:** Returns the assembled prompt from the canonical `.teddy/prompts/` source without a turn path, or `None` when no content resolves.
- **Exceptions:**
  - `FileNotFoundError`: Required `MRP.md.j2` protocol template is missing when composition is required.
  - `PromptTemplateError`: The bundled MRP template failed to compile or render.

### `resolve_message(user_message, turn_path) -> Optional[str]`
- **Preconditions:** `turn_path` is the current turn directory.
- **Postconditions:** Returns the user message, the turn-one `initial_request.md` content, or an empty string for a continuation signal. Returns `None` for empty interactive input.

### `update_meta(meta, response, token_count, turn_cost, meta_file_path, token_usage=None) -> None`
- **Preconditions:** `meta` is a dictionary; `meta_file_path` is writable; `token_usage` is a `TokenUsage` or `None`, where `None` means a zeroed one.
- **Postconditions:** Adds the attempt's `turn_cost` to any value already present in `meta`, records token count, the provider's `prompt_tokens` and `cached_tokens`, the configured model, the actual serving model, and the finish reason, then persists the scrubbed metadata. The sixth parameter is additive and defaulted, so the five-argument call sites stay valid.

### Mode-aware composition
- `compose_system_prompt(prompt_name, allowed_actions=None)` and `fetch_system_prompt(agent_name, turn_path, allowed_actions=None, force_recompose=False)` accept an optional allow-list that renders as the template's `actions` set; omitting it renders all seven actionable actions and preserves the unrestricted `execute` behavior.
- `fetch_system_prompt` returns an existing session-root prompt verbatim. `force_recompose=True` skips that verbatim read, re-resolves the prompt from `.teddy/prompts/`, renders the template with the supplied allow-list, and re-persists the composed prompt at the session root.
- `PromptTemplateError` (a `TeddyError`) wraps any Jinja2 compile or render failure, so a broken template surfaces as a domain error instead of emitting a partial prompt.
