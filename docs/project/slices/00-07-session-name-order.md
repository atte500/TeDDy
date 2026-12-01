# Slice: Session Name Validation Before the Opening Prompt
- **Status:** Completed
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [Case File: Session Name Is Validated Only After the Initial-Message Prompt](../../debugging/71-late-session-name-validation.md) — its reproduction, its asserted-anchor replica generator, and its six-shape guard probe are preserved in [`spikes/debug/late-session-name-validation/`](../../../spikes/debug/late-session-name-validation/01-late-session-name-validation-mre.py).
- **Component Docs:** [Shared Path Utilities](../../architecture/core/utils/paths.md), [SessionService](../../architecture/core/services/session_service.md), [Session CLI Handlers](../../architecture/adapters/inbound/session_cli_handlers.md)
- **Scope Slug:** `session-name-order`

## Goal
A session name typed on the command line is rejected before the operator is asked anything, so `teddy start nibber/test` fails immediately instead of consuming an answer its own name has already made unusable. The portable-path-segment rule keeps exactly one home, so the pre-prompt check and `create_session` cannot disagree about the same name.

## Context
- Discovery found the portable-path-segment rule implemented once, as `SessionService._validate_session_fragment` (`core/services/session_service.py:59`), called by `create_session` (`:112`) as its first statement — which is why a rejected name claims no directory. It now lives in `core/utils/paths.validate_session_segment`, and `create_session` calls it in that same first-statement position.
- The rule owns four module-level constants — `_FIRST_PRINTABLE_ASCII` (`0x20`), `_DELETE_CONTROL` (`0x7F`), the `_is_control_char` predicate, and `_PATH_HOSTILE_CHARS` (`/\<>:"|?*`) — and five rejection reasons, and both moved with it. The reasons are the error-message contract: `nibber/test` must keep producing `must not contain '/'`, because the acceptance suite asserts on it.
- `handle_new_session` resolves `ISessionManager` and `IUserInteractor` at `adapters/inbound/session_cli_handlers.py:891-892`, gates the opening prompt on `ISystemEnvironment.isatty()` at `:897-902`, derives the fragment at `:905`, and calls `create_session` at `:913`. Validation therefore happens after the prompt has already consumed operator input.
- `_determine_session_name` (`:499-504`) is `if name: return name; if message: return slugify(message) or "session"; return "session-auto"`, so an empty positional name is treated as absent. A `name is not None` guard would newly reject `teddy start "" -m "goal"`, which is why the guard mirrors the truthiness test; the case file's matrix probe recorded `mismatches: 0` for `if name:` and flagged the `not None` variant.
- `slugify` splits on `[^a-z0-9]+` (`core/utils/string.py`), so a message-derived fragment can never carry `/`. The hostile character reaches the system only through the positional `[NAME]` of `start`; `resume` declares no such argument and never calls `create_session`, so it is excluded from this slice.
- `tests/suites/unit/core/services/test_session_service_verbatim_name.py:18` was the only import of the private helper, used by two assertions (`:81`, `:86`) whose fragments the contract suite already covers; both went with the import. The parametrized rejection matrix (`:26-53`) reaches the rule through `create_session`, so it survived the move untouched.
- `tests/suites/acceptance/test_verbatim_session_name.py::test_start_rejects_a_path_hostile_name` already drives `start ../escape` over a real TTY with `input="prompt\ny\n"` and no `-m`. Under the fix the piped answer simply goes unused, so every existing assertion still holds and the no-prompt assertion is additive.
- `.githooks/check_architecture_boundaries.py` forbids only `core → adapters/registries/container` imports and adapter libraries inside `core`, so an inbound adapter importing a `core/utils/` helper is legal.
- All ten structural hooks scan literals, imports, or CSS, so none can express statement ordering. The deterministic gate for this defect is the acceptance regression assertion, not an invented checker.

## Scenarios
> As a developer starting a session, I want an unusable session name rejected before I am prompted for anything, so that the input I type is never discarded by a name I typed seconds earlier.

```gherkin
Given an initialized workspace with a terminal attached
When I run `teddy start nibber/test` without `-m`
Then no opening prompt appears
And the run fails with `Error: Invalid session name 'nibber/test': must not contain '/'`
And no directory is created under `.teddy/sessions/`
```

```gherkin
Given an initialized workspace
When I run `teddy start "Auth 2.0 Rewrite"` without `-m` and answer the opening prompt
Then the opening prompt fires as before
And the claimed session folder keeps the typed name verbatim
```

```gherkin
Given an initialized workspace
When I run `teddy start "" -m "fix the parser"`
Then the empty positional name is treated as absent
And the session folder derives from the message slug
```

## Edge Cases
- **Empty or whitespace-only fragment**: rejected with `must not be empty or whitespace-only`, because a folder name cannot be blank. Reachable through `create_session`; a whitespace-only typed name is truthy, so the pre-prompt check rejects it too and no prompt fires.
- **Path traversal segment**: a fragment containing `..` is rejected with `must not contain a path traversal segment`, because the fragment must never escape `.teddy/sessions/`.
- **Path-hostile character**: the first hostile character in sorted order is named in the reason (`must not contain '/'` for `nibber/test`), so the message stays byte-identical to what the acceptance suite asserts.
- **Control character**: rejected with `must not contain control characters`, because a control byte cannot survive into a portable folder name.
- **Trailing dot or space**: rejected with `must not end with a dot or a space`, because Windows silently strips them and two sessions would collide on the stripped name.
- **Non-ASCII portable segment**: `Auth 2.0 Änderung` is returned unchanged — only the message-slug path drops non-ASCII.
- **Long portable segment**: a 57-character fragment is returned unchanged; the slug length cap is a slug rule, not a folder rule.
- **Empty positional name**: falsy, so the guard skips validation and the fragment derives from the message; validating it instead would be a second behaviour change riding along with the ordering fix.
- **Rejection claims nothing**: a rejected name leaves `create_directory_exclusive` uncalled, so an invalid run never litters `.teddy/sessions/`.

## Key Unknowns
None. The ordering defect is reproduced, the fix is proven in a sandbox replica, and the guard predicate is settled by a six-shape matrix probe (`mismatches: 0`) — all recorded in the Case File. The harness question is answered by the existing TTY-driven acceptance test rather than an assumption, so nothing here needs a prototype or a spike before implementation.

## Impact
1. `[NEW]` `core/utils/paths.validate_session_segment` — the portable-path-segment rule in its one home, moved verbatim together with `_PATH_HOSTILE_CHARS`, `_is_control_char`, `_FIRST_PRINTABLE_ASCII`, and `_DELETE_CONTROL`. The module already owns the project's shared pure path helpers, so the rule reads as native there and no new module is invented. Additive: no existing caller changes in the same step.
2. `[MIGRATE]` `adapters/inbound/session_cli_handlers.handle_new_session` — validates a typed name after the interactor resolves and before the opening prompt. `start` is the only execution mode that reaches `create_session` with a typed NAME; `resume` declares no NAME argument and is explicitly excluded. `InvalidSessionNameError` then reaches the existing `_handle_startup_error` rendering (`Error: <message>`, exit 1) unchanged.
3. `[MIGRATE]` `core/services/session_service.SessionService.create_session` — resolves the fragment through the public helper as its first statement, so the preconditions, the raised error, and the claim-nothing-on-rejection behaviour are identical while only one copy of the rule exists.
4. `[MIGRATE]` `tests/suites/unit/core/services/test_session_service_verbatim_name.py` — the single private import moves to the public name and the two direct assertions follow; the parametrized `create_session` matrix is unchanged.
5. `[PRUNE]` `session_service._validate_session_fragment`, `_is_control_char`, `_FIRST_PRINTABLE_ASCII`, `_DELETE_CONTROL`, and `_PATH_HOSTILE_CHARS` — removed once both callers name the public helper, leaving no second copy to drift.
6. Documentation: `docs/architecture/core/utils/paths.md` (new operation plus its consumers), `docs/architecture/core/services/session_service.md` (the validation invariant now enforced through the shared helper), `docs/architecture/adapters/inbound/session_cli_handlers.md` (`handle_new_session` ordering and precondition), and the Session Name entry in `docs/architecture/ARCHITECTURE.md`.

## Deliverables
- [x] **Interface** - Add `validate_session_segment(fragment) -> str` to `core/utils/paths.py` with its four table constants and its five rejection reasons byte-identical, and drive its contract with unit tests: every rejection branch raising `InvalidSessionNameError` with its stated reason, and the verbatim-acceptance cases (non-ASCII, long, internal dots) returning their input unchanged. No existing caller changes, so the suite stays green; the temporary second copy of the rule is closed by the Migration deliverable.
- [x] **Adapter** - `handle_new_session` validates a typed name after the interactor resolves and before the opening prompt, guarded on `if name:`. The acceptance suite gains its two regression pins: no opening prompt for a path-hostile typed name, and an empty positional name still deriving its folder from the message.
- [x] **Migration** - `create_session` delegates to the public helper, and the private helper, its four constants, and the single test import are retired, so exactly one copy of the rule remains.

## Implementation Notes
- The rule landed in `core/utils/paths.py` as `validate_session_segment`, transcribed from `SessionService._validate_session_fragment` with the same five checks in the same order, the same four table constants, and the same `InvalidSessionNameError` payload. The private copy stays in `session_service.py` until the Migration deliverable, so one commit window holds two copies by design rather than by oversight.
- `_is_control_char` moved together with `_FIRST_PRINTABLE_ASCII` and `_DELETE_CONTROL` instead of being inlined, so the moved rule reads exactly as its source does and Migration deletes one contiguous block rather than rewriting conditions.
- The hostile-character reason derives from `sorted({...})[0]`, never from set iteration order, because the reason is an observed contract: `nibber/test` must keep reporting `'/'`. The contract suite pins the ordering with the `a?b*c` → `'*'` pair.
- Contract tests extended the existing `tests/suites/unit/core/utils/test_paths.py` rather than adding a file, following the one-suite-per-module convention the module already keeps: 17 rejection cases covering every reason plus the ordering pair, and 7 verbatim-acceptance cases (`Auth 2.0 Änderung`, a 57-character fragment, internal dots, a leading dot).
- `core/utils/paths.py` now imports `InvalidSessionNameError` from `core/domain/models/exceptions`. The boundary hook permits a `core`-internal import, and `exceptions.py` imports only `typing`, so no import cycle exists.
- Verification: the two-suite gate reported `62 passed`; the unfiltered suite reported `3205 passed, 5 skipped`.
- The pre-prompt check sits between the interactor resolve and the prompt block, guarded on `if name:` so an empty positional name keeps deriving from the message. `create_session` is untouched in this commit and still validates through its private copy, which is why the ordering guarantee became observable without changing any existing caller.
- Two acceptance pins carry the guarantee: `test_start_rejects_a_path_hostile_name` now asserts the opening prompt text is absent (red before the fix, with the prompt printed above the rejection), and `test_start_derives_the_folder_from_the_message_when_the_name_is_empty` drives `start "" -m "fix the parser"` and asserts the folder `20260417_120000-fix-parser`. The second one is a ratchet rather than a red: it fails only if the guard drifts to a presence test.
- The first empty-name expectation (`fix-the-parser`) was invented rather than derived. `slugify` strips an exhaustive stop-word table containing `the`, so the derived folder is `fix-parser`; the constant and this slice's verification text were corrected in the same pass. Any expected slug literal must be derived from the rule, never guessed.
- Verification: the acceptance suite reported `4 passed`; the unfiltered suite reported `3206 passed, 5 skipped`.
- Migration collapsed the two copies into one: `create_session` opens with `fragment = validate_session_segment(options.name)`, the private helper and its four constants are pruned as one contiguous block, and `InvalidSessionNameError`'s import left `session_service.py` with them, because the pruned helper was its only use in that module.
- The unit module's private import and its two direct assertions were deleted rather than migrated: both fragments (`build-the-complete-authentication-and-authorization-layer`, `Auth 2.0 Änderung`) are already in the contract suite's `PORTABLE_FRAGMENTS`, so keeping them would have been two tests calling one function with one input. The 15-case `create_session` rejection matrix and the verbatim-claim test keep the service path covered, making the coverage loss exactly the duplication.
- Verification: the three targeted suites reported `64 passed`, ruff check and format-check were clean, and the unfiltered suite reported `3204 passed, 5 skipped` — two fewer than the Adapter commit, matching the two superseded assertions.
- As-Built documentation records the rule in four places: `docs/architecture/core/utils/paths.md` as an operation with its rejection vocabulary and its `InvalidSessionNameError` dependency, `session_service.md` as the shared rule behind `validate_before_claim`, `session_cli_handlers.md` as the pre-prompt invariant `name_validated_before_prompt`, and `ARCHITECTURE.md` under Session Name and the Shared Path Utilities map line.
- Quality audit after the final commit: the three touched source files carry no `TODO`/`FIXME`/`XXX`/`NotImplemented` marker, and the only `placeholder` matches in `session_cli_handlers.py` are the pre-existing `_LOCAL_PLACEHOLDER_KEY` credential shim, which is production behaviour rather than a skeleton response.
- Caller inventory: `validate_session_segment` has exactly two production callers — the pre-prompt check at `session_cli_handlers.py:900` and `create_session` at `session_service.py:76` — and `create_session` has exactly one, `session_cli_handlers.py:921`. `resume` declares no NAME argument and never reaches `create_session`, so no execution mode bypasses the new check, and no pruned private symbol survives anywhere under `src/` or `tests/`.
- The relocation orphaned nothing: every helper left in `paths.py` is reachable from production or the suite — `strip_format_characters` from the parser infrastructure, `normalize_resource_path` from six modules, `prefer_markdown` from the session service, `match_prompt_stem` from the prompt manager and `prompts.py`, both session-root helpers from the planning service and the session orchestrator, and `validate_session_segment` from the adapter and the service.
- Test-hygiene audit found no redundant coverage left behind: the unit module's two deleted assertions duplicated the contract suite's `PORTABLE_FRAGMENTS`, which is why the suite count fell by exactly two, and the parametrized rejection matrix plus the verbatim-claim test remain the only direct coverage of `create_session`'s naming gate.
- Gate debt disposition: the regression assertion in `tests/suites/acceptance/test_verbatim_session_name.py::test_start_rejects_a_path_hostile_name` is the deterministic gate, because no structural hook in `.githooks/` can express statement ordering — all ten scan literals, imports, or CSS. A statement-ordering checker family would be new tooling, so it is scheduled in [Milestone 05](../../milestones/05-quality-gate-debt-reconciliation.md) with this case as its first customer rather than invented here. The `spikes/debug/late-session-name-validation/` evidence stays as preserved proof under the Experimental Code standard, which excludes `spikes/` from every gate.

## Verification
1. **A hostile typed name is rejected before the prompt:**
   In a scratch directory run `uv run teddy init`, then `uv run teddy start "nibber/test"`.
   Confirm no `What are we working on?` line appears, `Error: Invalid session name 'nibber/test': must not contain '/'` prints, the exit code is 1, and `.teddy/sessions/` gained no session.
2. **A portable typed name still prompts and is kept verbatim:**
   Run `uv run teddy start "Auth 2.0 Rewrite"` and answer the opening prompt.
   Confirm the folder `.teddy/sessions/<timestamp>-Auth 2.0 Rewrite` exists with capitals and spaces intact.
3. **An empty positional name still derives from the message:**
   Run `uv run teddy start "" -m "fix the parser"`.
   Confirm a session folder ending in `fix-parser` is created and no name error is printed.
