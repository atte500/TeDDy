# Slice: Image Inspection Through READ
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Plan Format](/docs/project/specs/plan-format.md), [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** [image-inspection](/spikes/prototypes/image-inspection/)
- **Component Docs:** [ILlmClient](/docs/architecture/core/ports/outbound/llm_client.md), [ContextService](/docs/architecture/core/services/context_service.md), [LocalFileSystemAdapter](/docs/architecture/adapters/outbound/local_file_system_adapter.md), [PlanningService](/docs/architecture/core/services/planning_service.md)
- **Scope Slug:** `image-inspection`

## Goal

Let an agent inspect a local image through the READ action it already uses. The payload names the file with its media type, dimensions, size, and digest, and the request carries the bytes as an image part placed immediately after a label naming that same file, so what the model sees is unambiguous. Where the configured model cannot accept images, the turn says so in the payload and continues without them instead of failing.

The action's own output is that same reference line, so the execution report states which image was inspected without carrying any image bytes, and the auto-added context entry for the next turn renders in the identical form.

## Context

- `ActionFactory._create_read_action` already routes by target kind: `http` to a URL fetch wrapper, `is_pdf_source(resource)` to `_create_pdf_read_action`, a `lines` parameter to a lines-aware reader, and everything else to the standard `read_file` handler. An image is a fourth sibling branch rather than a new action type, so nothing registers in the `ActionType` enum, the parser dispatch map, the factory maps, the validator registry, or the report template.
- `ContextService._format_file_section` renders each resource as a `---` rule, an `### [path](/path)` header, and then exactly one body: a fenced copy of the content, `--- FILE NOT FOUND ---`, or `--- FETCH FAILED: <reason> ---`. The image reference is a fourth body inside that same loop, which is why the payload order and the attachment order can be produced in one pass and cannot disagree.
- `PlanningService.generate_plan` assembles `messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": full_context}]`, so the whole payload is one string. That is the only seam where a content list can replace it.
- `LiteLLMAdapter.get_completion(messages, ...)` forwards `messages` to `litellm.completion` verbatim, with no content-shape inspection, so widening the port type is the entire transport change.
- `ProjectContext` carries `header`, `content`, `scoped_paths`, `git_status`, `items`, `agent_name`, `system_prompt_tokens`, `content_tokens`, `total_window`, `session_root`, `model_name`, and `session_cost`. There is no field for attachments, so hydration needs one rather than re-deriving records by parsing rendered text.
- `_check_context_budget(token_count, model)` compares a number computed from `get_token_count(messages=messages)` against the model window. Image parts are therefore already counted once attached: text alone measures 8 tokens, one image part 93, two 178, three 263, and five 433, roughly 85 each regardless of resolution. No reserve, knob, or accounting code is needed.
- `litellm.utils.token_counter` performs no network call and exposes no remote pricing surface, so a provider-side image count cannot be cached; the only place a provider states what an image cost is the response to the generation itself, which is what the recorded ledger already reads through `get_token_usage`.
- `read_raw_file` decodes `utf-8`, while `read_file_bytes` already exists on both `IFileSystemManager` and `LocalFileSystemAdapter`, so binary reads need routing rather than new capability. A binary on a text path currently raises `UnicodeDecodeError`, a `ValueError` subclass and not a `TeddyError`.
- Auto-pruning keys on `item.scope`, a turn id extracted from the path, and the item's token count, with no suffix predicate anywhere. Reviewer rows are generic over `ContextItem`, and manifest expansion branches on URL, manifest, directory, or verbatim file with no content filter, so `-c` and `.context` already accept an image path today and only the reader rejects it.
- `tests/harness/setup/pdf_fixture.py` builds PDFs in code from `build_minimal_pdf` and `build_encrypted_pdf`, so the harness already prefers a constructed non-text fixture over a committed binary and needs the same for a PNG. The PNG builder is proven: `build_minimal_png` (prototype) yields a valid 73-byte 4x3 PNG from signature + IHDR + IDAT + IEND chunks with hand-computed CRCs, exactly mirroring the PDF builder's approach.
- `FakeLlmClient.completion_calls` records the exact `messages` list handed to it, so a content-part assertion operates directly on that value with no new observer class beside `ReportParser`. The label naming the image is itself a `text` part, so the helper compares ordered part content — prefix text, label text, image part — rather than part types alone.
- The measured content-part vocabulary in `litellm.utils.token_counter` is `text`, `image_url`, `tool_use`, `tool_result`, and `thinking`. `video_url` and a provider-native `file` part each raise `ValueError`, so either would crash the budget guard before a request was sent.
- `litellm.supports_vision` is a registry lookup that reports `True` for `gpt-4o`, `gpt-4o-mini`, and `claude-sonnet-4-5`, but also `False` for `gemini/gemini-1.5-pro` and `False` for `ollama/llava`, both of which accept images. A pre-flight gate built on it would block a flagship model and every local vision model, so the provider's own rejection is the accurate authority and the degraded path is what makes relying on it safe.
- Provider WebP acceptance confirmed from primary docs: OpenAI lists `PNG (.png), JPEG (.jpeg or .jpg), WEBP (.webp), and non-animated GIF (.gif)`; Anthropic states `Claude supports JPEG, PNG, GIF, and WebP images (image/jpeg, image/png, image/gif, image/webp)` and `Animations are unsupported, and only the first frame is used`; Google lists `PNG, JPEG, WEBP, HEIC, HEIF`. litellm's own supported set in `litellm_core_utils/prompt_templates/image_handling.py` is `['image/jpeg', 'image/png', 'image/gif', 'image/webp']` and `token_counter` charges a WebP data URL and a PNG data URL identically (93 tokens each), confirming the library imposes no media-type gate. The OpenAI and Anthropic guide bodies render client-side and return empty to a plain GET; `spikes/prototypes/image-inspection/fetch_provider_docs.py` reaches them over HTTP with a browser User-Agent and extracts text with trafilatura, so these quotes are reproducible.
- Images stay Turn-scoped, because a selected session-scoped resource is re-sent and re-billed on every turn.
- Out of scope, with the reason each was refused rather than overlooked. Screenshotting a URL or a running application is project tooling, because only the process that renders can know a frame is ready and the harness can observe that an action finished but never that a frame exists; a project exposes one generic dev-only capture facility and the agent drives it and reads the artifact. Born-digital PDF rasterization needs a rasterizer or imaging library, none of which is installed. PDF embedded-image extraction needs a configured cap, a session artifact directory, digest deduplication, a raster-only filter for formats no vision API accepts, a display filter for invisible watermark layers, and an image-bearing harness fixture the repository does not have, while `pypdf`'s `ImageFile.image` returns `None` without Pillow and its `name` is the PDF object name rather than a filename; a reader who needs a page's pixels renders that page and reads the resulting PNG. Video and provider-native file parts are unmeasurable by the local counter, so supporting them needs their own counting rule and transport contract.
- The vision artefact is needed before any prompt may mention it, because `MRP.md` is injected into every agent's system prompt and a documented capability ahead of its implementation is a worse defect than an undocumented one. The `MRP.md` vision rule names `Allow Missing`, which belongs to [allow-missing](/docs/project/slices/adhoc/allow-missing.md), so both slices edit that one file: they can proceed in parallel in principle but would collide on it, so either dispatch them in sequence or let the second merge the other's MRP edits.

## Scenarios

> As an agent, I want to look at a screenshot the project produced so that I can answer a question about what is actually rendered.

```gherkin
Given a project has produced artifacts/shop-open.png
When I run a plan containing a READ of that path
Then the report states that the image was inspected
And the next turn's contents section names the file with its media type, dimensions, size, and digest
And the request that produced that turn carried the image directly after a label naming the same path
```

> As an operator, I want a model without vision to degrade the turn rather than end the session.

```gherkin
Given the configured model does not accept images
When a plan reads an image
Then the provider rejection is recorded once for the session
And that file's contents entry states that the model cannot inspect images
And the turn completes with the remaining resources
And later turns render the degraded entry without retrying the image
```

## Edge Cases

- **Oversized image**: If a screenshot is 4K, then the reference records its true dimensions and the guard charges the flat per-image figure, because the counter ignores resolution; the provider decides and the recorded cost comes from its own usage report.
- **Missing image file**: If the file named in the payload has since been deleted, then the entry renders an image-not-found marker shaped like the existing `--- FILE NOT FOUND ---`, because a vanished artifact must be as diagnosable as a missing text file.
- **Animated GIF**: If a `.gif` carries more than one frame, then execution rejects it with a message asking for a still frame, because a vision model silently takes frame one and the agent would believe it observed an animation.
- **Unsupported format**: If the target is `.bmp`, `.tiff`, `.heic`, or `.avif`, then validation rejects it naming the accepted set, because the file name alone decides the format and failing early is cheaper than failing at the provider.
- **SVG target**: If the target is `.svg`, then it stays on the text path and renders as markup, because SVG is XML text and its markup is more informative than a rasterized box.
- **Binary that is not an image**: If an archive or an executable reaches the text renderer, then the failure is a `TeddyError` naming the path, because a `UnicodeDecodeError` escaping to the caller breaks the failure-transparency law.
- **Identical bytes at two paths**: If a deck yields the same logo on forty pages, then one attachment serves them all, because the digest rather than the path is the identity.
- **Multiple images in one turn**: If a turn carries five images, then the guard charges roughly eighty-five tokens each, because the counter accumulates per `image_url` part.
- **Image retained across turns**: If an image ends up in session scope, then it is re-sent and re-billed every turn until the retention ceiling evicts it, because a selected session resource is part of every payload.
- **Model changed after degradation**: If the session already degraded and the model is switched to one that accepts images, then the recorded fact is re-evaluated rather than sticky, because the reason names the model and a different model is a different answer.
- **Mislabelled extension**: If a `.png` file actually holds JPEG bytes, then the media type comes from the sniffed magic bytes rather than the extension, because the provider validates the bytes and not the name.

## Key Unknowns

- [x] [Technical] Which providers accept WebP in practice: The declared set follows the union of OpenAI, Google, and Anthropic documentation, but litellm passes the part through untouched, so acceptance is provider behaviour rather than library validation. Design Sensitivity: if a provider in scope rejects WebP, the declared set narrows to PNG and JPEG and both the validation message and the spec paragraph name the narrower set; if every provider in scope accepts it, the set stands as three formats plus single-frame GIF.
  - **Resolved:** Every provider in scope accepts WebP. OpenAI lists `WEBP (.webp)`, Anthropic lists `image/webp`, and Google lists `WEBP - image/webp`. The declared set therefore stands at **PNG + JPEG + WebP plus single-frame GIF**; no narrowing to PNG+JPEG applies, so the validation message and spec paragraph name the three-format set.
- [x] [Harness] Fixture and double shape for image transport: A deterministic PNG can be built in code by writing the required signature, header, and data chunks, and the existing fake LLM double records the `messages` it was handed, but whether an observer is needed to state the interleaving readably is unproven. Design Sensitivity: if the captured list can be asserted through one harness helper, the observer collapses to that helper; if not, it becomes a first-class inverse adapter beside `ReportParser`, and the slice gains a harness deliverable before the core work.
  - **Resolved:** The captured list is assertable through one helper, so the design sensitivity resolves to "the observer collapses to that helper" and no class beside `ReportParser` is created. The real `FakeLlmClient.completion_calls` records `messages` verbatim; a helper reads the last user content list and compares ordered part content — the prefix text, the label text, and the image part. Because the label is itself a `text` part, the helper must key on position and content, not on part type alone.

## Impact

1. `[EXTEND]` `ILlmClient.get_completion` — allow a content list alongside a string so an image part can travel, while every existing text caller keeps working unchanged.
2. `[NEW]` `ImageAttachment` in `core/domain/models/project_context.py` — the value object carrying path, media type, width, height, byte size, and digest.
3. `[EXTEND]` `ProjectContext` — one `attachments` field so hydration reads structured records instead of re-deriving them from rendered text.
4. `[NEW]` Media sniffing in `core/utils/` — magic-byte detection for the accepted set, so a mislabelled extension cannot smuggle an unsupported format past validation.
5. `[MIGRATE]` `ContextService._format_file_section` — render the image reference body and collect the matching attachment in the same pass, so payload order and attachment order cannot disagree.
6. `[MIGRATE]` `PlanningService.generate_plan` — build the content list from the text prefix plus one label part and one image part per attachment.
7. `[MIGRATE]` `PlanningService` degradation path — recognise the provider rejection, record it on the session, rewrite the affected entries, and retry once without bytes.
8. `[MIGRATE]` `_get_path_to_tokens` — source an image item's figure from the counter call the guard uses instead of from file text.
9. `[EXTEND]` `LiteLLMAdapter` — translate a provider rejection about image support into a `TeddyError` the core can act on, and map a binary-on-text-path failure away from `UnicodeDecodeError`.
10. `[MIGRATE]` `plan-format.md` — an image paragraph beside the existing PDF paragraph, and the rasterization exclusion under Deliberate Exclusions.
11. `[MIGRATE]` `context-payload-format.md` — the image resource clause beside the PDF resource clause, including the not-found marker and the flat-count caveat.
12. `[MIGRATE]` `MRP.md` — the READ sentence modelled on its PDF sentence, and the general vision rule that visual evidence is produced first and then read, naming `Allow Missing` for an artifact that may not exist yet.
13. `[MIGRATE]` `developer.md`, `debugger.md`, `prototyper.md` — the gated self-verification step, the autonomous visual branch, and the rendered-appearance case, each written in the compact register its surrounding sections use.
14. `[MIGRATE]` `docs/templates/vertical-slice.md` — one line on `## Verification` stating that the implementing agent runs those steps where the environment permits.

## Deliverables

- [x] **Interface** - Widen `ILlmClient.get_completion` to accept a content list, add `ImageAttachment`, and add `ProjectContext.attachments`, keeping every existing text caller green.
- [x] **Harness** - Add a deterministic PNG builder (mirroring `build_minimal_pdf`'s chunk/CRC construction) and a content-part assertion helper over `FakeLlmClient.completion_calls`, so a test states the interleaved shape (prefix text, label text, image part) by ordered content rather than part types alone, without reading raw base64.
- [x] **Wiring** - Drive an acceptance run whose plan reads a `.png`, proving the captured request carries the text prefix, then a label part, then an image part in that order.
- [x] **Core** - Render the image reference body, collect attachments in render order, hydrate them at the generation seam, and source the per-item token figure from the counter.
- [ ] **Core** - Implement degradation: recognise the rejection, record it on the session, rewrite the affected entries, and retry once without bytes.
- [ ] **Adapter** - Route image targets through `read_file_bytes`, sniff the media type from magic bytes, detect an animated GIF, return the reference line as the action's output, and map a binary-on-text-path failure to a `TeddyError`.
- [ ] **Migration** - Amend `plan-format.md`, `context-payload-format.md`, and `MRP.md` beside their existing PDF statements, then write the gated prompt and template edits.
- [ ] **Cleanup** - Remove the superseded text-only assumption from the port docstring, run the stale-reference search, and record the as-built component pages.

## Implementation Notes

The Prototyper resolved both Key Unknowns before implementation; the runnable evidence lives in `spikes/prototypes/image-inspection/`.

- **WebP acceptance ([Technical]):** All three providers in scope accept WebP — OpenAI `WEBP (.webp)`, Anthropic `image/webp`, Google `WEBP - image/webp`. litellm imposes no gate: its own set is `['image/jpeg', 'image/png', 'image/gif', 'image/webp']`, and `token_counter` charges WebP and PNG identically. The declared set stays **PNG + JPEG + WebP + single-frame GIF**; no narrowing applies. Anthropic's note that `Animations are unsupported, and only the first frame is used` independently corroborates the animated-GIF edge case: rejecting a multi-frame GIF at execution stops an agent believing it observed an animation.
- **Harness shape ([Harness]):** A deterministic PNG is built in code — `probe_image_transport.py`'s `build_minimal_png` yields a valid 73-byte 4x3 PNG and mirrors `pdf_fixture.py`'s chunk/CRC approach. The real `FakeLlmClient` records `messages` verbatim, so one content-part helper (`assert_content_parts`) proves the interleaving with no first-class observer beside `ReportParser`. Because the label is a `text` part, the helper compares ordered content (prefix, label, image), not part types alone.
- **Reproducibility:** Re-run `uv run python spikes/prototypes/image-inspection/fetch_provider_docs.py` to re-verify the WebP quotes if provider docs change; `uv run python spikes/prototypes/image-inspection/probe_image_transport.py` re-proves the PNG builder and the assertion helper against the real double.

The implementing agent records further decisions, deviations, and discoveries here as the slice proceeds.

- **Interface deliverable (as built):** `ImageAttachment` is a frozen dataclass carrying the path, the sniffed media type, dimensions, byte size, and digest, so identical bytes at two paths can share one identity. `ProjectContext.attachments` is a `field(default_factory=list)`, so every existing `ProjectContext(...)` construction stays valid without supplying it. The port declares `MessageContent = Union[str, List[Dict[str, Any]]]` as the documented shape of a message body, but the live `get_completion`/`get_token_count` annotations widen to `List[Dict[str, Any]]` rather than `List[Dict[str, MessageContent]]`: `dict` is invariant in its value type, so the stricter form would fail mypy at every existing plain-`str`-content call site (the single production caller `PlanningService` plus the test doubles bound to the abstract method). `ImageAttachment` is re-exported from `core/domain/models/__init__.py`. The full suite stayed green after the change (3208 passed, 5 skipped), confirming the extension is additive.
- **Harness deliverable (as built):** `tests/harness/setup/png_fixture.py` builds a valid PNG with `build_minimal_png(width, height)` — signature + IHDR (8-bit truecolour RGB, colour type 2) + zlib-compressed None-filtered scanlines + IEND, every chunk CRC hand-computed, stdlib only. The gate test (`tests/suites/unit/test_png_fixture_harness.py`) decodes via `struct`/`zlib` and asserts declared dimensions, the scanline stride and filter byte, per-chunk CRC correctness, and the IEND terminator, mirroring `test_pdf_fixture_harness.py`'s real-parser validation with a direct module import (no package re-export). `tests/harness/setup/content_parts.py` exposes frozen `TextPart`/`ImagePart` descriptors plus `assert_content_parts(messages, expected)`, which reads the last user content list from `FakeLlmClient.completion_calls` and compares ordered content — exact text for `TextPart`, and the reconstructed `data:` URL from `media_type` + bytes for `ImagePart` — so a swapped prefix/label, a mismatched media type, or a wrong part count fails loudly, satisfying the slice's content-aware-helper requirement. `FakeLlmClient`'s `get_completion`/`get_token_count` message annotations widened to `List[Dict[str, Any]]` for override coherence with the widened port. Full suite stayed green (3218 passed, 5 skipped).
- **Wiring deliverable (as built):** `core/utils/images.py` is the single source of truth for the three renderings, so production and tests cannot drift: `image_reference_line` renders `--- IMAGE: <media type> \u00b7 <width>x<height> \u00b7 <size> \u00b7 <digest> ---`, `image_request_label` places the attachment's path on its own line directly above that reference line, and `to_data_url` base64-encodes the bytes behind the sniffed media type. The path line is not decoration: Verification step 2 requires a label naming the image's *path and digest*, which a bare reference line does not satisfy. The tracer bullet is `tests/suites/acceptance/test_image_attachment_generation_wiring.py`, which resolves `IPlanningUseCase` from the real composition root, supplies `PlanningService` a fixed `ProjectContext(header, content, attachments=[ImageAttachment(...)])` through `mock_context_service`, scripts `mock_fs.read_file_bytes` with `build_minimal_png` bytes, and asserts the recorded `FakeLlmClient.completion_calls` through `assert_content_parts` — `TextPart(f"{header}\n{content}")`, `TextPart(image_request_label(attachment))`, `ImagePart(media_type="image/png", data=png)` — so a swapped prefix/label or a mismatched media type fails loudly. The context is supplied as a fixed DTO on purpose: collecting attachments in render order is the next Core deliverable, so the assertion pins only the interleaving the generation seam owns and stays valid as assembly fills in. In production, `PlanningService._build_user_content` returns the plain `full_context` string whenever `context.attachments` is empty, keeping every existing text caller and its assertions untouched, and otherwise returns `[{text: full_context}]` plus, per attachment, `{text: image_request_label}` immediately followed by `{image_url: to_data_url(...)}`, reading the bytes at that seam via `IFileSystemManager.read_file_bytes`. Three internal `messages` annotations (`_run_planning_phase`, `_run_interruptible_generation`, `_perform_generation_with_retry`) widened to `list[Dict[str, Any]]` for port coherence, and `_build_user_content` is annotated with the port's `MessageContent` alias rather than re-declaring the union. Full suite green (3219 passed, 5 skipped).
- **Core #1 deliverable (as built):** Context assembly treats an accepted-set raster image as a fourth resource body instead of a text file. `get_context` partitions `image_paths` by `is_image_source` out of the UTF-8 `read_files_in_vault` roster, and `_read_image_attachments` reads each via `read_file_bytes`, builds one `ImageAttachment` (sniffed media type, stdlib-parsed dimensions, byte size, `sha256:` digest), and records `None` on `FileNotFoundError` so a vanished artifact keeps an `--- IMAGE NOT FOUND ---` marker. `_format_file_section` renders each image's `image_reference_line` and appends its attachment in the same per-resource pass (returning `(parts, attachments)`), so `_format_content`'s SESSION_RESOURCES-then-RESOURCE_CONTENTS concatenation makes render order and attachment order identical by construction; `ProjectContext.attachments` carries the list. `_get_path_to_tokens` branches: an image charges one flat per-image figure from `get_token_count` over a single `image_url` part (`_count_image_tokens`), never the empty-string text count, while text and PDF items keep `get_text_token_count`. `ImageFormatError(TeddyError)` names sniff/measure failures; both widened seams carry a scoped `# noqa: PLR0913` with the reason stated. The image test initially assumed attachments follow input order, but `resolve_context_entries` returns `sorted(...)`, so the corrected test derives expected order from the rendered `### [path]` headers and asserts attachment order equals render order — a genuine disagreement still fails loudly. Full suite: 3255 passed, 5 skipped; ruff clean.

## Verification

1. **Reference line, not bytes:**
   Run `uv run teddy start -m "read artifacts/example.png and describe what it shows"` in a project holding that file.
   Confirm the next turn's `input.md` carries an `--- IMAGE: image/png · 640x480 · 12 KB · sha256:... ---` line and that no base64 appears anywhere in that file.
2. **Association:**
   Read the harness assertion or the adapter debug log rather than the model's reply.
   Confirm each image part was immediately preceded by a label naming its path and digest.
3. **Degradation:**
   Point `llm.model` at a text-only model and read an image.
   Confirm the session continues, that the entry now states the model does not accept images, and that no later turn retries the image.
4. **Binary safety:**
   Run `teddy context -c archive.zip --only`.
   Confirm the failure names the path and is reported as a task-level error rather than a raw traceback.
5. **Reviewer figure:**
   Open the plan reviewer with an image selected.
   Confirm the Tokens row shows the counter's per-image figure rather than `0.0k`.
