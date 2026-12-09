# Component Design: ContextService
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/context_service.py`](/src/teddy_executor/core/services/context_service.py)

## Purpose
Implements the `IGetContextUseCase` inbound port. It orchestrates the outbound ports to gather system information, the repository tree, and file contents, and assembles them into a single `ProjectContext` payload.

## Consumers
- [CLI Adapter](../../adapters/inbound/cli.md): Gathers context for the `context` command and for session startup.
- [Composition Root](/src/teddy_executor/container.py): Constructs the service and injects its ports.

## Dependencies
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Reads context manifests and file contents.
- [`IRepoTreeGenerator`](../ports/outbound/repo_tree_generator.md): Produces the project file tree.
- [`IEnvironmentInspector`](../ports/outbound/environment_inspector.md): Supplies system information and Git status.
- [`ILlmClient`](../ports/outbound/llm_client.md): Counts tokens for the assembled content.
- [`WebContentService`](./web_content_service.md): Resolves the payload's remote URL fetch outcomes through one batched cached fetch, so assembly owns no fetch, cache, or truncation mechanics of its own.
- [`IConfigService`](../ports/outbound/config_service.md): Optional handle that resolves `plan.max_lines` for the plan-content cap and `read.max_lines` for the extracted-PDF cap; a `None` handle falls back to each setting's schema default.
- [`IPdfExtractor`](../ports/outbound/pdf_extractor.md): Optional handle that turns a local PDF resource's raw bytes into its text layer before embedding. A `None` handle is only rejected when a PDF is actually in scope.
- **`core.utils.markdown` helpers**: Provide fence embedding, session-history naming, and the shared `is_own_session_path` / `is_session_history_path` root gate.
- **`core.utils.context_paths` helpers**: `resolve_context_entries` turns each scope's raw entries into its roster and subtracts every exclusion, while `is_url` splits local paths from remote URLs. The service therefore owns no directory, manifest, or exclusion expansion of its own.

## Class Invariants
- `url_scope_delegated`: Every remote URL is resolved by exactly one `WebContentService.fetch_many` call per assembly, so the cache filename, the atomic write, the merge lock, and the parallel fetch pool all live outside this service. A URL already cached is served without a network round trip, and a `None` `session_root` leaves every fetch uncached.
- `url_failure_renders_the_reason`: A URL whose fetch failed arrives as a failure record and renders `--- FETCH FAILED: <reason> ---` inside its own fenced block, so a rejected request is never presented as a mistyped local path. Because the outcome is persisted, the reason renders on every later assembly with no further network attempt, while a local path keeps the `--- FILE NOT FOUND ---` marker.
- `reason_never_masquerades_as_content`: The projection keeps bodies and reasons in two maps, so a recorded reason can never be embedded as fetched text. A failed URL's body entry is `None`, which is why its token count is zero.
- `url_body_embeds_verbatim`: A remote body is embedded exactly as stored, never capped by this service, because the cache holds the untruncated text a later turn must reproduce.
- `scope_dedup_priority`: A path present in several scopes keeps the non-`Turn` scope.
- `session_mode_partition`: In session mode a non-`Turn` path that is not this session's own history renders under `## Session Resources`; a session-scoped path that is this session's own history renders under `## Session History` in chronological order; every remaining path renders under `## Resource Contents`. A path present in several scopes keeps its non-`Turn` destination and renders once.
- `session_sections_root_gated`: Both session-mode sections require a `session_root` in scope, so a `None` root skips the hoist and the history partition alike. A session-agnostic export therefore renders every resource under `## Resource Contents`, a `.teddy/sessions/` path included: there is no history to append to, and the export contract carries no session section. A section is omitted when its path list is empty, so an empty heading never renders.
- `runtime_closes_payload`: `get_context` appends `## Runtime` and exactly the three volatile rows after `_format_content` returns, and `_format_header` emits only the constant environment rows, keeping every byte ahead of the tail byte-stable between turns.
- `content_section_order`: The `content` body renders in one declared order — `CONTENT_SECTION_ORDER` over the `PayloadSection` enum (Session Resources, Session History, Git Status, Project Structure, Resource Contents). A future section is inserted in that declaration with its renderer, never spliced into a call site.
- `falsy_scope_map_triggers_defaults`: A falsy `context_files` value falls back to the `.teddy/*.context` glob. A supplied scope map resolves exactly the scopes it names, with no glob fallback.
- `single_git_status_call`: `get_git_status` runs once per turn. Its value feeds the fenced Git Status body, the `ProjectContext.git_status` field, and the badge parser.
- `badge_join_decodes_then_inherits`: A row's badge is never read from git's raw field text. `_parse_git_status` keys each entry by its decoded destination path — a C-quoted field (` M "with space.md"`, ` M "t\303\244dy.md"`) is decoded from octal bytes into UTF-8, and a rename's ` -> ` is split outside quotes by `_porcelain_destination` — and `_resolve_status` then answers a path's own key first and its nearest trailing-slash ancestor key second, because git reports a brand-new directory as one such entry. Either half reverting leaves an untracked file, or a changed file whose name carries a space or a non-ASCII byte, markerless.
- `plan_cap_truncate_first`: `plan.md` content is capped at `plan.max_lines` in the `file_contents` map before both `_format_content` (the embed) and `_get_path_to_tokens` (the token count), so the embedded window and the pruning `token_count` both reflect the capped length. Only paths ending in `plan.md` are capped; other files and not-found entries pass through unchanged.
- `effective_model_token_count`: Every `get_text_token_count` call counts with the caller-supplied effective model when one is present; an omitted model keeps the single-argument no-model call shape, so existing callers stay valid.
- `reviewer_rows_ride_the_seam`: `model_name` and `session_cost` reach the DTO only through keywords the seam already receives, so the panel states what the counter and the producer decided instead of a value re-derived during assembly; a `None` cost stays `None` rather than being coerced to a zero.
- `pdf_resource_extracts_before_embed`: A local path matched by `is_pdf_source` never reaches `read_files_in_vault`. It is read with `read_file_bytes` and embedded as `IPdfExtractor.extract_text(data, source=path)` output capped at `read.max_lines`, so context assembly never decodes PDF bytes as UTF-8. The vault read still runs exactly once, carrying the remaining text paths (an empty list when the scope holds only PDFs), so a text-only scope behaves byte-identically to before.
- `pdf_not_found_marker`: A PDF path whose `read_file_bytes` raises `FileNotFoundError` maps to `None`, so it renders the same `--- FILE NOT FOUND ---` marker as a missing text resource.
- `image_resource_collects_attachment`: A local path matched by `is_image_source` never reaches the UTF-8 vault read. It is read with `read_file_bytes`, sniffed into an `ImageAttachment` (media type from magic bytes, dimensions, byte size, digest), and rendered as the one-line `image_reference_line`; the attachment is appended in the same per-resource pass, so render order and attachment order cannot disagree. A path whose bytes are missing renders `--- IMAGE NOT FOUND ---`, and an unrecognisable payload raises `ImageFormatError`.
- `image_token_flat_count`: An image item's `token_count` comes from one `get_token_count` call over a single `image_url` part, never the empty-string text count, because the counter charges a flat per-image figure rather than the file's text length.
- `pdf_extractor_contract`: `_read_pdf_contents` asserts the injected `IPdfExtractor` is present before extracting, naming the port in the message. A `None` handle therefore fails loudly instead of silently falling back to a raw text read, which is the defect this behaviour replaced.
- `max_lines_resolution_shared`: `_resolve_plan_max_lines` and `_resolve_read_max_lines` both delegate to one `_resolve_max_lines(setting_key, default)`, so the plan and read budgets cannot drift apart in their fallback handling.
- `scope_expansion_delegated`: Every scope's entries resolve through the shared `resolve_context_entries`, which expands `.context` manifests and directories and subtracts every exclusion. The service retains no private expansion helper, so a directory, a manifest, and an exclusion cannot be read one way here and another way by the pruner that measures coverage.

## Inbound Ports
- **`IGetContextUseCase`**: Exposes the single `get_context(...)` operation.

## Outbound Ports
- **`IFileSystemManager`**, **`IRepoTreeGenerator`**, **`IEnvironmentInspector`**, **`ILlmClient`**: The ports orchestrated during context assembly.
- **`WebContentService`**: A core service rather than a port, asked once per assembly for the payload's remote URL bodies.
- **`IPdfExtractor`**: Extracts a local PDF resource's text layer so it can be embedded without a text decode. **`IConfigService`** stays optional and resolves both caps.

## Data Contracts
- **`ProjectContext`** (`teddy_executor.core.domain.models.project_context`): The assembled aggregate, whose `attachments` field carries this turn's local raster images in render order.
- **`ContextItem`** (`teddy_executor.core.domain.models.project_context`): Per-file context metadata.
- **`ImageAttachment`** (`teddy_executor.core.domain.models.project_context`): The frozen value object carrying an image's path, sniffed media type, dimensions, byte size, and digest.
- **`ImageFormatError`** (`teddy_executor.core.domain.models.exceptions`): A `TeddyError` raised when a raster's bytes cannot be sniffed or measured.
- **`PayloadSection`** (`teddy_executor.core.services.context_service`): The enumeration of payload body section names, paired with `CONTENT_SECTION_ORDER`, the single declaration of the body's section order.
- **Fetch projection:** `_project_outcomes` turns the coordinator's records into a body map (`dict[str, Optional[str]]`, `None` for a failed URL) plus a failure-reason map (`dict[str, str]`), so the renderer can name the cause while every other consumer keeps a body map.
- **Project Structure subtitle:** `_format_content` renders the italic line `*Tree capped at depth {max_depth} and {max_children} entries per subdirectory: truncated directories show entry counts only.*` between the `## Project Structure` heading and the opening fence. Both limits come from the `IRepoTreeGenerator` properties, so the section states them once above the compact notices.

## Operations

### `get_context(context_files=None, include_tokens=True, agent_name="Unknown", total_window=0, current_turn=None, system_prompt_tokens=0, session_root=None, model=None, session_cost=None) -> ProjectContext`
- **Preconditions:** None.
- **Postconditions:** Returns a `ProjectContext` carrying the header, content, scoped paths, Git status, and per-file items. Each scope expands `.context` manifests, directories, and URLs before deduplication and subtracts every `!`-prefixed exclusion from the resulting roster. The Project Structure section names both tree limits once in an italic subtitle between the heading and the fence. Remote URLs are resolved by one batched cached fetch keyed by `session_root`: a cached record costs no network attempt, misses are fetched in parallel and every outcome is stored, a body embeds verbatim, and a recorded failure renders `--- FETCH FAILED: <reason> ---` so the cause reaches the payload on this and every later turn. Any `plan.md` content is capped at `plan.max_lines` before both embedding and token counting, so the embedded plan and its item `token_count` track the cap while the on-disk file stays full. Session history is recognized only under the supplied `session_root`; a session-scoped path that is not this session's own history renders under `## Session Resources`, while a file read from another session is a resource, not our history. A local path named by `is_pdf_source` is embedded as its extracted text layer capped at `read.max_lines` instead of being read verbatim, so a PDF registered by an earlier READ survives assembly rather than crashing the payload with a UTF-8 decode error. A local path named by `is_image_source` is read as bytes, rendered as its one-line reference body, and carried in `attachments`, so an image registered by an earlier READ reaches the request as an image part without the payload ever holding its bytes. The body renders in the single declared `CONTENT_SECTION_ORDER`, and `## Runtime` closes the payload with the three volatile rows regardless of session scope. Every token count (the assembled content and each file) runs against `model` when supplied; an omitted model keeps the provider's configured model. The returned DTO's `model_name` is that same `model` keyword — blank or omitted resolving to `Unknown` — so the reviewer's Model row and the token count cannot disagree, and `session_cost` is carried verbatim, where `None` means no figure was recorded and `0.0` a recorded zero.
- **Exceptions:** None declared; a per-URL fetch failure is recorded as a failure outcome the payload states, not an error that aborts the assembly.
