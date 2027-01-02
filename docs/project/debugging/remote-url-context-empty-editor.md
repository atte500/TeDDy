# Bug: Plan reviewer `e` key on a remote-URL context resource opens an empty temp file
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
Expected: pressing `e` on a remote-URL resource in the plan reviewer's context section (for example `https://en.wikipedia.org/wiki/Test-driven_development`) fetches the URL body through the web content coordinator and opens it in the configured editor.
Actual: an empty temporary file opens in the editor.

Minimal reproduction: run a session plan reviewer whose context contains a remote-URL `ContextItem`, configure a GUI editor (for example `code --wait` or `codium`), select the Resources row, and press `e`.

## Context & Scope
### Regressing Delta
Commit `3bd72a33 feat(remote-url-context-preview): preview remote URL context rows via WebContentService` (2027-01-01) added the context-URL preview path. `_open_remote_context_item` fetches the URL body and previews it through `launch_editor(app, content, suffix=".md", skip_confirm=True)` with `persistent_path=None`. In `launch_editor`'s GUI branch the freshly written temp file is deleted in `finally` before the asynchronously spawned GUI editor reads it.

### Environmental Triggers
A GUI editor - any editor command not in the terminal set `{vi, vim, nvim, nano, emacs, hx, helix}` (the user's config resolves `code --wait`, and the run logged `Opening Editor: codium`). The bug needs the GUI branch of `launch_editor` plus a fresh temp file (`persistent_path=None`, so `is_temp=True`) and `skip_confirm=True`, which `_open_remote_context_item` and (for `--plan-content` plans) `view_plan_handler` pass.

### Ruled Out
- `e` key routing: single binding `edit_details` -> `action_edit_details` -> `edit_action_logic`; context items route to `open_context_node`, and `handle_edit_action` is never reached for a `ContextItem`.
- URL branch missing: `open_context_node` branches on `isinstance(node.data, ContextItem) and is_url(node.data.path)` and calls `_open_remote_context_item`; the `e` key fires it.
- Cached empty body: `WebContentService.fetch_one` never returns a blank body (a blank stored body reads as a miss; an empty extraction becomes a recorded failure that raises `WebContentFetchError`). The temp file is written with the full fetched body (40336 chars against the real session cache).
- READ-URL preview: `preview_readonly`'s GUI branch already appends its temp file to `app._log_preview_files`, so it never deletes before the editor reads.
- CLI editors: the synchronous read-back happens before deletion, so a CLI editor opens with content.

## Diagnostic Analysis
### Causal Model
`e` on the remote-URL context row routes through `edit_action_logic` to `open_context_node`, which detects the URL `ContextItem` and calls `_open_remote_context_item`. That function fetches the body via `WebContentService.fetch_one` and passes it to `launch_editor(app, content, suffix=".md", skip_confirm=True)` with `persistent_path=None` (`is_temp=True`).

`launch_editor` writes the body to a fresh temp file, then classifies the editor with `_is_cli_editor`. A GUI editor (e.g. `code --wait`, `codium`) fails that classification, so the GUI branch runs `spawn_editor` (an asynchronous `Popen`) and then `return await _confirm_and_harvest(...)`. Under `skip_confirm=True`, `_confirm_and_harvest` returns immediately without waiting for the editor. The `return` inside the `try` runs `finally: if is_temp: app._system_env.delete_file(temp_file)`, deleting the temp file before the GUI editor loads it, so the editor opens an empty buffer. The same race affects any GUI + `is_temp` + `skip_confirm=True` caller through `launch_editor` (notably `view_plan_handler` for a `--plan-content` plan with no `plan_path`).

### Discrepancies
- [x] The URL branch is present and fires: resolved - it delegates to `_open_remote_context_item`.
- [x] Cached-empty-body theory: resolved as false - `fetch_one` never returns a blank body.
- [x] Symptom not reproducible in earlier MREs: resolved - those MREs replaced `launch_editor` with a capture and so bypassed the real GUI-branch `finally` deletion; the race only exists against the real asynchronous GUI spawn.
- [x] Empty temp file vs non-empty file: resolved - the temp file is written correctly and then deleted in `finally` before the GUI editor reads it.

### Investigation History
1. Traced `e` -> `action_edit_details` -> `edit_action_logic` -> `open_context_node`; confirmed the URL branch and that `context_service` builds URL `ContextItem`s with `path=<raw URL>`, `scope="Resources"`, rendered under a Resources group with `data=item`.
2. Read `launch_editor` and confirmed the fresh temp file is deleted in `finally` when `is_temp`.
3. Inspected the user's `.teddy/config.yaml` (`editor.command: code --wait`) and the run log (`Opening Editor: codium`) - both GUI editors, so `_is_cli_editor` is false.
4. Built a race reproduction: a GUI editor that reads the temp file after a tick saw the file MISSING immediately after `launch_editor` returned; a replica that deferred cleanup to `app._log_preview_files` left the file present with its content (spikes removed after the permanent fix landed).
5. Confirmed `app._log_preview_files` is initialized in `ReviewerApp.__init__` and drained in `action_submit` and `action_cancel`.

## Solution
### Root Cause
In `launch_editor` (`src/teddy_executor/adapters/inbound/textual_plan_reviewer_editor.py`), the GUI-editor branch spawns the editor asynchronously (`spawn_editor` -> `Popen`) and then returns from `await _confirm_and_harvest(...)`. With `skip_confirm=True` that returns immediately, and the `return` triggers `finally: if is_temp: app._system_env.delete_file(temp_file)`, deleting the freshly written temp file before the GUI editor reads it - so the editor opens an empty buffer.

Fix (directly applied to production code, one file): in `launch_editor`'s GUI branch, when `is_temp`, append the temp file to `app._log_preview_files` (guarded by `getattr(app, "_log_preview_files", None)` + `isinstance(..., list)`) and set a local `deferred_cleanup` flag so the `finally` guard becomes `if is_temp and not deferred_cleanup`. `ReviewerApp.action_submit` and `action_cancel` drain `_log_preview_files`. CLI editors (synchronous) and persistent-path previews (`is_temp=False`) keep their prior behavior.

Regression tests updated to assert the deferred invariant: `test_context_url_row_opens_the_cached_body_without_fetching` and `test_context_url_row_fetches_and_caches_an_uncached_url` in `tests/suites/unit/adapters/inbound/test_reviewer_app_context_actions.py`, and `test_view_plan_works_with_no_path_but_in_memory_content` in `tests/suites/acceptance/test_tui_view_plan_robustness.py`.

### Affected Components
- `launch_editor` (`src/teddy_executor/adapters/inbound/textual_plan_reviewer_editor.py`): GUI branch now defers fresh temp-file cleanup via `app._log_preview_files`; the `finally` delete is skipped when deferred.
- `_open_remote_context_item` (`src/teddy_executor/adapters/inbound/textual_plan_reviewer_previews.py`): context-URL preview caller of `launch_editor`; now opens with content (no code change there).
- `view_plan_handler` (`src/teddy_executor/adapters/inbound/textual_plan_reviewer_previews.py`): opens a `--plan-content` plan as a fresh temp file with `skip_confirm=True`; now defers cleanup (acceptance test updated).
- `ReviewerApp.action_submit` / `action_cancel` (`src/teddy_executor/adapters/inbound/textual_plan_reviewer_app.py`): unchanged; they already drain `_log_preview_files`.
