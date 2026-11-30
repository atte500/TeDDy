# Slice: Verbatim Session Names
- **Status:** In Progress
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** None
- **Scope Slug:** `session-naming`

## Goal

A session folder keeps the numbers its auto-generated slug derives from the first request, and a session name typed on the command line becomes the folder fragment exactly as typed. Today `Fix bug 42` collapses to `fix-bug` and `Auth 2.0 Rewrite` to `auth-rewrite`, so sessions of the same shape become indistinguishable in `.teddy/sessions/` and ambiguous in `teddy resume`.

## Context

- `slugify` (`core/utils/string.py`): lowercases the text, strips apostrophes, splits on `[^a-z0-9]+`, drops every word matching `\d` and every `STOPWORDS` entry, then joins whole words up to a 40-character cap. The digit drop is the single predicate `not re.search(r"\d", w)` in the word filter.
- `SessionService.create_session` (`core/services/session_service.py`): builds the folder as `f"{timestamp}-{slugify(options.name) or 'session'}"` where `timestamp = now().strftime("%Y%m%d_%H%M%S")`, so a name already resolved by `_determine_session_name` is slugified a second time.
- `_determine_session_name` (`adapters/inbound/session_cli_handlers.py`): returns a supplied `name` untouched, otherwise `slugify(message)`, otherwise `"session-auto"`. Its empty-slug case currently leans on the `or "session"` fallback inside `create_session`.
- `teddy start [name]`: the name is a Typer positional argument (`name: Optional[str] = typer.Argument(None, ...)` in `src/teddy_executor/__main__.py`). `create_session` has exactly one production caller (`session_cli_handlers.py`), so no flow feeds it an un-derived message.
- `SessionRepository._strip_prefix` removes a leading `^\d{8}_\d{6}-` and `resolve_session_from_slug` casefolds the remainder before matching, so `teddy resume <name>` resolves a session by its timestamp-stripped fragment. A verbatim name stays resolvable through that same rule.
- `_claim_session_root` claims each candidate through an exclusive directory creation and retries via `_calculate_continuation_name`, which increments a trailing `-<digits>` suffix (`feat-2` becomes `feat-3`) or appends `-2` to a suffix-free base.
- `SessionOptions` (`core/domain/models/session.py`) is a frozen dataclass whose `name` field carries no validation today.
- `core/domain/models/exceptions.py`: domain errors inherit `TeddyError`, and `ARCHITECTURE.md` forbids a bare `ValueError` for a domain-level rejection. No session-naming error exists yet.
- Surfaces that derive a session folder name, all reaching the same `_determine_session_name` → `create_session` pair: `teddy start [name]`, `teddy start -m <message>`, `teddy start` with the prompted initial message, and `--pipeline` runs.
- Surfaces excluded because they only read an existing folder name: `teddy resume` slug resolution, and the replan continuation name (`Path(turn_dir).parent.name`).
- Dead code in scope: `rename_session` is declared on `ISessionManager` (`core/ports/outbound/session_manager.py`) and `ISessionRepository` (`core/ports/outbound/session_repository.py`), implemented by `SessionService` (pure delegation) and `SessionRepository` (a prefix-preserving wrapper over `move_path`), and covered only by the three tests in `tests/suites/unit/core/services/test_session_service_robustness.py`. It has zero production callers: the auto-naming that once used it is gone, so `SessionPlanner.trigger_new_plan` simply returns `Path(turn_dir).parent.name`. Two component docs still describe it (`docs/architecture/core/ports/outbound/session_manager.md`, `docs/architecture/core/services/session_service.md`), and the `DummyManager` facade in `tests/suites/unit/core/ports/test_session_manager_contract.py` declares a stub for it.
- Terminal ergonomics, not a design question: a verbatim name may contain spaces or capitals, so resuming it needs shell quoting (`teddy resume "Auth 2.0 Rewrite"`). The timestamp prefix is still prepended, because ordering, `get_latest_session_name`, and `_strip_prefix` all rely on it.

## Scenarios

> As a developer starting a session, I want the session folder to keep the numbers in my request and to keep a name I typed verbatim, so that I can find and resume the right session without decoding a mangled slug.

```gherkin
Given no session folder ends with "fix-bug-42-parser"
When I run `teddy start -m "Fix bug 42 in the parser"`
Then a session folder is created as ".teddy/sessions/<YYYYmmdd_HHMMSS>-fix-bug-42-parser"
```

```gherkin
Given no session folder ends with "Auth 2.0 Rewrite"
When I run `teddy start "Auth 2.0 Rewrite"`
Then a session folder is created as ".teddy/sessions/<YYYYmmdd_HHMMSS>-Auth 2.0 Rewrite"
```

```gherkin
Given the session folder ".teddy/sessions/20261130_120000-Auth 2.0 Rewrite" exists
When I run `teddy resume "Auth 2.0 Rewrite"`
Then that session is resumed
```

```gherkin
Given the sessions root is unchanged
When I run `teddy start "../escape"`
Then the run fails with an InvalidSessionNameError naming the rejected fragment
And no directory is created outside ".teddy/sessions/"
```

## Edge Cases

- **Empty fragment**: if the supplied name is empty or whitespace-only, then `create_session` raises `InvalidSessionNameError`, because an empty fragment would produce a bare timestamp folder that `_strip_prefix` resolves to an empty slug.
- **Path-hostile fragment**: if the fragment contains `/`, `\`, `..`, a control character, or a character illegal in a Windows path segment (`<`, `>`, `:`, `"`, `|`, `?`, `*`), then `create_session` raises `InvalidSessionNameError` before claiming the root, because removing slugification would otherwise let a name escape `.teddy/sessions/`.
- **Trailing dot or space**: if the fragment ends with `.` or a space, then it is rejected, because Windows silently strips those characters and two sessions could collide.
- **Empty message slug**: if `slugify(message)` returns an empty string, then `_determine_session_name` returns `"session"`, reproducing the fragment `create_session` derived through its own `or "session"` fallback, because the fallback moves to the derivation seam without changing the resulting folder.
- **Long verbatim fragment**: if the supplied fragment exceeds 40 characters, then it is kept in full, because the cap is a slug rule, not a folder rule.
- **Digit-suffixed collision**: if the supplied fragment `feat-2` is already claimed, then the claimed root ends in `feat-3`, because `_calculate_continuation_name` increments the trailing number rather than appending `-2`.
- **Digit adjacent to punctuation**: if the message is `Feature 2.0 release`, then the slug is `feature-2-0-release`, because `.` remains a word separator.
- **Non-ASCII fragment**: if the supplied name contains non-ASCII characters, then it is kept verbatim, while a message-derived slug still drops them, because only the slug path applies the ASCII word filter.

## Key Unknowns

None blocking. Both `[Domain]` decisions were confirmed by the user on 2026-11-30, along with the instruction to prune the dead `rename_session` path inside this slice.

- [x] [Domain] Rejection instead of silent normalization: a fragment that cannot be a single portable path segment is rejected with `InvalidSessionNameError`, because silently transforming it would contradict "keep exactly as is". If reversed, `create_session` gains a normalization step and the error class is dropped.
- [x] [Domain] Timestamp prefix on a verbatim name: the prefix is still prepended and only the name portion is verbatim, because ordering, `get_latest_session_name`, and `resolve_session_from_slug` all depend on it. If reversed, `_strip_prefix`, the resume lookup, and session ordering change together.
- [x] [Functional] Names containing spaces need shell quoting: resolved by documenting the quoted resume form in the Scenario and Verification steps rather than by forbidding spaces, so no prototype is required.

## Impact

1. `[EXTEND]` `core/domain/models/exceptions.py` — add `InvalidSessionNameError(TeddyError)` carrying the rejected fragment.
2. `[EXTEND]` `core/utils/string.py.slugify` — keep digit-bearing words; the stopword filter, ASCII split, and 40-character cap stay unchanged.
3. `[MIGRATE]` `core/services/session_service.py.create_session` — treat `SessionOptions.name` as the final folder fragment, validate it as one portable path segment, and stop slugifying; the `or "session"` fallback and the `slugify` import leave with it. The same commit migrates the acceptance expectations that hardcode a slugified literal, because a name whose slug differs from itself (`my-session`, `turn-1`, `my-feature`) changes its folder the moment slugification leaves.
4. `[MIGRATE]` `adapters/inbound/session_cli_handlers.py._determine_session_name` — own the empty-slug fallback so the message path never hands `create_session` an empty fragment.
5. `[PRUNE]` `rename_session` across all four declarations (`ISessionManager`, `ISessionRepository`, `SessionService`, `SessionRepository`), its two component-doc sections, the `DummyManager` stub, and `tests/suites/unit/core/services/test_session_service_robustness.py`, once nothing references them. `resolve_session_from_slug` needs no change because it already matches the timestamp-stripped fragment.

## Deliverables

- [x] **Interface** - Add `InvalidSessionNameError(TeddyError)` to `core/domain/models/exceptions.py`, carrying the rejected fragment in its message. Document `SessionOptions.name` as the final single-segment folder fragment (docstring only; the frozen field and its signature stay unchanged).
- [x] **Core** - Slug digit retention: in `slugify`, keep digit-bearing words by dropping the `\d` filter, update its docstring plus the module comment to match, and migrate the two slug unit expectations that encode the old digit stripping in the same commit.
- [x] **Adapter** - In `_determine_session_name`, return `slugify(message) or "session"` for the message path, so the fallback that leaves `create_session` reappears at the derivation seam with the identical folder fragment and no existing expectation changes; pin the fallback branch with a unit test at the handler seam. Ordered ahead of the verbatim-fragment deliverable so the message path never hands `create_session` an empty fragment.
- [x] **Core** - Verbatim folder fragment: in `create_session`, validate `options.name` as one portable path segment, raise `InvalidSessionNameError` on violation, build `f"{timestamp}-{options.name}"`, and prune the slugify call, the `or "session"` fallback, and the now-unused import. Migrate in the same commit every existing expectation whose literal folder name encodes the old stopword-driven slugification (`test_session_resume_robustness.py`, `test_streamlined_init.py`), because the behavior change and those literals cannot be separated by a green commit; the `test_ai_telemetry.py` literal already migrated with the slug deliverable.
- [x] **Migration** - Cover the Scenarios and Edge Cases through new tests on the string, session-service, CLI-handler and acceptance surfaces, without adding global patching: a digit-bearing message slug, a verbatim name with capitals and spaces, a verbatim-name resume, and the empty, path-hostile, trailing dot or space, over-long, digit-suffixed-collision and non-ASCII fragment cases.
- [ ] **Cleanup** - Prune the dead `rename_session` path now that no caller remains: drop the method from `ISessionManager`, `ISessionRepository`, `SessionService`, and `SessionRepository`; delete `tests/suites/unit/core/services/test_session_service_robustness.py` (all three of its tests cover only that method); drop the `DummyManager` stub from the session-manager contract test; delete the `rename_session` sections from `docs/architecture/core/ports/outbound/session_manager.md` and `docs/architecture/core/services/session_service.md`; and confirm `git grep rename_session -- src tests docs/architecture` returns nothing. Then record the Session Name versus Session Slug distinction in the `ARCHITECTURE.md` Ubiquitous Language, so later work does not re-confuse the verbatim folder fragment with its slugified derivation.

## Implementation Notes

- Audit finding (2026-11-30): the Core deliverable was decomposed in two. Slug digit retention ships alone with its two unit expectations. The verbatim `create_session` fragment ships with the acceptance literal migrations whose literals encode the old slugification (`test_session_resume_robustness.py:83,109,169`, `test_streamlined_init.py:55`), because those literals fail the instant the behavior changes, so no green commit can separate them. The original Migration deliverable narrowed to new Scenario/Edge-Case coverage. Correction recorded during implementation: `test_ai_telemetry.py:135,142` encoded digit stripping of the `turn-1` positional name, not stopword removal, so it migrated inside the slug commit instead.
- Verified during the audit: `create_session` has exactly one production caller; no existing `SessionOptions(name=...)` carries a digit, capital or space, so only the literals above migrate; `rename_session` has zero production callers.
- Interface deliverable: `InvalidSessionNameError(TeddyError)` composes its own message as `Invalid session name '<fragment>': <reason>` from `(fragment, reason)`, so the Core validation sites pass a reason rather than a pre-formatted string and the CLI's `Error: {error}` rendering names the rejected fragment without any change at the boundary. The contract tests live in `tests/suites/unit/core/domain/models/test_invalid_session_name_error.py`, beside the `PdfExtractionError` precedent, and assert `TeddyError` inheritance, the two payload attributes, and the composed message.
- `SessionOptions.name` gained a docstring only: it is the final folder fragment, `YYYYmmdd_HHMMSS-<name>`, and must be exactly one portable path segment. The frozen dataclass field and every signature are unchanged, so the DTO remains additive and no caller migrates.
- Slug digit retention deliverable: `slugify` keeps digit-bearing words, so `Fix bug 42 in the parser` yields `fix-bug-42-parser`, while the ASCII split, the stopword filter and the 40-character whole-word cap are untouched. Exactly two unit expectations encoded the old rule and flipped in the same commit: `test_slugify_special_characters` (`refactor-auth-service` → `refactor-auth-service-v2`) and the renamed `test_slugify_keeps_digit_bearing_words` (`feature-2-0-release`, `fix-bug-42`, `update-v3-api`). The remaining twelve slug expectations contain no digit-bearing word and stayed byte-identical, which is the empirical evidence that the change is scoped to the single `\d` predicate.
- Deviation: the deliverable named the docstring "plus the module comment", but the only comment claiming digit stripping was the inline `# 2. Split and filter stopwords ...` inside `slugify`; the module-level `STOPWORDS` comment carries no digit claim, so no other comment changed.
- Local Flaw surfaced by the Integration gate: `test_ai_telemetry.py` seeded its session folder from the `turn-1` positional name, and `create_session` slugified that name to `turn`, so the literal `20260417_120000-turn` encoded digit stripping itself. Both lookups (the `run_resume` path and the `02/meta.yaml` read) now read `20260417_120000-turn-1`, which is why that migration belongs to the slug commit rather than the verbatim-fragment commit.
- Deliverable reorder (2026-11-30): the Adapter deliverable ships ahead of the verbatim-fragment Core deliverable. Six acceptance cases start with a bare stopword message — `-m "hi"` in `test_api_key_flag_removal.py:58`, `test_api_key_setup_wiring.py:43`, `test_local_endpoint_api_key_placeholder.py:63`, `test_provider_aware_api_key_prompt.py:69`, and `-m "hello"` in `test_preflight_drift_notification.py:31,59` — and `hi`/`hello` are `STOPWORDS`, so `slugify` returns `""`. A `create_session` that validates before the fallback moves to the derivation seam would reject all six and turn the verbatim-fragment commit red. The Adapter change stays behavior-preserving while `create_session` still slugifies, because `slugify("session") == "session"`, so it is a green step on its own. This overrides the template's `Core -> Adapter` default via the primary rule that every commit stays green.
- The Adapter deliverable needs its own test: `test_session_cli_handlers_slug_fallback.py` exercises `_resolve_session_name` (resume path resolution via `resolve_session_from_path` then `resolve_session_from_slug`), a different helper from `_determine_session_name`, so it constrains nothing about creation naming and the fallback branch gets a new unit expectation at the handler seam.
- Adapter deliverable: `_determine_session_name` now returns `slugify(message) or "session"`, and its docstring was rewritten from "Determine session name (slugify message if name is missing)" to "Derive the session folder fragment, slugifying the message if unnamed" so it names the derivation responsibility rather than a removed implementation. The Red state was exactly the predicted pair — `assert '' == 'session'` on the stopword branch — while the verbatim-name, slugified-message and `session-auto` branches already passed, proving the fallback was the only missing behaviour; the Green is one expression. The new module `tests/suites/unit/adapters/inbound/test_session_name_derivation.py` sits beside the slug-fallback test rather than inside it, because that file owns `_resolve_session_name` (resume resolution) and mixing creation naming in would blur two responsibilities. The function is pure, so the test needs no fixtures, container or patching. Integration gate: 2936 passed, 5 skipped — the previous baseline plus the four new tests — confirming that `slugify("session") == "session"` keeps every existing folder fragment byte-identical while `create_session` still slugifies.
- Core deliverable (verbatim fragment): `_validate_session_fragment` is a module-level pure helper placed beside the module's existing `_as_usage_count`, so the rule is unit-testable without constructing the service. Its rejection order is fixed and observable — empty or whitespace-only, then `..` traversal, then the Windows-hostile characters (`/ \ < > : " | ? *`), then control characters (`ord < 32` or `127`), then a trailing dot or space — which is why `../escape` reports the traversal reason and not the separator. `create_session` calls it as its first statement, so a rejected name claims nothing: the parametrized test asserts `create_directory_exclusive` was never called for all 15 bad shapes.
- `create_session` now builds `f"{timestamp}-{fragment}"`; the `slugify` import narrowed to `canonical_agent_name` (its only remaining use) and the `or "session"` fallback left the service with it. The Adapter deliverable is what makes this safe: `_determine_session_name` already returns `slugify(message) or "session"`, so the message path can never hand the service an empty fragment. The two deliverables are ordered accordingly, which is why neither commit went red.
- Red and Green observed as predicted: `ImportError: cannot import name '_validate_session_fragment'` was the sole collection error, proving the helper was the only missing behaviour; after the four source edits the module reported 18 passed (15 parametrized rejections plus the verbatim-claim, long-fragment and non-ASCII cases) and the two migrated acceptance modules reported 7 passed.
- Migration set executed exactly as audited: `test_streamlined_init.py` `20260417_120000-feature` became `-my-feature`, and the three `20260417_120000-session` literals in `test_session_resume_robustness.py` became `-my-session`. No fifth site surfaced — the mechanical enumeration's remaining DIFFERS hits all resolve to CLI flags (`--agent`, `-y`), a direct `_initialize_meta_data` call (`s`), mocked session services (`follow-up`, `test_session`), a pre-seeded on-disk folder (`20260515_120000-resume-new`), or an agent-prompt error path (`test-no-agents`).
- Deliberate merge of two Edge Cases: the over-long fragment and the non-ASCII fragment are pinned as unit expectations here rather than deferred to the Migration deliverable, because they are properties of the validator this deliverable introduces, not of an outer surface. Migration therefore narrows to acceptance-level coverage of creating and resuming a verbatim name with capitals and spaces.
- Integration gate: 2954 passed, 5 skipped — the 2936 baseline plus the 18 new tests — confirming no untouched module depended on a slugified folder.
- Migration deliverable: `tests/suites/acceptance/test_verbatim_session_name.py` pins the three outer-boundary behaviours the earlier deliverables could only imply from below. A typed `Auth 2.0 Rewrite` produces a folder literally named `20260417_120000-Auth 2.0 Rewrite` containing `01/plan.md` while the slugified `20260417_120000-auth-rewrite` alternative does not exist; `teddy resume "Auth 2.0 Rewrite"` resolves it; `teddy start "../escape"` exits non-zero with the fragment named and leaves `.teddy/sessions/` empty. No existing acceptance test covered any of these: their names (`my-feature`, `my-session`, `add-user-auth`) were already their own slugs, so they would have passed before this slice and proved nothing about verbatim behaviour.
- The collision Edge Case needed no acceptance coverage: `test_claim_session_root_retries_via_continuation_name_when_digit_suffix_occupied` (`feat-x-2` → `feat-x-3`) and `test_claim_session_root_continuation_chain_walks_multiple_hops` (`foo-2` → `foo-4`) already assert the increment chain, so adding a third would have been duplication the Verification audit deletes again.
- The three tests went green on first run, which is the expected shape for a Migration deliverable rather than a missing Red: the behaviour shipped in `bc9ccb81`, and this deliverable's job is to pin an existing contract at the outermost boundary instead of driving new logic. What it proves is that the validation, the verbatim claim and the timestamp-stripped resume rule all compose correctly through the real CLI, not merely at the seams they were unit-tested at.
- Assertion shape chosen from evidence: `_handle_startup_error` renders the rejection through `typer.echo(..., err=True)`, so the test asserts against `result.stdout + result.stderr` — the same form `test_api_key_flag_removal.py` and `test_cli_polish.py` already use, rather than assuming a click runner that merges streams.
- Integration gate: 2957 passed, 5 skipped — the 2954 baseline plus the three new acceptance tests — with no regression in any module that a verbatim folder could disturb.
- Test-harness debt introduced here: this module carries a third copy of `make_mock_response` and a near-identical `.teddy` workspace seeder. Dispositioning it (shared fixture versus a milestone-06 consolidation entry) is deferred to the Verification audit, which can count the duplication across all acceptance modules before deciding whether extraction is in-scope.

## Verification

1. **Digit-bearing auto slug:**
   Run `teddy start -m "Fix bug 42 in the parser"`.
   Verify the output contains `Session created at: .teddy/sessions/` followed by a `YYYYmmdd_HHMMSS-fix-bug-42-parser` folder, and confirm it with `ls .teddy/sessions`.
2. **Verbatim name:**
   Run `teddy start "Auth 2.0 Rewrite"`.
   Verify the created folder is `.teddy/sessions/<YYYYmmdd_HHMMSS>-Auth 2.0 Rewrite`, preserving the capitals, spaces, and the `2.0`.
3. **Resume a verbatim name:**
   Run `teddy resume "Auth 2.0 Rewrite"`.
   Verify the session resumes instead of reporting no matching session.
4. **Rejected path-hostile name:**
   Run `teddy start "../escape"`.
   Verify the command fails with a message naming `InvalidSessionNameError` and the rejected fragment, and confirm with `ls .teddy/sessions` that no new folder appeared.
