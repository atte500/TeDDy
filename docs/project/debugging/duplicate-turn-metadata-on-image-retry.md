# Bug: Turn Telemetry Rendered Twice When an Image Is Rejected
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms

A single turn whose context carries an image prints the Model / Context / Session Cost block twice:

> [01] heylo
> • Model: openrouter/deepseek/deepseek-chat-v3.1
> • Context: 14.2k / 163.8k tokens
> • Session Cost: $0.0000
>
> • Model: openrouter/deepseek/deepseek-chat-v3.1
> • Context: 13.9k / 163.8k tokens
> • Session Cost: $0.0000

Expected: one block per turn. The two blocks differ only in the context count, because the first request carried the image and the served request did not. Both report `$0.0000` because both are rendered before any completion is billed.

Minimal reproduction:
1. `teddy start --model openrouter/deepseek/deepseek-chat-v3.1 -c assets/banner.png`
2. Send any message. The configured model permanently rejects image input for a reason that is not authentication.
3. Observe the block printed twice for turn `01`.

## Context & Scope
### Regressing Delta
`dedc138f feat(image-inspection): degrade image turns when the model rejects images`.

That commit added `PlanningService._run_generation_with_image_fallback` (`src/teddy_executor/core/services/planning_service.py:446-522`). Its degraded retry at line 503 calls `_run_interruptible_generation` a second time, which re-enters `_run_planning_phase` (line 201) and therefore re-executes its only telemetry render at line 232.

### Environmental Triggers
- A provider or model that permanently rejects an image content part for a non-auth reason, so `LiteLLMAdapter._raise_image_rejection_candidate_if_applicable` (`src/teddy_executor/adapters/outbound/litellm_adapter.py:380-405`) raises `ImageRejectionCandidateError`.
- At least one image attachment in the turn context: a local `-c` image or a URL image fetched during assembly.
- No terminal requirement: `display_message` is a durable write, so the duplication appears in a non-TTY run and in `history.log` as well.

### Ruled Out
- Two renders inside one planning attempt: `_display_telemetry` has exactly one production call site (`planning_service.py:232`).
- A double `generate_plan` invocation per turn: `SessionPlanner.trigger_new_plan` (`session_planner.py:40`) and `SessionReplanner` (`session_replanner.py:52`) are alternative entry points, not sequential calls for one turn.
- The empty-response retry loop: `_perform_generation_with_retry` (`planning_service.py:281-339`) reuses the same messages and never renders telemetry, so it cannot produce a second block.
- The pre-recorded degradation path (`recorded and context.attachments`, lines 473-477): it degrades before the first request is built, so it yields one block and cannot explain the report.

## Diagnostic Analysis
### Causal Model
Verified observations:
1. `planning_service.py:232` is the only production invocation of `_display_telemetry`, and it sits inside `_run_planning_phase` (lines 201-243).
2. `_run_planning_phase` is entered only through `_run_interruptible_generation` (lines 245-279), which wraps it in `run_interruptible` (`src/teddy_executor/core/utils/interruptible_call.py:31`, a daemon thread plus a future poll).
3. `_run_generation_with_image_fallback` invokes `_run_interruptible_generation` twice for one turn: line 484 for the first attempt with the full context, and line 503 after `_degrade_image_context` replaced the refused reference lines and dropped those attachments.
4. `_degrade_image_context` (lines 557-580) rewrites each refused `image_reference_line` into `image_unsupported_line(model)` and removes the attachment, so the retry's messages carry no `image_url` part.
5. The retry branch is entered only for an `ImageRejectionCandidateError`, which the adapter raises only when the request carried an image part and failed permanently for a non-auth reason.
6. `_display_telemetry` runs before the completion (`_check_context_budget`, then `_perform_generation_with_retry`), so both renders report the inherited session cost — `$0.0000` on a fresh session — which is why only the context count differs between the two blocks.
7. The token count rendered is `get_token_count(messages)` corrected by `correct_image_token_total(token_count, model, attachments)`, so a request with the image and a request without it necessarily report different counts.

### Discrepancies
- [x] One turn prints the telemetry block twice. (Resolved: the degraded retry re-enters the planning phase that owns the single render call.)
- [x] The two blocks report different context counts. (Resolved: the retry's context has the refused attachment removed by `_degrade_image_context`.)
- [x] Both blocks report the same session cost. (Resolved: both renders precede any completion, so neither includes turn cost.)
- [x] The empty-response retry loop is not the source of the second block. (Resolved: it never renders telemetry.)
- [x] The duplication had not been observed in a minimal reproduction. (Resolved: the three-arm MRE observes one block for the accepting turn and two for the rejecting turn, through both the private fallback and the public `generate_plan`.)
- [x] The fix must not suppress the accepting turn's announcement. (Resolved: the control arm still reports exactly one block after the fix, so the suppression is scoped to the retry.)

### Investigation History
1. Grepped `Session Cost` and `Context:` across `src`; observed a single production renderer at `planning_service.py:582-629` plus a reviewer-side detail pane. Conclusion: the terminal block has exactly one writer.
2. Grepped `image` across `src`; observed image rejection surfaced by `LiteLLMAdapter` as `ImageRejectionCandidateError` and consumed in `PlanningService`. Conclusion: degradation is a core-service concern, not a CLI concern.
3. Read the renderer and its neighbourhood; observed `_display_telemetry` reads `meta["actual_model"]`/`meta["model"]`/effective model, `token_count`, and the resolved session cost. Conclusion: the block is a pure projection of the request about to be sent.
4. Read `session_cli_handlers.py:1480-1640`; observed `images_unsupported` is only cleared on resume, never during a turn. Conclusion: the CLI cannot produce a second block.
5. Read `planning_service.py:400-560`; observed `_run_generation_with_image_fallback` degrading and retrying once, and no telemetry call inside it. Conclusion: the retry renders nothing directly.
6. Grepped `_display_telemetry`; observed exactly one call site (line 232) and the retry spanning lines 484 and 503. Conclusion: the second block must come from the retry re-entering the phase.
7. Read `generate_plan` and the retry loop; observed telemetry precedes `_perform_generation_with_retry`, whose inner loop reuses one message list. Conclusion: differing counts can only come from two different payloads, i.e. two phase entries.
8. Grepped `generate_plan` callers; observed `SessionPlanner` and `SessionReplanner` as disjoint entry points. Conclusion: a single turn enters planning once at the top level.
9. Read `PlanningPorts`, `ProjectContext`, and the existing degradation test; observed the exact port bundle, attachment fields, and that a fake LLM raising on its first completion drives the retry. Conclusion: a spike can assemble the real service with inline fakes.
10. Read `run_interruptible`; observed a daemon thread with a future poll and no terminal or listener dependency. Conclusion: the private fallback unit is directly callable from a plain script.
11. Built `spikes/debug/duplicate-turn-metadata-on-image-retry/mre.py` with a control, a retry, and a public arm over the real service; observed `control=1`, `retry=2`, `public=2` blocks (14.3k then 13.9k context, identical pre-response cost). Conclusion: the duplication is reproducible deterministically and is produced solely by the rejection fallback.
12. Generated a sandbox replica of `planning_service.py` by an assertion-checked transformation and ran the MRE against it with `MRE_EXPECT_BLOCKS=1`; observed `control=1`, `retry=1`, `public=1`. Conclusion: a `display_telemetry` flag set to `False` on the degraded retry removes exactly the redundant block, leaving the accepting path untouched.
13. Applied the same six edits to production and re-ran the MRE without the replica toggle; observed one block per arm, and `pytest tests/suites/unit/core/services` reported 1146 passed. Conclusion: the proven fix behaves identically on production code and is inert for existing callers.
14. Added `test_an_image_rejected_turn_renders_telemetry_once`, which asserts two completions but one `Model:` message; observed the file green and `make test` reporting 3560 passed, 5 skipped. Conclusion: the regression is permanently pinned and the direct-resolution qualification is met.

## Solution
### Root Cause
The image-rejection fallback treats the degraded retry as a fresh planning attempt. `_run_generation_with_image_fallback` calls `_run_interruptible_generation` twice for one turn, and each call re-enters `_run_planning_phase`, whose sole `_display_telemetry` invocation prints the Model / Context / Session Cost block. The user therefore sees two blocks for one turn, with the context count dropping because the retry no longer carries the refused image.

Fix: announce the turn only on the first attempt. `_run_planning_phase` and `_run_interruptible_generation` each gained a keyword-only `display_telemetry: bool = True`, the sole `_display_telemetry` call is gated by it, and the degraded retry passes `display_telemetry=False`. Every other caller keeps the default, so the accepting path is unchanged.

Verification state: directly resolved in production code, after being proven in the sandbox replica. The MRE reports one block per arm against production, and `make test` reports 3560 passed, 5 skipped.

Consequence to be aware of: a degraded turn announces itself once with the context count of the attempt that carried the image, while `meta.yaml` records the smaller served count. This is deliberate — the user is told about the request they waited on, not about a request they never saw.

### Affected Components
- `src/teddy_executor/core/services/planning_service.py`: added the `display_telemetry` keyword to `_run_planning_phase` and `_run_interruptible_generation`, gated the single `_display_telemetry` call, forwarded the flag through the worker lambda, passed `False` from the degraded retry, and documented the announce-once invariant in the fallback docstring.
- `tests/suites/unit/core/services/test_planning_image_degradation.py`: added `test_an_image_rejected_turn_renders_telemetry_once`.
- Upstream callers: none outside `PlanningService`. The private methods are reached only from `generate_plan` through `_run_generation_with_image_fallback` and from `_run_interruptible_generation` itself, so the defaulted keyword breaks no external contract and orphans no parameter.
