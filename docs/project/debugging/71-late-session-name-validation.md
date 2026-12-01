# Bug: Session Name Is Validated Only After the Initial-Message Prompt
- **Status:** Resolved
- **Milestone:** None (reported from an interactive session)
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
Expected: `teddy start nibber/test` rejects the session name immediately, before asking anything, because the name can never become one portable path segment.

Actual: the operator is first asked "What are we working on?", their answer is consumed, and only afterwards does the run fail with `Error: Invalid session name 'nibber/test': must not contain '/'` and exit 1. The input that was just typed is discarded.

Minimal reproduction:
1. In an initialized workspace with a terminal attached, run `teddy start nibber/test` (no `-m`).
2. Answer the opening prompt with any message.

Observed: the prompt fires, then the name error. Passing `-m "goal"` skips the prompt and fails identically, which isolates the prompt as the ordering defect rather than a prerequisite of the failure.

## Context & Scope
### Regressing Delta
Three commits, all in `src/teddy_executor/adapters/inbound/session_cli_handlers.py`, established the current order inside `handle_new_session`:
- `5b5bd17d` — "feat(cli): resequence session initialization to prompt before disk creation" introduced the `user_interactor.ask_question("What are we working on?")` block that now precedes session creation.
- `83fd79fd` — "feat(session): always prompt for initial message when missing" introduced `_determine_session_name` at line 905, consuming the prompted message after the prompt.
- `9a58de9b7` — added the `ISystemEnvironment.isatty()` gate and the `EOFError` fall-through around the prompt (lines 894-902).

Verified line numbers: prompt block 897-902, `_determine_session_name` 905, `SessionOptions` 906-912, `session_manager.create_session(options)` 913.

### Environmental Triggers
- An interactive run: the prompt fires only when `ISystemEnvironment.isatty()` is true.
- `-m/--message` omitted (or empty/whitespace-only, which lines 866-869 normalize to `None`), because a supplied message bypasses the prompt entirely.
- A positional `NAME` carrying a character `_PATH_HOSTILE_CHARS` forbids (`/ \ < > : " | ? *`), a `..` segment, a control character, or a trailing dot/space.

### Ruled Out
- Missing validation: `_validate_session_fragment` (`session_service.py:59`) already rejects every hostile shape, including `/`.
- The validation being unreachable for typed names: `_determine_session_name` returns a typed `name` verbatim, so a typed hostile name reaches `create_session` unchanged.
- A message-derived name carrying the hostile character: `slugify` splits on `[^a-z0-9]+`, so a `/` can only arrive through the positional `[NAME]`.
- Error rendering: `_handle_startup_error` already prints `Error: <message>` to stderr and raises `typer.Exit(1)` for any non-`ConfigurationError`/non-`EOFError`, which is the correct surface for `InvalidSessionNameError`.
- A second validation entry point: `git grep` shows `_validate_session_fragment` is called from exactly one site, `create_session` at `session_service.py:112`, and no adapter performs name validation of its own.

## Diagnostic Analysis
### Causal Model
Verified statement order inside `handle_new_session` (`session_cli_handlers.py:847-914`):
1. `_start_background_update_check`, `ensure_initialized`, `_run_startup_preamble`, `_echo_config_success` run (863-889).
2. `session_manager` and `user_interactor` are resolved (891-892).
3. If `message is None`, the TTY gate decides: with a terminal, `user_interactor.ask_question("What are we working on?")` runs at 900; without one, an `EOFError` terminates the run at 902.
4. Only then does `_determine_session_name(name, message)` run at 905 and `create_session(options)` at 913.
5. `create_session` opens with `_validate_session_fragment(options.name)` (`session_service.py:112`), which raises `InvalidSessionNameError` for `nibber/test` before claiming any directory.

Because step 5's precondition is evaluated after step 3 has already blocked on and consumed operator input, a name that can never be accepted is still presented to the operator as one worth answering a prompt for. The validation is correct and correctly rendered; only its position relative to the interactive prompt is wrong.

### Discrepancies
- [x] Resolved: the session name is validated only after the operator has answered the opening prompt, so `teddy start nibber/test` consumes input that its own name makes unusable. The MRE reproduces exactly that order — `production` reports `opening prompt fired: True`, `prompt calls: ['What are we working on?']`, then `Invalid session name 'nibber/test'` and exit 1 — and the replica proves the corrected order: `replica` reports `opening prompt fired: False`, `prompt calls: []`, the same rejection and exit 1. The fix was proven in the sandbox replica and then implemented in `src/` through [Slice 00-07](../slices/00-07-session-name-order.md).
- [x] Resolved: the obvious guard would have introduced a second defect. Guarding on `name is not None` newly rejects an empty positional name (`teddy start "" -m "goal"`), which `_determine_session_name`'s `if name:` truthiness test treats as absent and replaces with the message-derived slug. The guard therefore mirrors that predicate exactly, and the six-shape matrix probe compares the two against the real derivation: `mismatches: 0`, with the empty typed name accepted by the corrected guard and rejected by the not-`None` variant.

### Investigation History
1. Located the failure vocabulary and the prompt: `git grep` for `InvalidSessionNameError` and the initial-message prompt showed the error class at `exceptions.py:79`, its only raise family in `session_service.py:62-79`, and the prompt path in `session_cli_handlers.py:871-902`, which established that validation and prompting live in different layers and left the ordering open.
2. Confirmed every `create_session` call site: the adapter calls it from exactly one place, `session_cli_handlers.py:913`, and `_determine_session_name` (line 500-504) returns a typed name verbatim while slugifying only a message-derived one.
3. Audited `slugify` (`core/utils/string.py:208`): it splits on `[^a-z0-9]+`, so no message-derived session name can ever carry `/`; the hostile character can only come from the positional argument. This ruled out the derivation as the fault.
4. Confirmed the entry point: `teddy start --help` renders a positional `[name]` argument ("The name of the new session."), so `teddy start nibber/test` binds it directly. `teddy resume --help` has no such argument, ruling resume out.
5. Printed the full `handle_new_session` body with line numbers (847-914): the prompt block is 897-902 and `create_session` is 913, so the prompt precedes validation unconditionally when `-m` is omitted and a terminal is attached.
6. Confirmed a single validation site: `git grep` for `_validate_session_fragment` returned its definition (`session_service.py:59`) and one call (`session_service.py:112`), with no adapter-level name check, so no pre-prompt validation exists anywhere today.
7. Blamed the prompt-to-creation region: `5b5bd17d` introduced the prompt string, `83fd79fd` introduced `_determine_session_name` behind it, and `9a58de9b7` added the TTY gate, fixing the regressing delta at those three commits.
8. Inspected the session-manager port: `ISessionManager` exposes no name-validation method — only `create_session`, `get_latest_turn`, `get_session_state`, `get_cumulative_cost`, `load_turn_meta`, `save_turn_meta` — so a pre-prompt check has no existing public seam to call.
9. Reproduced the symptom live with `01-late-session-name-validation-mre.py`, which drives the real `handle_new_session` through the test-harness container: the `ISystemEnvironment` double is opted into a TTY (`with_tty(True)`), the interactor double records every `ask_question`, and `ISessionManager` stays un-mocked so the real `SessionService` validates. `production` mode printed `opening prompt fired: True`, `prompt calls: ['What are we working on?']`, `name rejected: True`, `exit code: 1`, `verdict: BUG REPRODUCED`. No PTY was needed, because the gate reads the injected `isatty` capability.
10. Proved the fix without touching `src/`: `generate_replica.py` copies the production handler with both anchors asserted and inserts the pre-prompt call to `replica_session_name.validate_session_name` (the proposed public validator, transcribed from `_validate_session_fragment`). `replica` mode printed `opening prompt fired: False`, `prompt calls: []`, `name rejected: True`, `exit code: 1`, `verdict: FIX PROVEN`.
11. Audited the guard itself rather than trusting the MRE, because the MRE only ever ran the hostile name. `_determine_session_name` (`session_cli_handlers.py:499-505`) is `if name: return name; if message: return slugify(message) or "session"; return "session-auto"`, so a `name is not None` guard would have rejected an empty typed name that the derivation treats as absent — a second behaviour change riding along with the ordering fix, and one no test pins (`git grep 'start", ""' -- tests` finds nothing). Corrected the generator to `if name:`, regenerated, and re-ran both modes unchanged. `02-guard-mirrors-derivation-probe.py` then compared the guard against the real derivation across six name shapes: `mismatches: 0`, with `empty typed name` (`''` → fragment `'perfectly-ordinary-goal'`) accepted by the corrected guard and rejected by the not-`None` variant.
12. Impact audit (validator and constants): `git grep` for `_validate_session_fragment`, `_PATH_HOSTILE_CHARS`, `_is_control_char`, `_FIRST_PRINTABLE_ASCII` and `_DELETE_CONTROL` returns hits only in `session_service.py` (lines 45-76, 112) plus the private-name import and two assertions in `tests/suites/unit/core/services/test_session_service_verbatim_name.py:18,81,86`. A relocation therefore carries exactly one test-import migration and orphans nothing else.
13. Impact audit (port and documentation): `ISessionManager` is registered at `container.py:219,323,350` and doubled generically at `tests/harness/setup/mocks.py:110`, and `create_session` has one production caller (`session_cli_handlers.py:913`). Because the proposed fix adds no port method, no fake, registration, or shared contract moves. Documentation reach is four files: `ARCHITECTURE.md`'s Session Name entry, `docs/architecture/core/utils/paths.md`, `docs/architecture/core/services/session_service.md`, and `docs/architecture/adapters/inbound/session_cli_handlers.md`.
14. Enforcement audit: the ten structural hooks (`.githooks/check_architecture_boundaries.py`, `check_bracketed_status_prefix.py`, `check_core_di_boundary.py`, `check_core_tolerated_tracebacks.py`, `check_explicit_utf8.py`, `check_hardcoded_tmp.py`, `check_money_rendering.py`, `check_posix_only_patches.py`, `check_raw_cli_invoke.py`, `check_reviewer_formatting.py`) are all shape scanners over literals, imports, and CSS, so none can express statement ordering; a hook keyed to "no prompt before a validation call" would be a fragile heuristic over one function's body. The honest deterministic gate is therefore a regression assertion. Boundary legality was verified in the same pass: `check_architecture_boundaries.py` forbids only `core → adapters/registries/container` imports and adapter libraries inside core, so an inbound adapter importing a `core/utils/` helper is permitted.

## Solution
### Root Cause
The rejection is correct; its position is not. `handle_new_session` asks "What are we working on?" at `session_cli_handlers.py:897-902` whenever `-m` is absent and a terminal is attached, and only afterwards derives the fragment at 905 and calls `create_session` at 913, whose first statement validates it (`session_service.py:112`). A positional name carrying `/` can never become one portable path segment, so the run asks the operator for input that its own name has already made unusable: the answer is consumed, discarded, and the failure arrives after the interaction instead of before it.

The fix was **proven in the sandbox replica first**, then implemented in `src/` through [Slice 00-07](../slices/00-07-session-name-order.md): the change set spans three production files (a new home for the rule, the service that owns it, and the adapter that must call it first), which exceeds the one-production-file direct-resolution budget a debugger works within. The fix validates the typed name immediately after the interactor is resolved and before the opening prompt, guarded on `if name:` so the check fires exactly when the typed name is about to become the fragment, and reuses the existing rule instead of restating it — one rule, one home, no second copy to drift.

As-built change set:
- `core/utils/paths.py` gains the public `validate_session_segment(fragment) -> str`, moved verbatim from `session_service.py` together with `_PATH_HOSTILE_CHARS`, `_is_control_char`, `_FIRST_PRINTABLE_ASCII` and `_DELETE_CONTROL`. The module already houses the project's shared pure path helpers, so a portable-path-segment rule reads as native there and no new module or component doc is invented. Legality verified through `.githooks/check_architecture_boundaries.py`.
- `core/services/session_service.py`: `create_session` calls the relocated helper as its first statement and the four private helpers leave the module. The rule is moved, not altered, so `create_session` behaviour is identical.
- `adapters/inbound/session_cli_handlers.py`: `handle_new_session` calls `validate_session_segment(name)` after the interactor resolve at 892 and before the prompt block at 897-902, guarded by `if name:`. `InvalidSessionNameError` then reaches the existing `_handle_startup_error` rendering unchanged (`Error: <message>`, exit 1), which is already correct.
- `tests/suites/unit/core/services/test_session_service_verbatim_name.py:18`: the single private import and its two direct assertions were deleted, because both fragments are already in the contract suite's `PORTABLE_FRAGMENTS`; the parametrized `create_session` matrix keeps covering the service path.
- `tests/suites/acceptance/test_verbatim_session_name.py::test_start_rejects_a_path_hostile_name`: add the no-prompt regression assertion. The test already drives `start ../escape` over a real TTY with no `-m` and `input="prompt\ny\n"`, so under the fix the piped answer goes unused and every existing assertion still holds; asserting that the opening prompt text is absent makes it red before the fix and green after.
- Documentation: `docs/architecture/core/utils/paths.md` (new operation plus consumer), `docs/architecture/core/services/session_service.md`, `docs/architecture/adapters/inbound/session_cli_handlers.md`, and `ARCHITECTURE.md`'s Session Name entry.

Preserved evidence in `spikes/debug/late-session-name-validation/`: `01-late-session-name-validation-mre.py` (takes `production` or `replica`), `generate_replica.py` (asserted anchors, so a drifted source fails loudly), `replica_session_name.py`, `replica_session_cli_handlers.py`, and `02-guard-mirrors-derivation-probe.py`.

Enforcement: a structural hook cannot express statement ordering — every existing hook scans literals, imports, or CSS — so the deterministic gate is the regression assertion above rather than an invented checker. If an ordering-checker family is ever added, this case is its first customer. The empty-name case the MRE missed is pinned by `test_start_derives_the_folder_from_the_message_when_the_name_is_empty`, which drives `start "" -m "fix the parser"` and asserts the derived `fix-parser` folder, so the guard cannot drift back to a presence check without a red test.

### Affected Components
- `core/utils/paths.py` (new home): receives the public `validate_session_segment` plus the four table constants it needs, so one module owns the portable-path-segment rule.
- `core/services/session_service.py`: `create_session` delegates to the relocated helper; its preconditions, raised error, and claimed-nothing-on-rejection behaviour are unchanged.
- `adapters/inbound/session_cli_handlers.py`: `handle_new_session` gains the pre-prompt check; its two startup exits (`ConfigurationError`, `EOFError`) and the name-error rendering are untouched.
- `ISessionManager` (unchanged contract): gains no method, so the three registrations (`container.py:219,323,350`) and the harness double (`tests/harness/setup/mocks.py:110`) require no migration.
- `SessionOptions` / `create_session` signature / `InvalidSessionNameError` (unchanged): no caller or contract moves.
- `tests/suites/unit/core/services/test_session_service_verbatim_name.py`: one import migration from the private helper to the public one.
- `tests/suites/acceptance/test_verbatim_session_name.py`: gains the no-prompt regression assertion.
- Documentation: four files listed above; no milestone or slice document changes, since the behaviour being corrected was never specified as "prompt first".
