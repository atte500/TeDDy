# Slice: Robust Image-Rejection Handling
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** None
- **Component Docs:** [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md), [PlanningService](/docs/architecture/core/services/planning_service.md), [SessionService](/docs/architecture/core/services/session_service.md), [SessionLifecycleManager](/docs/architecture/core/services/session_lifecycle_manager.md)
- **Scope Slug:** `robust-image-rejection`

## Goal

Stop classifying a provider's image refusal by matching its prose, which already failed in production and crashed a session. Replace it with an empirical probe — strip the image parts and retry once; if that clears the failure, the image was the cause — and translate every failure the hydration retry can raise, so no raw library exception ever reaches the terminal. Record the rejection per image so a single bad image is not held against a vision-capable model for the whole session.

## Context

- **Reproduced crash:** `teddy start --model openrouter/deepseek/deepseek-chat-v3.1 -c assets/banner.png` ends with `Error: litellm.NotFoundError: NotFoundError: OpenrouterException - {"error":{"message":"No endpoints found that support image input","code":404,...}}` instead of a degraded text turn.
- **Hint mismatch:** `LiteLLMAdapter._IMAGE_REJECTION_MESSAGE_HINTS` declares nine sentences. OpenRouter's exact text matches **none** (probe: `hints matching OpenRouter's message: (none)`); the near-miss substring `"support image input"` is present but no declared hint is.
- **Error surface:** the raised `litellm.NotFoundError` carries `status_code=404`; `is_transient_status_code(404)` is `False`; `.message` is parseable JSON exposing `error.metadata.failed_routing_step = "Filter by Image Support"`; `.body` is `None`; `.response` is an `httpx.Response`. litellm ships no image-capability exception class (28 classes; only `ImageFetchError`, which is about fetching bytes, not model capability).
- **The escape path:** the retry loop (`litellm_adapter.py:169-197`) catches, then calls `_handle_hydration_retry`. That helper fires on `_is_not_found_error(error) and self._hydrator` (line 853), hydrates, and re-issues `litellm.completion(messages=messages, **params)` **unguarded at line 866, inside the `except` block**. A 404 image rejection is a NotFound, so hydration intercepts it before any classification, retries *with the image still attached*, fails again, and the second failure — raised inside the handler — is caught by nothing. The translated `LlmApiError` path the loop normally produces is therefore skipped; this is why the terminal prints a raw library type.
- **Model rewrite evidence:** the user's second turn printed `deepseek/deepseek-chat-v3.1`, having lost the `openrouter/` prefix — `_hydrate_all_candidates` rewrote the model param before re-issuing, confirming hydration ran.
- **Time-based budget:** the loop is bounded by elapsed monotonic time, never attempt count (`RetryBudget(self._monotonic)`); the comment above it states `final_params` reaches the provider unchanged on every attempt. Any probe must not disturb that contract.
- **Existing degradation machinery:** `PlanningService._model_rejects_images(meta, model)` reads a per-session `images_unsupported` list of model strings; `_degrade_image_context` replaces each `image_reference_line(attachment)` with `image_unsupported_line(model)` and empties `attachments`; `SessionService._persist_next_meta` carries `images_unsupported` forward (session_service.py:644). `ImageInputUnsupportedError(TeddyError)` currently carries the model.
- **Digest material exists:** `build_image_attachment` sets `digest = "sha256:" + hashlib.sha256(data).hexdigest()`, so a per-image record key needs no new data. `_request_includes_image(messages)` already walks content parts for `type == "image_url"`.
- **Harness seams:** `tests/suites/unit/adapters/outbound/test_litellm_adapter_retries.py` drives the adapter through the `_litellm_provider` constructor seam with a scripted provider, so a reject-then-succeed script is expressible without `mock.patch` or a bare `MagicMock`. `test_litellm_adapter_image_rejection.py` already uses a hand-written scripted provider; `test_planning_image_degradation.py` covers the core degradation path.

## Scenarios

> As an operator, I want a routing provider that cannot accept images to yield a text-only turn rather than a crash, so a session survives the mistake.

```gherkin
Given the model is a routing alias the provider will not serve for image input
When a plan sends a request that carries an image part
Then the request fails permanently
And the adapter strips the image parts and retries once
And the retry succeeds
And the turn completes as text with the image rendered as a not-shown line
And no raw library exception reaches the terminal
```

> As an operator, I want a single bad image not to disable vision for the rest of the session, so a good image still gets inspected.

```gherkin
Given the model rejected image A and recorded its digest
When a later turn sends image B with a different digest
Then the request carries image B
And if the model accepts it the turn proceeds normally
```

## Edge Cases

- **Text-only turn fails**: If no message carried an `image_url` part, then no probe runs and the failure is translated exactly as today, because there is no image to blame.
- **Auth failure with an image**: If the failure is an authentication error, then `ConfigurationError` is raised and no probe runs, because retrying without the image cannot fix a bad key.
- **Transient failure with an image**: If the failure is transient (a 5xx or a connection error), then the time-based retry loop handles it and no probe runs, because a transient fault is not a verdict.
- **Confirmation retry also fails**: If stripping the images and retrying still fails, then the original error is translated and re-raised, because the image was innocent.
- **Several images in one turn**: If one request carries multiple images, then the single confirmation strips them all, and every digest present in the failed request is recorded for that model; this is exact for the common one-image turn and conservative when several are co-sent (a good image may be recorded and skipped until a new session clears the record). Per-image bisection is out of scope.
- **Provider-side `ImageFetchError`**: If a provider reports it could not fetch an image, a strip-and-retry would misread the image as unsupported; this is mitigated by always sending inline data URLs rather than remote URLs, and is documented rather than solved.
- **Recorded digest next turn**: If a recorded `(model, digest)` is present, then that attachment is degraded before sending and costs no request.
- **Model changed**: If a different model string is configured, then it is a different key and the image is attempted, preserving today's non-sticky re-evaluation.
- **Resume**: If a session is resumed, then the record is cleared so a provider that gained capability, or a model switched between sittings, is re-evaluated at the cost of one probe.
- **Non-image 404**: If a 404 arrives on a request with no image, then hydration proceeds as today but its re-issue is wrapped, so a second failure is translated, never raw.

## Key Unknowns

No unresolved unknowns. Both defects are reproduced against source and a live run, the replacement mechanism is specified under `Scenarios` and `Impact`, the per-image key material (`ImageAttachment.digest`) exists, and the test seams are established. Ready for the Developer.

## Impact

1. `[NEW]` `ImageRejectionCandidateError(TeddyError)` in `core/domain/models/exceptions.py` — carries the model, the digests present in the failed request, and the original exception as cause.
2. `[EXTEND]` `LiteLLMAdapter.get_completion` — before hydration, gate on "request carried an image part AND the failure is permanent AND not auth" and raise the candidate, deriving each image part's digest from its data URL.
3. `[EXTEND]` `LiteLLMAdapter._handle_hydration_retry` — wrap the re-issued `litellm.completion` so its failure routes through `_raise_specific_completion_errors` and cannot escape raw.
4. `[PRUNE]` `LiteLLMAdapter._IMAGE_REJECTION_MESSAGE_HINTS` and `_is_image_support_rejection` — removed; prose matching is replaced by the structural gate plus falsification.
5. `[PRUNE]` `ImageInputUnsupportedError` — superseded by the candidate signal and the core's confirmation; update its references and the component doc.
6. `[MIGRATE]` `PlanningService` — on a candidate, strip the unrecorded image attachments, resend once, and on success record each stripped digest for the model (reusing `_degrade_image_context` for the rewritten payload); on failure re-raise the original translated error.
7. `[MIGRATE]` `PlanningService._model_rejects_images` / `_degrade_image_context` — key on `(model, digest)` and degrade only the recorded digests, leaving other images in the turn intact.
8. `[MIGRATE]` `SessionService._persist_next_meta` — persist the structured `(model → digests)` record under the existing carry-forward whitelist, replacing the model-string list.
9. `[MIGRATE]` `SessionLifecycleManager` — clear the image-rejection record on resume.
10. `[MIGRATE]` `litellm_adapter.md` and `planning_service.md` — document the empirical mechanism, the per-digest record, and the resume clearing.

## Deliverables

Ordered extend → migrate → prune so every commit stays green for a cross-boundary behavior replacement. The Interface adds the new signal while the legacy exception stays untouched; Core and Adapter migrate their own consumers; Cleanup owns the single prune. The tracer bullet (Wiring) follows Core and Adapter because it drives the real adapter and the real planning service together, and cannot pass until both raise and handle the candidate.

- [x] **Interface** - Add `ImageRejectionCandidateError(model, digests, cause)` as a `TeddyError`; keep `ImageInputUnsupportedError` untouched so every existing caller stays green.
- [x] **Harness** - Add a scripted provider that rejects OpenRouter's exact image 404 while any `image_url` part is present and succeeds once it is gone, plus a helper asserting the confirmation request carries no `image_url` part.
- [x] **Core** - Handle the candidate in `PlanningService`: strip the unrecorded image attachments, resend once, and on success record each stripped digest for the model; re-raise the translated error on failure. Degrade only recorded digests before sending. Switch the record to `(model → digests)` while still accepting the legacy signal.
- [x] **Adapter** - Raise the candidate from the structural gate (image part + permanent + non-auth) before hydration, deriving each digest from its data URL; wrap the hydration re-issue so its failure is translated and never escapes raw.
- [x] **Wiring** - Drive an acceptance run whose turn sends an image through the real adapter, planning service, and session to the scripted reject-then-succeed provider; it completes as text, records the digest, and surfaces no raw exception.
- [x] **Migration** - Carry the `(model → digests)` record forward through `_persist_next_meta`, clear it on resume in `SessionLifecycleManager`, and rewrite `litellm_adapter.md` / `planning_service.md` for the empirical mechanism and record lifecycle.
- [x] **Cleanup** - Remove the prose hint table and the superseded `ImageInputUnsupportedError`, migrate the remaining degradation test to inject the candidate, and confirm no caller references them.

## Implementation Notes

Not started. All Key Unknowns are resolved, so this slice is ready for the Developer.

**Re-partition (Orientation audit):** The first draft put the `ImageInputUnsupportedError` prune inside the Interface deliverable, which would delete a shared seam (imported by the adapter, the planning service, and their tests) before the replacement exists — a breaking change. The deliverables are now ordered extend → migrate → prune: Interface adds `ImageRejectionCandidateError` only; Core and Adapter migrate their own consumers; Cleanup prunes the legacy exception and the prose hint table. Wiring follows Core and Adapter because its acceptance run drives the real adapter and the real planning service together and cannot pass until both raise and handle the candidate. The `(model → digests)` record needs no `_persist_next_meta` change (the key is carried verbatim), so the session work reduces to the resume-clear plus documentation.

**Interface (as built):** `ImageRejectionCandidateError(TeddyError)` lives in `core/domain/models/exceptions.py`, carrying `model`, `digests` (stored as an immutable tuple so a caller cannot mutate the record key set), and `cause` (the original provider exception, so a failed confirmation is re-raised translated rather than raw). Its message names the model so a caught boundary report is actionable. The contract test `tests/suites/unit/core/domain/models/test_image_rejection_candidate_error.py` (4 cases) pins the `TeddyError` inheritance, the carried model/digests/cause, and the model in the message, mirroring the existing per-exception contract files. `ImageInputUnsupportedError` is untouched, so the adapter, the planning service, and both image tests stay green. Full suite at this deliverable: 3425 passed, 5 skipped.

**Harness (as built):** `ImageRejectingLitellmProvider` lives in `tests/harness/setup/litellm_doubles.py` as a sibling to the preflight-only `FakeLitellmProvider`. While any message carries an `image_url` content part it raises a `NotFoundError` (class named to match the adapter's type-name check) carrying `status_code=404` (permanent, so the budget never retries) and OpenRouter's exact refusal prose; once the parts are gone it returns a well-formed text completion. It records every completion in `completion_calls`, answers `validate_environment`/`get_llm_provider`, exposes an empty `model_cost`, and needs no hydrator, so a reject-then-succeed script is expressible through the injected seam without `mock.patch`. `assert_no_image_parts` in `tests/harness/setup/content_parts.py` sits beside `assert_content_parts`: a degraded string payload trivially passes, a list payload is walked so a leftover `image_url` part fails loudly. The seven-case harness test `tests/suites/unit/test_image_rejection_harness.py` pins both doubles. Full suite at this deliverable: 3432 passed, 5 skipped.

**Core (as built):** `PlanningService._run_generation_with_image_fallback` now degrades and confirms per digest. `_recorded_rejected_digests` reads the `(model → digests)` record and returns only the digests this model already refused; a legacy bare-list record (model string present) treats every current attachment as recorded, so an old session still degrades. `_degrade_image_context(full_context, context, model, digests)` rewrites each named digest's reference line to `image_unsupported_line(model)` and removes only those attachments, so a different image in the same turn is still sent. On `ImageRejectionCandidateError` the named digests are stripped, `input.md` is rewritten through `_prepare_generation_request`, and the request is resent once; only a passing confirmation records the stripped digests via `_record_rejected_digests` (a deduplicated dict), because the retry clearing the failure proves the image was the cause. A still-failing confirmation re-raises `LlmApiError(f"LLM Completion failed: {candidate.cause}") from candidate.cause` — the original failure translated, never raw. The legacy `ImageInputUnsupportedError` path is behaviourally unchanged: it records every sent digest, degrades all of them, and retries once, so the adapter and its image test stay green until the Adapter deliverable migrates the raise site. `_persist_next_meta` copies `images_unsupported` verbatim, so the dict survives a turn boundary with no session-service change. Tests in `test_planning_image_degradation.py`: the three legacy record assertions migrated to `{MODEL: [digest]}` shape, plus three new cases — a candidate strips/retries/records, a failed confirmation re-raises the translated original, and only the recorded digest is degraded while a fresh image is still carried. Full suite at this deliverable: 3435 passed, 5 skipped.

**Adapter (as built):** The prose hint table is bypassed by a structural gate. `get_completion`'s per-attempt `except` now calls `_raise_image_rejection_candidate_if_applicable(e, final_params.get("model"), messages)` **before** `_handle_hydration_retry`, so a permanent, non-auth failure of an image-bearing request raises `ImageRejectionCandidateError` before hydration can intercept the 404 and re-issue with the image still attached — the exact escape path the slice reproduced. The gate reuses the existing classifiers (`_request_includes_image`, `_is_transient_completion_error`, `_is_auth_error`), so a transient fault stays on the time-based retry loop and an auth failure stays a `ConfigurationError`; neither blames the image. `_image_digests` walks every `image_url` part and derives its digest via `digest_from_data_url`, so the digests the candidate names match the record key the core uses; a remote URL carries no bytes to hash and contributes nothing, which is correct because a session always sends inline data URLs. `image_digest` and `digest_from_data_url` live in `core/utils/images.py`, and `build_image_attachment` now delegates to `image_digest`, so the `sha256:` format is single-sourced across the agent's reference line, the session record, and the adapter's derivation. `_handle_hydration_retry`'s re-issue is wrapped: a second failure routes through `_raise_specific_completion_errors` and otherwise raises `LlmApiError` from it, so no raw library type escapes the handler. The prose table and the `ImageInputUnsupportedError` raise site remain for Cleanup to prune; on this commit the gate preempts the prose path for image failures and every existing adapter test stays green. Tests: three digest-helper cases in `test_images.py`; `test_litellm_adapter_image_rejection.py` rewritten to assert the candidate (model, digests, cause), the multi-digest case, the no-image → `LlmApiError` guard, the auth → `ConfigurationError` guard, and the transient → retried `LlmApiError`; and a new `test_litellm_adapter_hydration_retry.py` proving a failed metadata re-issue is translated. Full suite at this deliverable: 3441 passed, 5 skipped.

**Wiring (as built):** `tests/suites/acceptance/test_image_rejection_wiring.py` is the tracer bullet: it hand-builds a real `PlanningService(PlanningPorts(...))` whose `llm` port is a real `LiteLLMAdapter(config_service=mock_config, _litellm_provider=ImageRejectingLitellmProvider())`, mirroring the degradation drive's assembly and the retry-window wiring's real-adapter construction (no `mock.patch`, no bare `MagicMock`). The context double returns a `ProjectContext` carrying one `ImageAttachment` built from `build_minimal_png`, `mock_fs.read_file_bytes` returns the same bytes, and the turn is driven through `generate_plan`. The scripted provider refuses the image-bearing request with OpenRouter's exact 404 and serves the stripped confirmation, so the run asserts exactly two completions, the second carrying no `image_url` part (`assert_no_image_parts`), `meta["images_unsupported"] == {MODEL: [digest]}`, and the written `input.md` carrying `image_unsupported_line(MODEL)` with `plan.md` written. It passed first-run (1 passed) because Core and Adapter were already implemented; a non-wired graph would have let the candidate escape and error the turn, so this proves the two boundaries are connected as one end-to-end path. Full suite at this deliverable: 3442 passed, 5 skipped.

**Migration (as built):** The image-rejection record now survives a turn boundary and is cleared on resume. `_persist_next_meta` (session_service line 660) already copies `images_unsupported` verbatim under its carry-forward whitelist, so the `(model → digests)` dict a turn records reaches the next turn with no session-service change — confirmed, not assumed. The resume-clear landed in `_sync_and_display_session_meta` rather than `SessionLifecycleManager`: the lifecycle manager never loads or saves session meta (it only reads `turn_meta`/`meta` for `awaiting_reply`, `agent_name`, and `turn_cost`), and the sole resume-time load/mutate/save is that helper, called only from `handle_resume_session`. The clear pops `images_unsupported` when present and flips the existing `changed` flag, so a present record saves the clear to the latest turn's `meta.yaml` while a record-absent resume still saves nothing (preserving `test_resume_without_overrides_preserves_meta`). The extended `test_session_cli_handlers_resume_meta.py::test_resume_clears_the_image_rejection_record` drives the real handler: Red failed at `save_meta` called 0 times (the record survived resume), Green passed 5/5 after the pop, asserting the saved meta drops the record while retaining `cumulative_cost`. Both component docs were rewritten for the empirical mechanism: `litellm_adapter.md` replaces the prose-hint `image_rejection_translated` invariant with `image_rejection_candidate`, names `ImageRejectionCandidateError` in the data contract and the `get_completion` exceptions, and notes the translated hydration re-issue; `planning_service.md` restates `image_degradation` for the per-digest strip-and-confirm, the `(model → digests)` record, and the resume clearing, adds the candidate to its data contract, and rewrites the `generate_plan` postconditions. Full suite at this deliverable: 3443 passed, 5 skipped.

**Cleanup (as built):** Both superseded seams were deleted in one atomic prune. `ImageInputUnsupportedError` is gone from `core/domain/models/exceptions.py`, leaving `ImageRejectionCandidateError` as the only image signal. In `litellm_adapter.py`, the `_IMAGE_REJECTION_MESSAGE_HINTS` table, its `_is_image_support_rejection` predicate, and the image branch in `_raise_specific_completion_errors` are removed; that helper now carries only the auth translation, and its signature narrowed to `(error)` across its two call sites — the retry loop and the hydration re-issue. In `planning_service.py`, the legacy `except ImageInputUnsupportedError` block and its docstring sentence are removed, so the candidate strip-and-confirm path is the sole degradation route. The degradation test dropped its `ImageInputUnsupportedError` import and the redundant legacy rejection case, folding that case's unique written-`input.md` assertion (`image_unsupported_line` present, the reference line absent) into the candidate test so coverage is preserved rather than lost. `fake_llm_client.enqueue_error`'s docstring and both `llm_client.md` / `planning_service.md` now describe the candidate mechanism. The scoped stale-reference grep confirmed the only surviving `ImageInputUnsupportedError` mentions are historical slice records (`image-inspection.md`, this slice's own history), which are the permanent archive. Focused run 11 passed; full suite 3442 passed, 5 skipped — the 3443 Migration baseline minus the one deleted legacy test.

## Verification

1. **No crash on a routing rejection:**
   Run `teddy start --model openrouter/deepseek/deepseek-chat-v3.1 -c assets/banner.png` and ask a question about the image.
   Confirm the turn completes as text with an `--- IMAGE NOT SHOWN: model '…' cannot inspect images ---` line and that no `litellm.NotFoundError` reaches the terminal.
2. **Recorded per image:**
   Run a second turn that reads a different image in the same session.
   Confirm the request carries that image (the model is retried for a new digest) and, on a vision-capable model, the image is inspected.
3. **Same session-scoped image is not re-probed:**
   Repeat the first turn's `-c assets/banner.png` without changing the image.
   Confirm no confirmation request is issued on the second turn.
4. **Resume re-evaluates:**
   Resume the session and send the same image.
   Confirm the record was cleared and the image is attempted once.
5. **Text-only failure stays translated:**
   Trigger a failure on a request with no image.
   Confirm it surfaces as a translated task-level error, not a raw library type.
