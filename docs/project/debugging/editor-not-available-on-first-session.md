# Bug: Editor Preference Saved During First-Session Setup Is Invisible to the Response Prompt
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
After selecting an editor during first-session setup, the setup flow prints:

`Editor preference saved to .teddy/config.yaml.`

The immediately following assistant prompt still treats the editor as absent when the user requests it:

`Response (type 'e' for editor) › e`

`Editor is disabled in config. Set 'editor' in .teddy/config.yaml to enable.`

Minimal reproduction steps:
1. Start a session in a workspace whose `.teddy/config.yaml` has no editor configured (baseline `editor: ""`).
2. Complete first-session setup and pick a discovered editor from the numbered list (for example `9`).
3. At the `Response (type 'e' for editor) ›` prompt, type `e`.
4. Observed: the disabled-in-config message appears and no editor launches.
5. Expected: the chosen editor is honored immediately and launches.

## Context & Scope
### Regressing Delta
Commit `fd786f70` (`fix(plan-ready): share one interactor across the session funnel`) changed the `IUserInteractor` registration in `src/teddy_executor/registries/infrastructure.py` from `punq.Scope.transient` to `punq.Scope.singleton`, so one `ConsoleInteractorAdapter` and its private `WaitingIndicator` serve the whole session funnel. The singleton scope tied waiting-region sharing to that interactor's config snapshot lifetime.

### Environmental Triggers
- Fresh or first-session workspace where the baseline config has `editor: ""`.
- First-session preflight resolves an `IUserInteractor`-dependent service (such as `IPromptManager`) before the interactive editor gate writes the user's choice.
- `VISUAL` and `EDITOR` are unset so the environment fallback cannot mask the stale config read.

### Ruled Out
- Wrong key or path: `_persist_editor_choice` writes `editor` to `.teddy/config.yaml`; a fresh `IConfigService` reads the saved value (verified with `nvim`).
- Editor-name resolution failure: `ConsoleToolingHelper._resolve_editor_cmd` resolves discovered editor basenames through `which()`.
- The `disabled` sentinel: the saved value is a real editor executable name, not `disabled`.

## Diagnostic Analysis
### Causal Model
`IUserInteractor` is registered as a singleton. Its factory constructs `ConsoleInteractorAdapter` with `config_service=container.resolve(IConfigService)`. `IConfigService` is transient and `YamlConfigAdapter.__init__` snapshots the layered config into `_config` and the typed `app_config`. During first-session preflight, resolving `IPromptManager` (or any other service whose factory resolves `IUserInteractor`) constructs the singleton interactor while `editor` is still the baseline empty string. The editor gate later writes the user's choice through a separate fresh transient `IConfigService`; `set_setting` refreshes only that adapter instance's cache and the on-disk file. When the response prompt asks the singleton interactor's `ConsoleToolingHelper.find_editor()` for the editor, `get_setting("editor")` reads the typed view from the stale snapshot (`""`); with no env fallback, `find_editor()` returns `None` and `ConsoleAskLoop._launch_editor_background` logs the disabled message.

### Discrepancies
- [x] Expected the saved editor to launch, observed "Editor is disabled in config" (Resolved: the singleton interactor holds a transient `IConfigService` snapshot taken before the editor write; `set_setting` refreshes only the writer's instance).
- [x] Expected the interactor's config read to match a fresh config read after saving, observed mismatch (Resolved: `YamlConfigAdapter` snapshots config per instance, and the singleton's snapshot is not refreshed by another adapter's write).
- [x] Expected the selection prompt's saved value to resolve via config, observed `find_editor()` returned `None` (Resolved: the interactor's `editor` value was empty; the fresh adapter and on-disk `.teddy/config.yaml` both showed the chosen value).
- [x] Expected the waiting region to remain shared after reverting the interactor scope, observed that the singleton interactor was the sharing mechanism `fd786f70` relied on (Resolved: registered the process-global terminal live region as the singleton `IWaitingIndicator` and injected it into each transient interactor through the existing `waiting_indicator` parameter; the replica proof confirmed one indicator instance across every resolved interactor).
- [x] Expected `register_infrastructure` to stay within the project's ruff statement cap after adding the indicator registration, observed `PLR0915 Too many statements (41 > 40)` (Resolved: consolidated the separate `IWebContentCache` import into the main outbound import block, bringing the count to 40 with no behavior change).

### Investigation History
1. Grepped source for the observed runtime strings; located editor persistence in `adapters/inbound/session_cli_handlers.py` and the disabled message in `adapters/outbound/console_interactor.py` and `console_interactor_ask_loop.py`.
2. Read `console_tooling.py`, `yaml_config_adapter.py`, `registries/infrastructure.py`, and `container.py`: identified `IUserInteractor` as singleton, `IConfigService` as transient with construction-time snapshot, and `find_editor()` reading `get_setting("editor")`.
3. Isolated the regressing delta `fd786f70`, which flipped `IUserInteractor` from transient to singleton.
4. Ran a temporary MRE in the debug spikes directory using the real container and adapters in a temp workspace: fresh config read `'nvim'`, singleton interactor's config read `''`, `find_editor()` returned `None` → REPRODUCED.
5. Read `container.py`, `tests/harness/setup/composition.py`, `real_adapter_mixin.py`, `console_interactor.py`, `console_waiting_indicator.py`, and the wiring test: harness fixtures build from production `create_container()`; `WaitingIndicator` derives its drawing console from `console.file` at begin time, and `ConsoleInteractorAdapter` accepts an optional injected `waiting_indicator`. Rejected candidate A (singleton `IConfigService`) because the startup update check resolves config before `ensure_initialized()` and init writes `.teddy/config.yaml` via the filesystem rather than `set_setting`, so a singleton config snapshot would miss the init write and pin process-global state.
6. Built a sandbox replica and proof MRE in the debug spikes directory, swapping only the infrastructure registration: chosen editor `'nvim'`, post-save interactor reads `'nvim'`, `find_editor()` → `['/opt/homebrew/bin/nvim']`, interactors transient, one indicator shared across all interactors → FIX PROVEN in sandbox.
7. Impact audit: `register_infrastructure` has one caller (`container.py`), only `test_container_wiring.py` asserted interactor identity, `waiting_indicator=` injection existed only in the waiting unit test, and `ConsoleAskLoop` state (`_history`, `_active_editor_path`) is scoped inside one `run()` call.
8. Applied the proven fix directly to production: singleton `IWaitingIndicator` (from a shared stderr `Console`), transient `IUserInteractor` injecting it; retargeted the funnel wiring test to indicator sharing; added `test_interactor_resolved_after_editor_save_finds_the_saved_editor`; documented the composition in the adapter docs.
9. Targeted tests passed (38 passed) and the full suite passed (3580 passed, 4 skipped); consolidated the `IWebContentCache` import to clear `ruff PLR0915`, after which `ruff check`, `ruff format --check`, and the full suite were green.

## Solution
### Root Cause
Verified root cause: the singleton `IUserInteractor` (introduced by `fd786f70` to share one `WaitingIndicator` across the session funnel) captured a transient `IConfigService` snapshot during first-session preflight, before the interactive editor gate persisted the user's choice through a separate transient config adapter. The singleton interactor and its `ConsoleToolingHelper` therefore kept reading the baseline empty `editor` value, so `find_editor()` returned `None` and the response prompt reported the editor disabled.

The fix was proven in the sandbox replica first and then directly resolved in production code (one production file plus its matching test file, no new architectural boundary or shared contract, full suite green): `IWaitingIndicator` is now the process-global singleton registration, built from a shared stderr `Console`, and `IUserInteractor` is registered as transient with the singleton indicator injected through its existing optional `waiting_indicator` parameter. Every interactor resolved after the editor write owns a fresh config snapshot, while the planner's wait and the session funnel's erase still reach one live region.

### Affected Components
- `src/teddy_executor/registries/infrastructure.py`: replaced the singleton `IUserInteractor` registration with a singleton `IWaitingIndicator` plus a transient `IUserInteractor` injecting the shared indicator; consolidated the `IWebContentCache` import into the main outbound import block to stay within the ruff statement cap.
- `tests/suites/integration/core/services/test_container_wiring.py`: retargeted `test_container_shares_one_waiting_indicator_across_the_session_funnel` to assert indicator sharing across distinct transient interactors and added `test_interactor_resolved_after_editor_save_finds_the_saved_editor`.
- `docs/architecture/adapters/outbound/console_interactor.md` and `console_waiting_indicator.md`: documented the singleton `IWaitingIndicator` registration and transient interactor injection.
- Downstream dependencies unchanged: `adapters/outbound/console_interactor.py` already accepted the injectable `waiting_indicator`, `console_waiting_indicator.py` derives its console from the lazy stream, and `yaml_config_adapter.py` / `console_tooling.py` / `session_cli_handlers.py` keep per-resolve transient config semantics that now observe the persisted editor value.
