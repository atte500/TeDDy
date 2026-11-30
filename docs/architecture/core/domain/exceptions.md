# Component Design: Domain Exceptions
- **Status:** Implemented
- **Classification:** Core Domain
- **Source:** [`src/teddy_executor/core/domain/models/exceptions.py`](/src/teddy_executor/core/domain/models/exceptions.py)

## Purpose
Declares the exception vocabulary raised across the boundary: one declared root (`TeddyError`) that every new domain rejection joins, plus the concrete failure types that carry the payload a caller needs to react without parsing a message.

## Consumers
- [`SessionService`](../services/session_service.md): Raises `InvalidSessionNameError` when a session folder fragment cannot serve as one portable path segment.
- [`EditSimulator`](../services/edit_simulator.md): Raises `SearchTextNotFoundError` and `MultipleMatchesFoundError` when an EDIT cannot resolve to a unique block.
- [`PypdfExtractor`](../../adapters/outbound/pypdf_extractor.md): Raises `PdfExtractionError` for every parse outcome it cannot turn into text.
- [`LocalFileSystemAdapter`](../../adapters/outbound/local_file_system_adapter.md): Raises `FileAlreadyExistsError` when a create or move would clobber an existing path.
- [`WebSearcherAdapter`](../../adapters/outbound/web_searcher_adapter.md): Raises `WebSearchError` for a failed search.
- [`WebContentCacheAdapter`](../../adapters/outbound/web_content_cache_adapter.md) and [`WebContentService`](../services/web_content_service.md): Raise `WebContentCacheError` when a fetched body cannot be persisted.
- [`LocalAgentCatalog`](../../adapters/outbound/local_agent_catalog.md): Raises `AgentCatalogError` when the workspace roster cannot be listed.
- [`YamlConfigAdapter`](../../adapters/outbound/yaml_config_adapter.md), [`LiteLLMAdapter`](../../adapters/outbound/litellm_adapter.md) and the [CLI Adapter](../../adapters/inbound/cli.md): Raise and report `ConfigurationError` for invalid or missing configuration.
- `core/utils/pdf.py`: Re-raises `PdfExtractionError` behind the PDF text utility.

## Dependencies
None. The module imports only `typing`.

## Class Invariants
- `payload_preservation`: Every error that has a caller-actionable context stores it as a public attribute (`source`, `content`, `file_path`, `session_root`, `original_exception`, `fragment`, `reason`), so no caller has to parse a message.
- `message_composition`: `InvalidSessionNameError` composes `Invalid session name '<fragment>': <reason>` itself, so its raising site passes a reason rather than a pre-formatted string and the boundary renders the rejection without any knowledge of the wording.
- `root_is_declaration_only`: `TeddyError` is the declared root every new domain or boundary error must join, but no module under `src/` currently imports it by name, so it is today a declaration rather than a catch target.
- `builtin_descent_pending`: `SearchTextNotFoundError`, `FileAlreadyExistsError`, `MultipleMatchesFoundError`, `WebSearchError` and `ConfigurationError` still descend from built-ins (`ValueError`, `FileExistsError`, `Exception`) instead of the root; consolidating them is scheduled in Milestone 06 and this module is where that change lands.

## Inbound Ports
None — this module declares exception types and exposes no behaviour.

## Outbound Ports
None — the module declares no injected dependencies.

## Data Contracts
- **`TeddyError`** (`Exception`): The project root base exception for domain and boundary failures. No payload.
- **`PdfExtractionError`** (`TeddyError`): `source: str` names the PDF that could not be parsed; the message is passed through unchanged.
- **`SearchTextNotFoundError`** (`ValueError`): `content: str` carries the text the failed EDIT searched.
- **`FileAlreadyExistsError`** (`FileExistsError`): `file_path: str` names the path that already exists.
- **`MultipleMatchesFoundError`** (`Exception`): `content: str` carries the text holding more than one match.
- **`WebSearchError`** (`Exception`): `original_exception: Optional[Exception]` preserves the underlying transport failure.
- **`ConfigurationError`** (`Exception`): Message only; raised when configuration is invalid or missing.
- **`WebContentCacheError`** (`TeddyError`): `session_root: str` names the session whose cache file could not be written.
- **`AgentCatalogError`** (`TeddyError`): Message only; raised when the workspace's agent personas cannot be listed.
- **`InvalidSessionNameError`** (`TeddyError`): `fragment: str` is the rejected name and `reason: str` states which rule it broke; the message is `Invalid session name '<fragment>': <reason>`.

## Operations
None — every entry is a declaration whose constructor contract is fully described under Data Contracts.
