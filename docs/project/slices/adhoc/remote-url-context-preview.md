# Slice: Remote URL Preview in the Context Panel
- **Status:** In Progress
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [TextualPlanReviewer](/docs/architecture/adapters/inbound/textual_plan_reviewer.md), [WebContentService](/docs/architecture/core/services/web_content_service.md)
- **Scope Slug:** `remote-url-context-preview`

## Goal
Make the reviewer's `e` binding on a `ContextItem` naming a remote URL fetch the content through `WebContentService` and open it in a file, so the context panel stops reporting "Context file not found" for a URL the rest of the harness can already render.

## Context
- `_context_target_path` in `textual_plan_reviewer_previews.py` resolves every `ContextItem` as a local path via `_existing_path(..., "Context file")`, so `e` on a remote-URL `ContextItem` notifies "Context file not found: <path>".
- A `READ <url>` already routes through `WebContentService`, which serves a URL from the session cache and applies `read.max_lines`.
- The reviewer already holds `_web_content_service`, and `_resolve_read_resource` already implements the READ URL preview pattern: fetch through `WebContentService.fetch_one(resource, session_root=...)`, then write the content to a temp file for viewing.
- `WebContentService.fetch_one` merges a fresh fetch into the session cache on a miss and serves a cache hit without network, so the preview's fetch is saved to the cache without extra reviewer code.
- Decision: pressing `e` on a remote-URL context row opens the fetched content in a file, and the content is saved to the session cache.
- `TuiDriver` forwards `project_context`, `console_tooling`, `agent_catalog`, `session_manager`, and `config_service` into `ReviewerApp` but not `web_content_service`, so the harness needs an additive forwarding seam before the adapter branch is drivable.

## Scenarios
> As a user reviewing a plan whose context includes a remote URL, I want `e` on that row to open the fetched content in a file rather than report the file as missing.

```gherkin
Given a ContextItem naming a remote URL
When I press e on that row in the reviewer
Then the fetched content opens in a file for viewing through WebContentService
```

```gherkin
Given a ContextItem naming a remote URL that is not yet in the session cache
When I press e on that row in the reviewer
Then the fetched content is stored in the session cache
```

## Edge Cases
- **Uncached URL preview**: If the URL is not yet in the session cache, then previewing triggers one fetch through `WebContentService.fetch_one`, which stores the body in the session cache and serves it scaled to `read.max_lines`.
- **Fetch failure**: If the fetch raises `WebContentFetchError`, then the preview notifies with the recorded failure reason rather than opening an empty buffer.
- **Non-URL context item**: If the row names a local path, then `e` keeps its existing local open behavior unchanged.

## Key Unknowns
None.

## Impact
1. [EXTEND] `TuiDriver` (`tests/harness/drivers/tui_driver.py`) — forward an optional `web_content_service` into `ReviewerApp` so reviewer tests drive the coordinator hermetically.
2. [EXTEND] Reviewer context-node `e` dispatch (`open_context_node` / `_context_target_path` in `textual_plan_reviewer_previews.py`) — branch on a URL `ContextItem` and route its preview through `WebContentService.fetch_one`.
3. [MIGRATE] Context preview rendering — reuse the cached URL body under `read.max_lines`, notifying a recorded failure reason.

## Deliverables
- [x] **Harness** - Extend `TuiDriver` to forward an injected `web_content_service` into `ReviewerApp`.
- [x] **Adapter** - Implement the URL preview branch in the reviewer's `e` dispatch, opening the fetched content in a file through `WebContentService.fetch_one` and its session cache.

## Implementation Notes
- **Harness:** `TuiDriver.__init__` accepts an optional keyword-only `web_content_service` and forwards it unchanged into `ReviewerApp`, which already stores it on `_web_content_service`. `test_tui_driver.py` pins the forwarding with a sentinel coordinator so the seam is observable without mounting the TUI.
- **Adapter:** `open_context_node` routes a `ContextItem` whose path passes the shared `is_url` predicate to `_open_remote_context_item`, which fetches through `WebContentService.fetch_one(url, session_root=_reviewer_session_root(app))` — serving a cached body, or fetching once and merging the outcome into the session cache — and opens the returned body via `launch_editor(app, content, suffix=".md", skip_confirm=True)`. A `WebContentFetchError` notifies `Failed to fetch context URL: <url> (<reason>)`, and an absent coordinator refuses with "No web content service configured. Cannot fetch URL content."; local-path rows keep the persistent-path open. `_web_content_coordinator` owns the coordinator lookup and refusal shared with `_resolve_read_resource`, which now also uses `is_url` and catches `WebContentFetchError` while keeping its `Failed to fetch URL: <url>` message.

## Verification
1. **Cached URL preview:**
   Review a plan whose context carries a remote-URL `ContextItem` already in the session cache; press `e` on it and confirm the cached content opens in a file without a network fetch.
2. **Uncached URL preview:**
   Press `e` on a remote-URL `ContextItem` not yet in the session cache; confirm the fetched content opens in a file and the URL is recorded in the session's web content cache.
3. **Fetch failure:**
   Press `e` on a remote URL that fails to fetch; confirm the reviewer notifies the recorded failure reason instead of opening an empty buffer.
