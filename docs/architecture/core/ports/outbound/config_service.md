# Component Design: IConfigService
- **Status:** Implemented
- **Classification:** Core Outbound Port
- **Source:** [`src/teddy_executor/core/ports/outbound/config_service.py`](/src/teddy_executor/core/ports/outbound/config_service.py)

## Purpose
Defines the outbound port for retrieving and persisting application configuration and secrets. It hides the storage layer (a YAML file plus a `.env` file) from the core so services read settings without knowing the backing format.

## Consumers
- [`LiteLLMAdapter`](../../../adapters/outbound/litellm_adapter.md): Reads `llm.*` settings and the API key.
- ``ActionPorts``: Carries an optional `IConfigService` into the action layer.
- [`SessionLoopGuard`](../../services/session_loop_guard.md): Reads the turn and cost guardrail limits.
- [`SessionPruningService`](../../services/session_pruning_service.md): Reads the `auto_pruning.*` settings.
- [`SessionService`](../../services/session_service.md): Reads session and provider settings.
- [CLI Adapter](../../../adapters/inbound/cli.md): Reads and persists settings during `init`, `start`, and `resume`, and reads `update.index_url` read-only during `update`.

## Dependencies
None — this port declares no injected dependencies.

## Class Invariants
- `abstract_base_class`: The port is an `ABC`; every implementing adapter overrides all four operations.
- `non_mutating_reads`: `get_config_path` and `get_setting` never mutate storage.
- `secret_isolation`: `set_env_variable` writes a secret to `.env` without mutating `os.environ`.

## Inbound Ports
None — this is an outbound (driven) port.

## Outbound Ports
- **`IConfigService`**: The driven contract consumed by core services and implemented by outbound adapters.

## Data Contracts
- **Configuration keys:** `yolo_default` (bool); `editor` (str, default ""); `execute.default_timeout_seconds` (float, default 60.0); `execute.max_output_lines` (int, default 100); `edit.similarity_threshold` (float, default 0.95); `read.max_lines` (int, default 1000); `read.image_detail` (str, default "", one of low/high, blank omits the request key); `plan.max_lines` (int, default 1500); `research.max_results` (int, default 5); `context.max_depth` (int, default 3, 0 = omit tree); `context.max_children` (int, default 20); `workspace.init` (bool, default true); `workspace.pre-commit` (bool, default true); `workspace.pull` (bool, default true); `checks.prompts` (bool); `checks.templates` (bool); `checks.update` (bool); `update.index_url` (str, default ""); `guardrails.enabled` (bool); `guardrails.max_turns` (int); `guardrails.max_session_cost` (float); `guardrails.message_reset` (bool); `auto_pruning.enabled` (bool); `auto_pruning.resources_context_threshold` (int, default 8000); `auto_pruning.prune_validation_failures` (bool); `auto_pruning.preserve_message_turns` (bool); `auto_pruning.max_history_retention` (int, default 7, ceiling on retained turns); `auto_pruning.retention_batch` (int, default 5, minimum 1, oldest turns dropped together once the ceiling is exceeded); `llm.*` (passed through to LiteLLM).
- **Canonical defaults:** [`config_schema.py`](/src/teddy_executor/core/domain/models/config_schema.py) is the single source of truth for every declared key, its type, its range, and its default. The key table above mirrors that schema, and a test asserts the two never drift.
- **`llm.*` passthrough:** Every `llm.*` key bypasses the typed schema and reads from the live merged mapping on each `get_setting` call. A construction-time snapshot would go stale after a mid-run `.env` write.
- **Action-mode keys:** `default_mode` and `modes` are undeclared keys read through the live merged mapping, so the bundled baseline supplies the defaults. Mode resolution validates every entry: missing `modes` or `default_mode` falls back to the bundled built-ins and `execute`, a non-dict `modes` is ignored, and an unknown or `MESSAGE` action name or non-list `actions` raises `InvalidModeActionError`; an unknown requested or `default_mode` name raises `UnknownModeError`, and a stored mode removed from configuration raises `StoredModeUnavailableError` — all `TeddyError` subclasses.
- **`ConfigurationError`** (`Exception`): Raised on invalid configuration structure or corrupted schema values.

## Operations

### `get_config_path() -> str`
- **Preconditions:** None.
- **Postconditions:** Returns the path to the configuration file.

### `get_setting(key, default=None) -> Optional[Any]`
- **Preconditions:** `key` is a non-empty string.
- **Postconditions:** Returns the stored value, else `default`, else `None`. A declared key resolves through the typed schema, which supplies the canonical default. An undeclared key and every `llm.*` key fall back to the live merged mapping.
- **Exceptions:** None — the contract guarantees a return value.

### `set_setting(key, value) -> None`
- **Preconditions:** `key` is a non-empty string.
- **Postconditions:** Updates and persists the value and refreshes the in-memory cache; dot-notation addresses nested keys.
- **Exceptions:**
  - `OSError`: File is unwritable.
  - `yaml.YAMLError`: File is corrupt or serialization fails.

### `set_env_variable(name, value) -> None`
- **Preconditions:** `name` is a non-empty environment-variable name.
- **Postconditions:** Persists the secret to the `.env` file in the config directory and leaves `os.environ` untouched.
- **Exceptions:**
  - `OSError`: Target `.env` file is unwritable.
