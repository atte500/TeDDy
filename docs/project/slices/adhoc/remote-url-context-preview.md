# Slice: Remote URL Preview in the Context Panel
- **Status:** Planned
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [TextualPlanReviewer](/docs/architecture/adapters/inbound/textual_plan_reviewer.md), [WebContentService](/docs/architecture/core/services/web_content_service.md)
- **Scope Slug:** `remote-url-context-preview`

## Goal
Decide and then deliver how a `ContextItem` naming a remote URL behaves when the reviewer's `e` binding targets it, so the context panel stops reporting "Context file not found" for a URL the rest of the harness can already render.

## Context
- The context-node `e` dispatch in the reviewer resolves every context row as a local path, so `e` on a remote-URL `ContextItem` notifies "Context file not found".
- A `READ <url>` already routes through `WebContentService`, which serves a URL from the session cache and applies `read.max_lines`.
- This was the one requirement left unscheduled when TUI & UX Enhancements shipped its twelve delivered slices; it routes to the Architect for the product decision before it can be sliced for a Developer.

## Scenarios
> As a user reviewing a plan whose context includes a remote URL, I want `e` on that row to preview the fetched content rather than report the file as missing.

```gherkin
Given a ContextItem naming a remote URL
When I press e on that row in the reviewer
Then the row previews the URL content through WebContentService rather than notifying "Context file not found"
```

## Edge Cases
- **Uncached URL preview**: If the URL is not yet in the session cache, then previewing triggers one cached fetch through `WebContentService` rather than reaching the network directly from the reviewer.
- **Fetch failure**: If the fetch is recorded as a failure reason, then the preview shows that reason rather than an empty buffer.
- **Non-URL context item**: If the row names a local path, then `e` keeps its existing local open behavior unchanged.

## Key Unknowns
- [ ] [Domain] Whether a URL context row previews in a reviewer pane through `WebContentService` or stays previewless (product decision). Design Sensitivity: previewing couples the reviewer to the web content cache and introduces a fetch path in the TUI; leaving it previewless keeps the reviewer local-only but leaves the row's `e` either inert or notifying an availability message. Resolve with the user before slicing for a Developer.

## Impact
1. [EXTEND] Reviewer context-node `e` dispatch — branch on a URL row and route its preview through `WebContentService` (pending the Domain decision).
2. [MIGRATE] Context preview rendering — reuse the cached URL body under `read.max_lines`, rendering a recorded failure reason as status-only.

## Deliverables
- [ ] **Design** - Record the product decision on whether URL rows preview and through which service.
- [ ] **Adapter** - Implement the URL preview branch in the reviewer's `e` dispatch, reusing `WebContentService` and its cache.
- [ ] **Tests** - Cover URL preview, uncached fetch, failure-reason rendering, and unchanged local-path behavior.

## Implementation Notes
None yet.

## Verification
1. Review a plan whose context carries a remote-URL `ContextItem`; press `e` on it and confirm it previews the cached content, or, if the decision keeps it previewless, that the row reports a clear availability message rather than "Context file not found".
