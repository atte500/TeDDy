# Slice: Remote URL Image Read
- **Status:** Planned
- **Milestone:** None (ad-hoc)
- **Depends On:** [robust-image-rejection](/docs/project/slices/adhoc/robust-image-rejection.md)
- **Specs:** [Plan Format](/docs/project/specs/plan-format.md), [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** None
- **Component Docs:** [WebContentService](/docs/architecture/core/services/web_content_service.md), [ContextService](/docs/architecture/core/services/context_service.md), [PlanningService](/docs/architecture/core/services/planning_service.md), [WebScraperAdapter](/docs/architecture/adapters/outbound/web_scraper_adapter.md), [WebContentCacheAdapter](/docs/architecture/adapters/outbound/web_content_cache_adapter.md), [YamlConfigAdapter](/docs/architecture/adapters/outbound/yaml_config_adapter.md)
- **Scope Slug:** `url-image-read`

## Goal

Let `READ <url>` fetch an image, recognize it by magic bytes, cache its bytes and media type, and render it in the next turn exactly like a local image — reusing the shipped local image stack (reference line, attachment, digest identity, degradation). Expose `read.image_detail` as the one quality knob, with no byte-size cap: an oversized remote image is fetched and read, at the user's explicit choice.

## Context

- **Current web path is text-only:** `READ <url>` routes to `_create_web_read_action` → `WebContentService.fetch_one/fetch_many` → `WebScraper.get_content`, which runs trafilatura Markdown extraction over the response. An image has no extractable text, so the entry becomes `--- FETCH FAILED: the page yielded no extractable text ---`. The cache record `CachedWebContent` holds exactly one of `_body` or `_failure_reason`, both `str`.
- **The user's URL hides its format:** its path is `/iu/`, with `.jpg` in the query string, so no suffix rule can recognize image-ness; the authority must be magic-byte sniffing of the fetched bytes, mirroring `sniff_media_type`.
- **The local stack already exists:** `is_image_source`, `sniff_media_type`, `build_image_attachment`, `image_reference_line`, `is_animated_gif` live in `core/utils/images.py`; `ImageAttachment` carries path, media type, width, height, byte size, and `sha256:` digest; `ContextService._format_file_section` already renders a resource body and collects its attachment in one pass.
- **Cache mechanics:** `.web_cache.json` is one per-session JSON document, written atomically (parse → merge → temp → replace). The record asserts exactly one outcome; there is no discriminator for an image body, so a renderer could not tell an image from text without sniffing every body.
- **Blank-body healing collides with a body-less image record:** `WebContentService._serves_no_content` returns `not record.is_failure and not record.body.strip()`, deliberately re-fetching a blank text body, while `CachedWebContent.body` asserts `_body is not None`. An image outcome that leaves `_body=None` would therefore raise `AssertionError` on every context assembly, so `body` and `_serves_no_content` must branch on the outcome type.
- **Retained URLs cost tokens, never requests:** a READ's URL enters Turn context and is re-sent on every turn it survives until `SessionPruningService` prunes it (validation failures, the retention batch, then the global budget via `auto_pruning.turn_context_threshold`). Context assembly calls `fetch_many` on every turn, but the service serves cached entries and fetches misses only ("never allocates more workers than it has misses"), so a retained URL renders from cache with no network.
- **Reader seam:** `PlanningService._build_content` fetches attachment bytes via `IFileSystemManager.read_file_bytes(attachment.path)`. A URL attachment cannot resolve there, so the reader must consult the web cache.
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

- [ ] [Technical] Widening the fetch contract: `IWebScraper`/`WebContentService` returns `str` and is consumed by a READ, context assembly, and the reviewer preview. Design Sensitivity: if the result widens to text-or-image, all three consumers change together; if a parallel method is added, fetch logic is duplicated and the single-cache invariant must be re-established. Resolve via prototype.
- [ ] [Technical] Raw-bytes availability for sniffing: magic-byte detection must run on the fetched bytes before trafilatura extraction. Design Sensitivity: if the raw response is in hand pre-extraction, the sniff is a clean early branch; if fetching and extraction are fused, the adapter must be restructured. Resolve via prototype.
- [ ] [Harness] HTTP image double: whether the suite can deterministically serve an image response (bytes plus content type) without network. Design Sensitivity: if a double exists, reuse it; if not, add a fixture/driver before the Core work. Resolve via a test-runner probe.
- [ ] [Technical] Reviewer URL preview: whether the preview fetches through the same service and renders a text body only. Design Sensitivity: if it shares the service, migrate it to the widened result; if it is separate, exclude it explicitly in this slice.

## Impact

1. `[EXTEND]` `IWebScraper` result — widen the fetch outcome from `str` to a text-or-image value the service and consumers can distinguish.
2. `[EXTEND]` `CachedWebContent` — add an explicit image outcome (media type, payload, digest, dimensions) beside `of_body`/`of_failure`, and branch `body` and `WebContentService._serves_no_content` on the outcome type so a body-less image record never trips the blank-body assertion or the healing re-fetch.
3. `[MIGRATE]` `WebContentService` — serve an image fetch through the cache and hand the image outcome to callers.
4. `[MIGRATE]` `WebContentCacheAdapter` — encode/decode the image outcome within the existing atomic write.
5. `[MIGRATE]` `ContextService` — render a URL image's reference line and collect its attachment in the same per-resource pass as a local image, and source its token figure from the image counter.
6. `[MIGRATE]` `PlanningService._build_content` — read a URL attachment's bytes from the cache rather than `read_file_bytes`, place the fetched image after its label, and inject `detail` inside the `image_url` object from `read.image_detail`.
7. `[EXTEND]` `ReadConfig` and `_FieldSpec` — add `image_detail: str = ""` and an additive `choices` field so a closed value set can be declared.
8. `[MIGRATE]` `WebScraperAdapter` — sniff the fetched bytes before extraction and return an image outcome when the response is an image.
9. `[MIGRATE]` Reviewer URL preview — consume the widened result, or record an explicit exclusion.
10. `[MIGRATE]` `plan-format.md`, `context-payload-format.md`, `config_service.md`, `web_scraper_adapter.md`, `web_content_cache_adapter.md` — remote-image READ, the cache outcome, the `read.image_detail` key with its values and byte-free default, and the procurement note.

## Deliverables

- [ ] **Interface** - Widen the fetch result, extend `CachedWebContent` with an image outcome, and add `ReadConfig.image_detail` plus `_FieldSpec.choices`.
- [ ] **Harness** - Add or reuse an HTTP image double that returns deterministic image bytes and a media type without network.
- [ ] **Wiring** - Drive an acceptance run whose plan reads an image URL, proving the next turn's request carries a label and an image part in order and the report states the image was inspected.
- [ ] **Core** - Render a URL image body in `ContextService`, collect its attachment, and read URL attachment bytes from the cache in `_build_content`; inject `detail` when configured.
- [ ] **Adapter** - Sniff the fetched bytes before extraction in `WebScraperAdapter`, encode/decode the image outcome in `WebContentCacheAdapter`, and migrate or exclude the reviewer preview.
- [ ] **Migration** - Update the plan format, payload format, config inventory, and the two adapter component docs.
- [ ] **Cleanup** - Remove any text-only assumption from the web port docstring and confirm no consumer assumes a `str` result.

## Implementation Notes

Not started. Blocked on the `[Technical]` and `[Harness]` Key Unknowns until the Prototyper resolves them. Depends on `robust-image-rejection` landing first, because a remote image read through a routing provider traverses exactly the crash path that slice fixes.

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
