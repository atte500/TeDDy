# Slice: Remote URL Image Read
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** [robust-image-rejection](/docs/project/slices/adhoc/robust-image-rejection.md)
- **Specs:** [Plan Format](/docs/project/specs/plan-format.md), [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** [spikes/prototypes/url-image-read/](/spikes/prototypes/url-image-read/)
- **Component Docs:** [WebContentService](/docs/architecture/core/services/web_content_service.md), [ContextService](/docs/architecture/core/services/context_service.md), [PlanningService](/docs/architecture/core/services/planning_service.md), [WebScraperAdapter](/docs/architecture/adapters/outbound/web_scraper_adapter.md), [WebContentCacheAdapter](/docs/architecture/adapters/outbound/web_content_cache_adapter.md), [YamlConfigAdapter](/docs/architecture/adapters/outbound/yaml_config_adapter.md)
- **Scope Slug:** `url-image-read`

## Goal

Let `READ <url>` fetch an image, recognize it by magic bytes, cache its bytes and media type, and render it in the next turn exactly like a local image — reusing the shipped local image stack (reference line, attachment, digest identity, degradation). Expose `read.image_detail` as the one quality knob, with no byte-size cap: an oversized remote image is fetched and read, at the user's explicit choice.

## Context

- **Current web path is text-only:** `READ <url>` routes to `_create_web_read_action` → `WebContentService.fetch_one/fetch_many` → `WebScraper.get_content`, which runs trafilatura Markdown extraction over the response. An image has no extractable text, so the entry becomes `--- FETCH FAILED: the page yielded no extractable text ---`. The cache record `CachedWebContent` holds exactly one of `_body` or `_failure_reason`, both `str`.
- **The user's URL hides its format:** its path is `/iu/`, with `.jpg` in the query string, so no suffix rule can recognize image-ness; the authority must be magic-byte sniffing of the fetched bytes, mirroring `sniff_media_type`.
- **The local stack already exists:** `is_image_source`, `sniff_media_type`, `build_image_attachment`, `image_reference_line`, `is_animated_gif` live in `core/utils/images.py`; `ImageAttachment` carries path, media type, width, height, byte size, and `sha256:` digest; `ContextService._format_file_section` already renders a resource body and collects its attachment in one pass.
- **Cache mechanics:** `.web_cache.json` is one per-session JSON document, written atomically (parse → merge → temp → replace). The record asserts exactly one outcome; there is no discriminator for an image body, so a renderer could not tell an image from text without sniffing every body.
- **Two `record.body` sites collide with a body-less image record:** `WebContentService._serves_no_content` returns `not record.is_failure and not record.body.strip()` (deliberately re-fetching a blank text body) and `ContextService._project_outcomes` sets `bodies[url] = record.body` for every non-failure record, while `CachedWebContent.body` asserts `_body is not None`. An image outcome that leaves `_body=None` would raise `AssertionError` on every context assembly unless `body`, `_serves_no_content`, and `_project_outcomes` all branch on the outcome type first.
- **Retained URLs cost tokens, never requests:** a READ's URL enters Turn context and is re-sent on every turn it survives until `SessionPruningService` prunes it (validation failures, the retention batch, then the global budget via `auto_pruning.turn_context_threshold`). Context assembly calls `fetch_many` on every turn, but the service serves cached entries and fetches misses only ("never allocates more workers than it has misses"), so a retained URL renders from cache with no network.
- **Reader seam (corrected):** the real method is `PlanningService._build_user_content` (not `_build_content`); it fetches attachment bytes via `IFileSystemManager.read_file_bytes(attachment.path)`. `ProjectContext` carries `ImageAttachment` metadata only, and `PlanningPorts` injects no web/cache dependency (only `context`, `llm`, `fs`, `config`, `prompts`, `ui`, `session_manager`), so a URL attachment has no byte source at request-build time. `ContextService.get_context` already holds the fetched bytes during assembly, so carry them on a new `ProjectContext.attachment_data: Dict[str, bytes]` and have `_build_user_content` read a URL attachment from it, falling back to `read_file_bytes` for local images. Adding a cache port instead would force container wiring and re-hit the cache for bytes already in memory.
- **`detail` seam:** `detail` is not a completion-level parameter. `get_supported_openai_params` lists it in neither `openai` (32 params) nor `deepseek` (33), and `get_optional_params(detail="low")` returns `{'extra_body': {'detail': 'low'}}` — a top-level body field, identical to a bogus key. It must be placed inside the `image_url` object in `_build_content`.
- **`detail` semantics diverge:** for OpenAI an omitted `detail` yields the flat 85-token tier; for DeepSeek `auto` means full resolution (its own docs state `low` downscales to 512², `high`/`original` keep the original). So only `low`/`high`, with unset meaning "omit the key", are portable. `auto`/`original` are excluded.
- **Schema has no closed set:** `_FieldSpec` declares `key/group/target/kind/minimum/maximum`; `editor` and `update.index_url` are the only string fields and neither is constrained. A closed value set needs an additive `choices` field.
- **No raster codec, no compression:** `PIL`/`numpy`/`cv2`/`pyvips` are absent; compression runs only after bytes arrive and buys no tokens, so it cannot serve a fetch guard.
- **Blast radius is three fetch consumers:** a READ on a URL, context assembly, and the plan reviewer's URL preview. All three share the fetch path and must be migrated or explicitly excluded.
- **Out of scope:** a byte-size cap (user decision: none), and any session-scope special-casing (user decision: honor the chosen scope — a `-c <image-url>` is re-sent each turn like any session resource; a normal READ stays Turn-scoped).

## Scenarios

> As an agent, I want to read an image that lives at a URL so that I can answer a question about what it shows.

```gherkin
Given an image URL whose path hides its format
When I run a plan containing a READ of that URL
Then the fetch recognizes an image response by its bytes
And the report states that the image was inspected
And the next turn's contents section names the URL with its media type, dimensions, size, and digest
And the request that produced that turn carried the image directly after a label naming the URL
```

> As an operator, I want a URL that returns a web page to keep behaving as today.

```gherkin
Given a URL that serves an HTML page
When a plan reads it
Then the entry renders the extracted Markdown as it does now
And no image attachment is produced
```

## Edge Cases

- **Image URL with no suffix**: If the format lives in a query string, then magic bytes decide and the entry renders the sniffed media type, because the provider validates bytes, not names.
- **Cached image**: If the URL was read in a prior turn, then the cached bytes render in the next turn without a refetch, because the cache is keyed by URL.
- **Non-vision model**: If the model rejects the image, then the `robust-image-rejection` degradation applies unchanged, because provenance is invisible to the adapter.
- **Animated GIF**: If the response is a multi-frame GIF, then it is rejected asking for a still frame, matching the local path.
- **Unsupported raster behind a URL**: If the bytes sniff to a format no vision API accepts, then a stated marker renders rather than an image part, because a mislabelled URL must not smuggle an unsupported format to the provider.
- **`detail` policy**: If `read.image_detail` is `low` or `high`, then that value is placed inside the `image_url` object; if unset, the key is omitted, preserving current behaviour.
- **Session-scoped image URL**: If `-c <image-url>` is used, then it is re-sent each turn as any session resource, at the user's chosen scope.
- **Cache growth**: If a large image is read, then the untruncated bytes are stored, and the user accepted the larger fetch and cache, because there is no size cap.

## Key Unknowns

All four unknowns are resolved by runnable probes in `spikes/prototypes/url-image-read/` (12 passing tests). The recommended shape is a single widened **cache** outcome threaded through the service, not a widened fetch string.

- [x] [Technical] Widening the fetch contract: resolved as "widen the cache outcome, keep `get_content -> str`". `WebScraper.get_content` and `WebContentService.fetch_one` stay `str` — an image response returns its `image_reference_line` — so the two `str` consumers are untouched: `WebReadAction` (`action_factory.py:131`, whose output becomes the reference line, so the report states the image was inspected) and the reviewer preview (`textual_plan_reviewer_previews.py:161`, `.strip()` then a `.md` write). Only `CachedWebContent`, `fetch_many`, and the cache adapter learn a third outcome. Evidence: `test_cache_and_payload.py::test_reviewer_preview_cannot_consume_a_widened_outcome` shows the preview breaks on a non-`str` outcome.
- [x] [Technical] Raw-bytes availability for sniffing: resolved as "sniffable pre-extraction". `_fetch_with_ua` holds `response.content` and discards it when it returns `_Answered(response.text)`; sniff `response.content` there before decoding/`trafilatura`. Evidence: `test_widened_fetch.py::test_bytes_decide_image_where_the_url_hides_the_format` sniffed a PNG out of `/iu/?file=.jpg` where `is_image_source` returned False; `test_text_response_is_not_an_image` shows a text response fails the sniff and keeps its extraction input.
- [x] [Harness] HTTP image double: resolved as "yes, `responses` serves raw bytes offline". Evidence: `test_http_image_double_probe.py` (2 passed) asserts `.content` byte-equality, a declared `Content-Type`, and that `.text` is a lossy decode; `responses` is already declared (`pyproject.toml`) and used by `test_web_scraper_adapter.py`. `fake_http_response.py` is urllib-only and cannot double `requests.get`.
- [x] [Technical] Reviewer URL preview: resolved as "shares the service and must NOT be widened". Under `get_content -> str` the preview receives the reference line as text and needs no change. Recorded as an explicit exclusion, not a migration. Evidence: `textual_plan_reviewer_previews.py:161` calls `fetch_one` then `.strip()` and writes `.md`.

## Impact

The resolved shape is a single widened **cache** outcome, not a widened fetch string. `WebScraper.get_content` and `WebContentService.fetch_one` stay `str`, so `WebReadAction` and the reviewer preview are untouched; only the cache record and `fetch_many` learn a third outcome.

1. `[EXTEND]` `CachedWebContent` — add the image outcome (media type, raw payload bytes) as a third stated outcome beside `of_body`/`of_failure` (with an `is_image` accessor), and branch `body`, `is_failure`, `_serves_no_content`, and `_project_outcomes` on the outcome type so a body-less image record never trips the blank-body assertion, the healing re-fetch, or `_project_outcomes`'s `record.body` read.
2. `[EXTEND]` `WebScraper` port + `WebScraperAdapter` — add an additive `fetch_outcome(url, **_kwargs) -> CachedWebContent` that sniffs `response.content` before decoding/`trafilatura` inside the fetch path and returns the image outcome when the bytes match a supported signature, else a body outcome (a blank text extraction stays `of_body("")`); `get_content(url) -> str` keeps its signature and delegates (body for text, `image_reference_line` for an image, `""` for blank). The raw bytes exist only inside the fetch today and are discarded on return, so the structured result is the only carrier; a reference-line string cannot reconstruct the payload `of_image` needs.
3. `[MIGRATE]` `WebContentService` — `_resolve_fresh` calls `fetch_outcome` instead of `get_content`, mapping an image outcome through unchanged while a blank text body still becomes a stated failure; branch `_serves_no_content` on the outcome type; `fetch_one` renders an image outcome as its `image_reference_line` so it stays `str` for `WebReadAction` and the reviewer preview.
4. `[MIGRATE]` `WebContentCacheAdapter` — encode/decode the image outcome (base64 payload + media type) inside the existing atomic write; `_decode_record` currently returns `None` for an image shape, which makes `_decode_entries` read the whole cache empty.
5. `[MIGRATE]` `ContextService` — in `_project_outcomes`/assembly, route a URL image outcome into the `image_attachments`/`image_data` maps instead of `file_contents`, build its `ImageAttachment` from the URL and bytes, charge it via `_count_image_tokens`, and let `_format_file_section`'s existing URL branch render its `image_reference_line`.
6. `[EXTEND]` `ProjectContext` — add `attachment_data: Dict[str, bytes]` populated for URL images during assembly, because `PlanningService` has no cache dependency (`PlanningPorts` injects no web/cache port) and `read_file_bytes` cannot resolve a URL. Local images keep re-reading from disk and stay out of this map.
7. `[MIGRATE]` `PlanningService._build_user_content` — source a URL attachment's bytes from `context.attachment_data` rather than `read_file_bytes`, keep the label-before-image order, and inject `detail` inside the `image_url` object from `read.image_detail` (omitted when unset).
8. `[EXTEND]` `ReadConfig` + `_FieldSpec` — add `image_detail: str = ""` and an additive `choices` field so a closed value set (`low|high`, blank = omit) can be declared and validated.
9. `[EXCLUDE]` Reviewer URL preview (`textual_plan_reviewer_previews.py:161`) — no change: under `get_content -> str` it receives the reference line as text. Recorded as an explicit exclusion, not a migration.
10. `[MIGRATE]` `plan-format.md`, `context-payload-format.md`, `config_service.md`, `yaml_config_adapter.md`, `web_scraper_adapter.md`, `web_content_cache_adapter.md`, `web_content_service.md`, `context_service.md`, `planning_service.md` — the remote-image READ, the cache outcome, the `read.image_detail` key with its values and byte-free default, and the removal of any text-only assumption from the web port docstring.

## Deliverables

- [x] **Interface** - Add the `CachedWebContent` image outcome (`of_image` with a media type + payload, plus `is_image` and its accessors), extend `ProjectContext` with `attachment_data: Dict[str, bytes]`, add `ReadConfig.image_detail` and an additive `_FieldSpec.choices`, and add the additive `WebScraper.fetch_outcome(url, **_kwargs) -> CachedWebContent` port method. Implement a contract-satisfying `fetch_outcome` on `WebScraperAdapter` (a delegate returning `of_body(get_content(url))`, raising unchanged) and on `FakeWebScraper` (text → body, scripted image → `of_image`, scripted failure → raise) so both `isinstance(..., WebScraper)` checks stay green; `get_content -> str` and `fetch_one -> str` are unchanged.
- [x] **Harness** - Add a `responses`-driven HTTP image double returning deterministic image bytes and a media type with no network (`fake_http_response.py` is urllib-only and cannot double `requests.get`), plus a harness test pinning `FakeWebScraper.fetch_outcome` image scripting.
- [x] **Wiring** - Drive an acceptance run whose plan reads an image URL, proving the next turn's request carries a label and an image part in order and the report states the image was inspected.
- [x] **Core** - Migrate `WebContentService._resolve_fresh` from `get_content` to `fetch_outcome` (an image outcome passes through unchanged; a blank text body stays a stated failure); in `ContextService`, route a URL image outcome into the attachment/data maps and charge it with `_count_image_tokens`; in `PlanningService._build_user_content`, source a URL attachment's bytes from `context.attachment_data` and inject `detail` inside the `image_url` object when configured. Update the in-memory doubles and existing web/context tests that script `get_content` to script `fetch_outcome`, preserving coverage.
- [ ] **Adapter** - Implement real byte sniffing inside `WebScraperAdapter.fetch_outcome` (sniff `response.content` before extraction; `get_content` delegates — body for text, `image_reference_line` for an image, `""` for blank); encode/decode the image outcome (base64 payload + media type) in `WebContentCacheAdapter`; branch `_serves_no_content` on the outcome type. Reviewer preview is an explicit exclusion (no change).
- [ ] **Migration** - Update the plan format, payload format, config inventory, and the web service/adapter/context/planning component docs.
- [ ] **Cleanup** - Remove any text-only assumption from the web port and web-scraper docstrings, drop any leftover conformance shim, and confirm no consumer of `fetch_many` (or the port) assumes every outcome has a `body`.

## Implementation Notes

De-risked by `spikes/prototypes/url-image-read/` (12 passing tests). All four Key Unknowns are resolved; the exact assertions live in that directory's docstrings.

- **Re-partition (Orientation audit) — an additive byte-carrying seam is required.** The original "keep `get_content -> str`, only widen the cache outcome" cannot work as written: `WebContentService._resolve_fresh` has no image-byte source other than `self._web_scraper.get_content(url) -> str`, and a reference-line string cannot reconstruct the `(media_type, payload)` pair `CachedWebContent.of_image` needs, so `fetch_many` would only ever see an `of_body(reference_line)` and no image would reach the model. The fetch seam is therefore extend → migrate → prune: Interface adds the additive `WebScraper.fetch_outcome(url) -> CachedWebContent` with a contract-satisfying adapter/fake implementation while `get_content` keeps its `str` signature and delegates; Core migrates `_resolve_fresh` onto `fetch_outcome`; the Adapter gives the real `fetch_outcome` its byte sniffing. Adding a method to the runtime_checkable protocol means both the real adapter and `FakeWebScraper` must implement it at the Interface commit, or the `isinstance(..., WebScraper)` harness contracts break. The two `str` consumers (`WebReadAction`, the reviewer preview) still go through `fetch_one`, which renders an image outcome as its reference line, so they stay untouched.
- **Decision — widen the cache outcome, not the fetch string.** `WebScraper.get_content` and `WebContentService.fetch_one` stay `str`; an image response returns its `image_reference_line`. This leaves the two `str` consumers untouched: `WebReadAction` (its action output is the reference line, so the report states the image was inspected) and the reviewer preview (`.strip()` + a `.md` write). Only `CachedWebContent`, `fetch_many`, and the cache adapter learn a third outcome.
- **Sniff source.** `_fetch_with_ua` holds `response.content`; sniff it there before `response.text`/`trafilatura`. `is_image_source` cannot classify a URL like `/iu/?file=.jpg`, so the bytes are the only authority.
- **DTO and adapter must change together.** `CachedWebContent.__post_init__` rejects a third outcome today, and `WebContentCacheAdapter._decode_record` returns `None` for a `{"image": ...}` shape, which makes `_decode_entries` all-or-nothing and reads the whole cache empty. The two `record.body` readers (`_serves_no_content`, `_project_outcomes`) must branch before touching `body`.
- **Byte carriage.** `ProjectContext` carries metadata only and `PlanningPorts` injects no cache, so a URL attachment has no byte source in `_build_user_content`. Carry the URL bytes on `ProjectContext.attachment_data` (populated during `ContextService` assembly, where the bytes are already in hand) rather than adding a cache port; local images keep re-reading from disk.
- **`detail` placement.** `detail` is not a completion-level param (`get_optional_params` maps it to `extra_body`). It belongs inside the `image_url` object, and only `low`/`high` are portable; unset omits the key. The prototype asserts placement; the provider-param evidence is in `spikes/prototypes/image-inspection/`.
- Depends on `robust-image-rejection` landing first, because a remote image read through a routing provider traverses exactly the crash path that slice fixes.
- **Interface landed (deliverable 1), full suite green at 3467 passed / 5 skipped.** `CachedWebContent` now states exactly one of body/failure/image through a `sum(...) == 1` assertion, with `of_image(media_type, payload)` refusing a blank media type or an empty payload and `is_image`/`image_media_type`/`image_payload` refusing on a text record. `ProjectContext.attachment_data: Dict[str, bytes]` defaults to an empty map and is populated only for URL images during assembly. `ReadConfig.image_detail` defaults to `""`, and the new additive `_FieldSpec.choices` closes it to `low|high`.
- **Blank detail is accepted; off-set values are rejected.** A blank `image_detail` reads back as the unset default, while any value outside `low|high` and any non-string value raises `ConfigurationError` naming `read.image_detail`.
- **The port widening keeps both `isinstance` guards green.** Adding `fetch_outcome` to the runtime-checkable `WebScraper` required `WebScraperAdapter.fetch_outcome` (a plain `of_body(get_content(url))` delegate that leaves failures untouched) and `FakeWebScraper.fetch_outcome` (text → body, scripted image → image, scripted failure → raise) in the same change. `get_content -> str` and `fetch_one -> str` are unchanged, so `WebReadAction` and the reviewer preview stay untouched, and a text-only scraper now correctly fails `isinstance(..., WebScraper)`.
- **`FakeWebScraper` gained an `images` mapping** keyed by URL, so a downstream context or planning test can script an image outcome without touching the network.
- **Harness landed (deliverable 2), full suite green at 3470 passed / 5 skipped.** `tests/harness/setup/http_image_double.py` exports `register_image_response(url, payload=None, content_type="image/png")`, which registers a `responses` image endpoint and returns the exact bytes served. Activation stays the caller's (`@responses.activate`), so the helper registers only. `payload` defaults to `build_minimal_png()` and `content_type` is settable independently of the bytes, so a later Adapter test can prove a magic-byte sniff identifies the format when the header lies.
- **No net-new fake pin was needed.** `FakeWebScraper.fetch_outcome`'s image scripting (the `images` mapping) and its pin already landed with the Interface deliverable, so the Harness deliverable added only the `responses`-driven HTTP double.
- **Wiring landed (deliverable 3), full suite green at 3471 passed / 5 skipped.** `tests/suites/acceptance/test_url_image_read_wiring.py` pins the generation seam with a fixed `ProjectContext` carrying `attachments=[url_attachment]` and `attachment_data={URL: png}`; it drives the real `PlanningService` and asserts the last user message is `[TextPart(header\ncontent), TextPart(image_request_label), ImagePart(image/png, png)]` in order. The Red was genuine — `TypeError: a bytes-like object is required, not 'POSIXPathMock'` at `to_data_url`, proving `_build_user_content` had no URL byte source.
- **The Green is one additive branch.** `_build_user_content` reads an attachment's bytes from `context.attachment_data.get(attachment.path)` and falls back to `read_file_bytes` only when the map holds none. `attachment_data` defaults to an empty map, so every local-image caller keeps the identical disk read, and `_degrade_image_context`'s `replace()` carries the map through unchanged.
- **The fetch switch stays in Core.** `_resolve_fresh` is deliberately untouched here: switching it to `fetch_outcome` would collapse text-fetch tests that script `get_content` on a spec-bound `mock_scraper` (`test_context_service.py`, `test_action_factory_web_read_error_handling.py`, `test_read_failure_status.py`) and `_ConcurrencyProbeScraper` (which implements `get_content` only). Image routing through `_project_outcomes`/`fetch_one`, `_count_image_tokens` charging, and `read.image_detail` injection all remain the Core deliverable's.
- **Core landed (deliverable 4), full suite green at 3479 passed / 5 skipped.** Three sub-steps, each driven Red→Green over its own harness double:
  - **Step A — fetch seam.** `WebContentService._resolve_fresh` calls `fetch_outcome` instead of `get_content`; an image outcome passes through unchanged, a blank text body still becomes a stated failure, and `_serves_no_content` branches on `record.is_image` so an image is never re-fetched. `fetch_one` renders an image outcome as its `image_reference_line`, so the two `str` consumers (`WebReadAction`, the reviewer preview) stay untouched. The three `get_content`-scripting sites (`test_context_service.py`, `test_action_factory_web_read_error_handling.py`, `test_read_failure_status.py`) and `_ConcurrencyProbeScraper` migrated to `fetch_outcome`; two cached-image tests were added to `test_web_content_service_images.py`.
  - **Step B — context assembly.** `ContextService._project_outcomes` now returns four maps (body, failure, URL-attachment, URL-bytes), branching on `is_image` before touching `body`; `get_context` merges the URL maps into the same `image_attachments`/`image_data` maps a local image uses, so `_format_file_section`'s URL branch renders the reference line and `_count_image_tokens` charges the item. The URL bytes ride on `ProjectContext.attachment_data`. Pinned by `test_context_url_image_embedding.py`.
  - **Step C — detail knob.** `PlanningService._build_user_content` reads `read.image_detail` past the text-only early return (so a text-only request is byte-identical) and places it inside the `image_url` object only when non-blank; blank omits the key. Pinned by `test_planning_image_detail.py`.
- **The `attachment_data` map is URL-only.** Local images keep re-reading bytes from disk in `_build_user_content`; only a URL image, whose bytes exist solely in the fetch, is carried on the context, which is why `attachment_data` is a distinct map rather than merged into `attachments`.

## Verification

1. **Read a remote image:**
   Run `teddy start -c "<image-url>"` and ask what the image shows.
   Confirm the next turn's `input.md` carries an `--- IMAGE: image/jpeg · … · … · sha256:… ---` line keyed by the URL, with no base64 in the file.
2. **Format from bytes:**
   Use a URL whose path has no image suffix.
   Confirm the media type is derived from the bytes and the model receives the image.
3. **Detail knob:**
   Set `read.image_detail: low` and read an image.
   Confirm the request's `image_url` object carries `detail: low` (inspect the harness assertion, not the model reply), and that unset omits the key.
4. **Degradation preserved:**
   Read a remote image with a model that rejects images.
   Confirm the turn degrades as text and does not crash.
5. **Text URL unchanged:**
   Read an ordinary web page.
   Confirm it still renders extracted Markdown with no attachment.
6. **Retained image URL is re-sent from cache:**
   Read an image URL, then run two further turns in the same session without re-reading it.
   Confirm all three turns carry the image, no additional network fetch occurs after the first, and no `AssertionError` is raised by the blank-body check.
