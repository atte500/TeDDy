# Slice: Provider-Aware Image Token Estimate
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** [image-token-estimate](/spikes/prototypes/image-token-estimate/)
- **Component Docs:** [ContextService](/docs/architecture/core/services/context_service.md), [PlanningService](/docs/architecture/core/services/planning_service.md), [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md)
- **Scope Slug:** `image-token-estimate`

## Goal

Replace the provider-blind flat image estimate with a local, family-aware formula that uses dimensions already parsed, so a large image no longer counts as 92 tokens when the provider bills over a thousand. This is a spend-correctness fix, not cosmetics: the same estimate feeds the over-budget guardrail.

## Context

- **The estimate gates spend:** `tests/suites/acceptance/test_over_budget_guardrail.py:23` sets `mock_llm_client.get_token_count.return_value = 200_000`, and `get_token_count` is called from `context_service.py:503-504` and `planning_service.py:220` — the budget check compares that figure against the model window. A flat 92 for an image the provider bills at up to 1024 lets a large image slip under a ceiling text cannot.
- **The estimate is provider-blind by construction:** `litellm`'s `calculate_img_tokens(data, mode, base_tokens, use_default_image_token_count)` takes **no model parameter** and returns the flat `base_tokens = 85` for `mode in {low, auto}` before any dimension read; with `high` it tiles. The observed 92 is 85 plus ~7 framing, identical across `gpt-4o`, an Anthropic model, and a nonexistent model.
- **Bytes are inert:** a 228× byte spread at identical geometry produced identical counts; a 26 KB and a 12.6 MB image at the same dimensions both report 772.
- **Dimensions are free:** `ImageAttachment` carries width and height, parsed by stdlib header reading, so a resolution-aware estimate needs no dependency.
- **Four families, all primary-sourced:** OpenAI `85 + 170 × ceil(w/512)·ceil(h/512)` after clamping the short side to 768 and the long side to 2000, so the ceiling is 8 tiles = 1445 tokens (verified in litellm source). Anthropic `ceil(resized_w/28) · ceil(resized_h/28)` — one token per 28×28 patch — after an aspect-preserving standard-tier `resized_size(max_edge=1568, max_tokens=1568)` that binary-searches for the largest size whose ceil'd edges and patch count both fit (verified from Anthropic's `llms-full.txt` reference code, which reproduces its own A4 example `(1075,1520)→(924,1307)` and table rows 200²→64, 1000²→1296, 1092²→1521; the earlier `w·h/750` ratio was a third-party approximation and misses every row). DeepSeek `ceil(clamp(w·h, 544², 1300²) · 1024 / 1300²)` — area-linear over a clamped area, verified verbatim from DeepSeek's primary vision guide: images below roughly 544² total pixels scale up, larger images scale down to roughly 1300² total pixels, with "an upper bound of 1024 tokens per image" and 2000²≡5000² after resize. The vendor states no exact per-pixel ratio or rounding and calls the figure "an estimate only", so the estimate anchors on those constants and rounds up. Gemini ≤384² in both dimensions = 258 tokens, larger images tiled into 768×768 tiles at 258 each (verified from Google's primary token docs).
- **Detection must key on the model string, not `litellm_provider`:** `azure/gpt-4o` is OpenAI's formula, `bedrock/anthropic.claude-*` is Anthropic's, and the shipped default `openrouter/~deepseek/deepseek-flash-latest` makes `get_model_info` raise and `supports_vision` answer `False` — any capability gate would have disabled images on the default.
- **Default undercount:** on that shipped default the estimate is 92 against up to 1024 billed.
- **Estimate vs bill:** recorded usage comes from the provider's `prompt_tokens` through `get_token_usage`; the local figure is a pre-flight guard, not the bill.

## Scenarios

> As an operator, I want a large image to count against the budget roughly as the provider will bill it, so it cannot slip under a spend ceiling.

```gherkin
Given a 1024x1024 image and a model whose family clamps per-image cost near a thousand tokens
When the turn is planned
Then the counted figure is in the provider's ballpark rather than a flat 92
And the over-budget guard sees the realistic total
```

> As an operator, I want an unknown model to be counted conservatively, so an unrecognized name never under-reports.

```gherkin
Given a model string whose family is not recognized
When the turn is planned
Then the estimate assumes the highest documented per-image cap
And never reports less than the provider could bill
```

## Edge Cases

- **Unknown family**: If the model string matches no documented family, then the estimate uses the highest per-image cost among the known families at that geometry, because under-reporting a spend guard is the worse error.
- **Aliased model string**: If the model is an OpenRouter alias such as `openrouter/~deepseek/…`, then the family is inferred from the model token, not the provider prefix, because the alias defeats `get_model_info`.
- **Tiny image**: If the image is far below the provider's minimum, then the family floor applies (OpenAI's 512² tier), matching the provider's minimum charge.
- **Extreme aspect ratio**: If the geometry permits more tiles than a square produces, then the tiling formula's ceiling applies, because the clamp permits up to eight tiles, not four.
- **Text-only turn**: If no image is present, then text counting is unchanged.
- **Both faces of the figure**: If the estimate is shown to the user and checked against the budget, then both use the same family-aware number, so the reviewer's per-item figure and the guardrail total cannot disagree.

## Key Unknowns

- [x] [Technical] Gemini's formula: tile-based counting per Google's docs was not verified this session. Design Sensitivity: if a tile formula is documented, add the Gemini family; if it is pixel-based, a different branch; if undocumented, fold into the conservative fallback. Resolve from primary docs.
  **Resolved:** Google's primary token docs state verbatim that images ≤384 px in both dimensions count as 258 tokens and larger images tile into 768×768 tiles at 258 each. Implemented as `estimate_gemini_tokens`. The large-image total is unbounded in the doc, so tiling (never a clamp) is the conservative choice for a spend guard.
- [x] [Technical] Anthropic's constants: the `w·h/750` ratio, the 1568 long-edge clamp, and the ~1.15 MP ceiling rest on a third-party summary because the vendor page is JS-rendered. Design Sensitivity: if confirmed against primary source or a token-count endpoint, implement as a family; if the constants differ, adjust before shipping.
  **Resolved:** The `w·h/750` ratio is a third-party approximation and is wrong — it misses every documented table row. Anthropic's own `llms-full.txt` reference implementation defines `count_image_tokens = ceil(w/28)·ceil(h/28)` (one token per 28×28 patch) plus `resized_size(max_edge=1568, max_tokens=1568)`, a binary search for the largest aspect-preserving size whose ceil'd edges and patch count both fit. Our port reproduces the doc's A4 example `(1075,1520)→(924,1307)` and all three documented rows exactly, so the Anthropic branch is patch-plus-resize, not ratio-based. Standard tier only; the high-resolution tier (2576/4784) is opt-in and out of scope.
- [x] [Technical] Making the budget total family-aware: `get_token_count(messages)` counts the image part flat inside litellm, so the guardrail total still under-counts unless the image contribution is corrected where both messages and dimensions are known. Design Sensitivity: if the flat contribution can be subtracted and replaced locally, the change is localized; if not, the total-count path must be restructured. Resolve via prototype.
  **Resolved:** Localized. `litellm.token_counter` adds exactly 85 per `image_url` part for every model and geometry (measured marginal per extra image = `[85,85,85,85]`); replacing each image part with an empty text part preserves framing, so `litellm_total − count(replaced) = 85·N`. Therefore `corrected = litellm_total − 85·N + Σ family_estimate` reproduces the framed text count plus the realistic image cost. No total-count restructure needed.
- [x] [Technical] Family resolution from the model string: mapping aliases (`openrouter/~deepseek/…`, `azure/gpt-4o`, `bedrock/anthropic.claude-*`) to the four families without a per-provider table. Design Sensitivity: if a small ordered substring matcher suffices, families key on the model token; if aliasing defeats it, fall back to the conservative cap.
  **Resolved:** An ordered substring matcher keyed on the model token (not the provider prefix) resolves all three aliases (`openrouter/~deepseek/…`→deepseek, `azure/gpt-4o`→openai, `bedrock/anthropic.claude-*`→anthropic), plus `gemini-*`→gemini; unknown names→fallback. Ordering provider-specific tokens (`deepseek`, `claude`, `anthropic`, `gemini`) before the bare `gpt`/`openai` tokens lets a deepseek alias win over a generic match. `o1`/`o3` are deliberately left unmatched (bare `o1` false-positives) and ride the conservative fallback.

## Impact

1. `[NEW]` An image-token estimator in `core/utils/` taking media type, width, height, and the model string, returning a token figure with a documented family table and a conservative fallback.
2. `[NEW]` A family resolver from the model string (OpenAI, Anthropic, DeepSeek, Gemini, fallback) keyed on the model token rather than the provider prefix.
3. `[MIGRATE]` `ContextService._count_image_tokens` — replace the flat `get_token_count` over a data URL with the dimension-aware estimator, sourcing dimensions from `ImageAttachment`.
4. `[MIGRATE]` The budget total path in `PlanningService`/`ContextService` — subtract 85 per attached image from `get_token_count(messages)` and add the family-aware estimate, so the guardrail total and the reviewer per-item figure resolve to the same number; proven localized, no message restructuring needed.
5. `[MIGRATE]` `context_service.md`, `litellm_adapter.md`, `context-payload-format.md` — describe the family-aware estimate, the branch/divergence note, and remove the "roughly eighty-five tokens regardless of resolution" claim as universally true.

## Deliverables

- [x] **Interface** - Define the estimator and family-resolver signatures over dimensions and the model string, with a stated conservative fallback.
- [x] **Harness** - Add deterministic image fixtures at known dimensions covering the square tiers, an extreme aspect ratio, a known alias (`openrouter/~deepseek/…`), and an unknown-family model string; encode the Anthropic A4 example and the three documented table rows as regression assertions.
- [x] **Core** - Implement the four families and the fallback, wire the estimator into `_count_image_tokens`, and correct the budget total's image contribution so both faces agree.
- [x] **Migration** - Update `context_service.md`, `litellm_adapter.md`, and `context-payload-format.md` to describe the family-aware estimate and the provider divergence.

## Implementation Notes
De-risked by the `image-token-estimate` prototype (`spikes/prototypes/image-token-estimate/`), which the Harness deliverable should reuse for its fidelity anchors. All four `[Technical]` Key Unknowns are resolved; the slice is unblocked.

- **Full suite was green with the estimator in place.** `make test` reported `3471 passed, 5 skipped` after the pure module and its 29 contract tests landed, so the new seam disturbed no existing surface before any wiring.
- **Anthropic is patch-based, not ratio-based.** The published `count_image_tokens = ceil(w/28)·ceil(h/28)` after `resized_size(max_edge=1568, max_tokens=1568)` is the whole standard-tier algorithm; `probe_family_and_formula.py` ports it and asserts the doc's own A4 example `(1075,1520)→(924,1307)` and table rows `200²→64, 1000²→1296, 1092²→1521`. Carry those four anchors as regression assertions in the harness. The high-resolution tier (`max_edge=2576, max_tokens=4784`) is opt-in and out of scope; the standard-tier estimate is a lower bound for high-res models.
- **Budget total is corrected locally.** `litellm.token_counter` charges exactly 85 per `image_url` part for every model and geometry; `get_token_count(messages) − 85·N + Σ family_estimate` preserves the framed text count, so the guardrail path subtracts and replaces in place. `probe_budget_correction.py` proves the marginal is `[85,85,85,85]` and the replacement holds across 64²–2048×512.
- **Family resolution is an ordered substring match on the model token.** Provider tokens (`deepseek`, `claude`, `anthropic`, `gemini`) precede the bare `gpt`/`openai` tokens so an alias wins over a generic match; an unknown name falls to a geometry-aware `max()` over every known family so a spend guard never under-reports. `o1`/`o3` ride that same fallback.
- **DeepSeek is verified as area-linear.** The primary vision guide states the resize geometry verbatim — below roughly 544² total pixels scale up, above roughly 1300² scale down, aspect preserved, "an upper bound of 1024 tokens per image," and 2000²≡5000² after resize — which forces `ceil(clamp(w·h, 544², 1300²) · 1024 / 1300²)` with anchors 1300²→1024, 1024²→636, 544²→180. The old branch's missing 544² floor undercounted tiny images (64²→3 instead of ~180). The interactive calculator is not client-reachable (its Docusaurus chunk returns 404/400), and the vendor calls the figure "an estimate only … may vary slightly," so ceil rounded to the doc's own constants is faithful and conservative; the exact rounding is below vendor precision.
- **Gemini follows the primary doc.** ≤384² = 258; larger tiled into 768² tiles at 258 each; the tile total is unbounded in the doc, so the tile formula (never a clamp) is the conservative direction.

Independent of `url-image-read`, though both benefit from shared image fixtures; if either ships a dimension-bearing fixture first, the other reuses it.

### Interface (delivered)

`src/teddy_executor/core/utils/image_tokens.py` is the whole seam, pure and adapter-free:

- `ImageTokenFamily` — `Enum` with the four documented families plus `FALLBACK`, so an unknown model is a modeled state rather than a boolean or a `None`.
- `resolve_image_token_family(model: Optional[str]) -> ImageTokenFamily` — ordered substring scan over the lower-cased model string, provider tokens (`deepseek`, `claude`, `anthropic`, `gemini`) before the bare `gpt`/`chatgpt`/`openai` tokens so an alias wins over a generic match; absent or unrecognized resolves to `FALLBACK`.
- `estimate_image_tokens(model: Optional[str], width: int, height: int) -> int` — takes the **model string**, not a pre-resolved family, so no call site can resolve the family itself and drift; a native `assert width > 0 and height > 0` enforces the dimension contract (DbC, optimizable under `-O`).
- `correct_image_token_total(raw_total: int, model: Optional[str], attachments: Sequence[ImageAttachment]) -> int` — returns `raw_total` unchanged for a text-only turn and otherwise `raw_total − 85·N + Σ estimate`, which is the single seam both faces (guardrail total and reviewer per-item figure) must call.
- `FLAT_PER_IMAGE_TOKENS = 85` is exported so the wiring step and its tests read litellm's measured per-part constant from one source of truth instead of re-declaring it.

The contract and its implementation shipped in one step by design: a pure calculator's interface cannot be a separate deliverable without a skeleton return value, and a skeleton `0` would be a forbidden production double that under-reports the spend guard. The Red step was therefore a collection-level `ModuleNotFoundError`, and 29 contract tests (`tests/suites/unit/core/utils/test_image_tokens.py`) now pin the enum members, the resolver's alias/unknown/absent classifications, the four dispatch values (OpenAI 765, Anthropic 1369, DeepSeek 636, Gemini 258 at their anchor geometries), the fallback equalling the most expensive known family across six geometries, and the correction's text-only / single-attachment / multi-attachment / alias cases.

Gap now closed by the Core deliverable: `_count_image_tokens` returns the family estimate and `PlanningService` corrects the budget total before it is displayed or checked, so both faces agree.

### Harness (delivered)

`tests/harness/setup/image_token_fixtures.py` is the shared fixture surface — pure data, no byte builder:

- `VendorAnchor` — a frozen dataclass pairing a model string, a geometry, the provider's documented token figure, and the source that states it, so each assertion reads as a vendor truth rather than a code-derived oracle.
- `SQUARE_TIERS` (nine geometries from 200² to 1300²) and `EXTREME_ASPECT_RATIOS` (2048×512, 512×2048, 3000×500) are the values the fixture gate validates for shape; the labeled model strings (`OPENAI_MODEL`, `ANTHROPIC_MODEL`, `GEMINI_MODEL`, the shipped alias `openrouter/~deepseek/deepseek-flash-latest`, and `UNKNOWN_MODEL`) prove alias and fallback resolution.
- `ANTHROPIC_ANCHORS`, `DEEPSEEK_ANCHORS`, `OPENAI_ANCHORS`, and `GEMINI_ANCHORS` hold the vendor figures transcribed from primary docs; `VENDOR_ANCHORS` concatenates them.

Existing `build_minimal_png(width, height)` already emits bytes at any dimension, so the "known-dimension image fixture" is this geometry+anchor data rather than new byte-building logic — no duplication of `png_fixture.py`.

- **Vendor figures are transcribed, never re-derived.** The anchor suite (`tests/suites/unit/core/utils/test_image_token_vendor_anchors.py`) asserts the estimator reproduces each documented number: Anthropic A4 `(1075,1520)->(924,1307)=1551` and rows `200²->64, 1000²->1296, 1092²->1521`; DeepSeek floor `544²->180`, `1024²->636`, ceiling `1300²->1024`, and a below-floor `100²->180`; OpenAI tiles `512²->255, 1024²->765`, the eight-tile ceiling `2000×768->1445`, and the long-side-clamp `2048×512->765`; Gemini `384²->258, 768²->258, 1024²->1032` and the width-tiling `2048×512->774`. 16 anchors total.
- **Fixture gate keeps the data honest.** `tests/suites/unit/test_image_token_fixtures_harness.py` (16 cases) asserts the alias resolves to DeepSeek from its token, the unknown name to `FALLBACK`, every square tier is positive and square, every extreme aspect is at least 4:1, and every anchor is well formed with a named source.
- **The two extreme-aspect anchors pin the edge case the slice named.** Without them the extreme geometries asserted only their own shape; `openai 2048×512->765` and `gemini 2048×512->774` bind them to the tiling ceiling in the Edge Cases section.
- **`FLAT_PER_IMAGE_TOKENS` is single-sourced.** The correction contract tests import the exported constant instead of re-declaring `85`, so the module and its tests cannot drift.
- **Gate result:** 32 harness/anchor cases plus the 29 contract cases pass together (61), and the full suite is `3503 passed, 5 skipped`.

### Core (delivered)

- **The item figure is the estimator, not a flat charge.** `ContextService._count_image_tokens` now takes the `ImageAttachment` and returns `estimate_image_tokens(model, attachment.width, attachment.height)`; the data-URL/`get_token_count` path is gone, so `get_token_count` has no caller left in `ContextService`. `_read_image_attachments` returns only the attachment map, and the now-dead `image_data` threading was dropped from `_collect_items` and `_get_path_to_tokens` along with the `to_data_url` import.
- **The budget total is corrected before both faces read it.** `_run_planning_phase` computes `token_count`, then applies `correct_image_token_total(token_count, model, attachments)` BEFORE `_display_telemetry` and `_check_context_budget`, so the reviewer's per-item figure and the guardrail total resolve to the same number. An `attachments: Sequence[ImageAttachment] = ()` keyword threads through `_run_interruptible_generation` from `_run_generation_with_image_fallback`, which passes the actually-sent `context.attachments` at both the initial and the post-degradation retry call sites.
- **The correction leaves the recorded bill intact.** `cumulative_prompt_tokens` still derives from the provider's `prompt_tokens` in `SessionService._persist_next_meta`, not from the local `token_count`, so correcting the pre-flight figure cannot corrupt usage accounting.
- **Verified.** The migrated item test asserts a 512² `gpt-4o` image counts 255 with `get_token_count` uncalled; the budget test shows a raw 400 with a 1024² `gpt-4o` attachment correcting to `400 − 85 + 765 = 1080`, raising `ConfigurationError` against a 1000-token window with `get_completion` uncalled. Full suite: `3504 passed, 5 skipped`.

### Migration (delivered)

- **The three live docs now state the family table, not a flat charge.** `context_service.md` replaced invariant `image_token_flat_count` (the retired data-URL/`get_token_count` path) with `image_token_family_estimate`, naming `estimate_image_tokens(model, width, height)` and the fact that the guardrail total routes through the same estimator so the per-item figure and the total cannot disagree. `context-payload-format.md`'s **Image Resources** clause replaced "roughly eighty-five tokens regardless of resolution" with the per-family rule (OpenAI tiles at 85 + 170/tile after the 768/2000 clamps; Anthropic one token per 28×28 patch after resize; DeepSeek area-linear over the 544²–1300² clamp; Gemini 258 up to 384² then 768px tiles; the most expensive known family for an unknown model) and kept the estimate-vs-recorded-bill distinction.
- **The adapter states its own bias.** `litellm_adapter.md`'s `get_token_count` postcondition now says the returned figure includes one flat 85 per `image_url` part for every model and geometry — because `calculate_img_tokens` takes no model and cannot read dimensions — and that the core replaces that contribution with the family estimate via `correct_image_token_total`. This documents the divergence at the exact seam that produces it rather than pretending the counter is geometry-aware.
- **Historical slice records are immutable.** The residual "eighty-five / regardless of resolution" hits live only in `image-inspection.md`, `image-token-estimate.md`, and (as genuine OpenAI `detail: low` behavior) `url-image-read.md`; these are past-state logs, not live claims, so they stay.
- **PlanningService's As-Built page now states the correction.** `planning_service.md` gained the `image_budget_correction` invariant (the counted total is corrected before telemetry and the budget check, so both faces agree) and its `_run_interruptible_generation` / `_run_planning_phase` signatures now carry the `attachments` keyword and a corrected-count postcondition. It is the third component in the slice's `Component Docs` header, so this was an owed As-Built update.
- **No new component doc is owed.** The estimator lives in `core/utils/`, which the component-design template explicitly excludes; the two touched component docs (`context_service.md`, `litellm_adapter.md`) already exist and are linked from the Component Map. Full suite after the doc edits: `3504 passed, 5 skipped`.

## Verification

1. **Large image is counted realistically:**
   Plan a turn carrying a 1024×1024 image on an OpenAI-family model.
   Confirm the counted figure tracks the family formula (~765 OpenAI, ~1369 Anthropic at 1024²) rather than a flat 92, and the budget total reflects it.
2. **Unknown model is conservative:**
   Set an unrecognized model string and read an image.
   Confirm the estimate never reports less than the highest family estimate at that geometry.
3. **Alias resolves to the right family:**
   Use `openrouter/~deepseek/deepseek-flash-latest`.
   Confirm the DeepSeek family applies (636 at 1024², 180 at ≤544², 1024 at ≥1300² area) rather than a flat 92.
4. **Faces agree:**
   Open the plan reviewer with a large image and read the guardrail's total.
   Confirm the reviewer per-item figure and the budget total use the same estimate.
5. **Text unchanged:**
   Plan a text-only turn.
   Confirm text counting and the budget total are unchanged.
