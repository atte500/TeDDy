# Slice: Provider-Aware Image Token Estimate
- **Status:** Planned
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** None
- **Component Docs:** [ContextService](/docs/architecture/core/services/context_service.md), [PlanningService](/docs/architecture/core/services/planning_service.md), [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md)
- **Scope Slug:** `image-token-estimate`

## Goal

Replace the provider-blind flat image estimate with a local, family-aware formula that uses dimensions already parsed, so a large image no longer counts as 92 tokens when the provider bills over a thousand. This is a spend-correctness fix, not cosmetics: the same estimate feeds the over-budget guardrail.

## Context

- **The estimate gates spend:** `tests/suites/acceptance/test_over_budget_guardrail.py:23` sets `mock_llm_client.get_token_count.return_value = 200_000`, and `get_token_count` is called from `context_service.py:503-504` and `planning_service.py:220` — the budget check compares that figure against the model window. A flat 92 for an image the provider bills at up to 1024 lets a large image slip under a ceiling text cannot.
- **The estimate is provider-blind by construction:** `litellm`'s `calculate_img_tokens(data, mode, base_tokens, use_default_image_token_count)` takes **no model parameter** and returns the flat `base_tokens = 85` for `mode in {low, auto}` before any dimension read; with `high` it tiles. The observed 92 is 85 plus ~7 framing, identical across `gpt-4o`, an Anthropic model, and a nonexistent model.
- **Bytes are inert:** a 228× byte spread at identical geometry produced identical counts; a 26 KB and a 12.6 MB image at the same dimensions both report 772.
- **Dimensions are free:** `ImageAttachment` carries width and height, parsed by stdlib header reading, so a resolution-aware estimate needs no dependency.
- **Four families:** OpenAI `85 + 170 × ceil(w/512)·ceil(h/512)`, short side→768, long side→2000 (verified in litellm source); Anthropic `ceil(w·h/750)`, long edge 1568, ~1.15 MP ceiling (from a third-party summary — the vendor page is JS-rendered); DeepSeek ~1300² normalization with a hard 1024 cap and pixel-proportional below it (from DeepSeek's docs); Gemini 768×768 tiles (~258/tile) — **unverified this session**.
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

- **Unknown family**: If the model string matches no documented family, then the estimate uses the conservative cap, because under-reporting a spend guard is the worse error.
- **Aliased model string**: If the model is an OpenRouter alias such as `openrouter/~deepseek/…`, then the family is inferred from the model token, not the provider prefix, because the alias defeats `get_model_info`.
- **Tiny image**: If the image is far below the provider's minimum, then the family floor applies (OpenAI's 512² tier), matching the provider's minimum charge.
- **Extreme aspect ratio**: If the geometry permits more tiles than a square produces, then the tiling formula's ceiling applies, because the clamp permits up to eight tiles, not four.
- **Text-only turn**: If no image is present, then text counting is unchanged.
- **Both faces of the figure**: If the estimate is shown to the user and checked against the budget, then both use the same family-aware number, so the reviewer's per-item figure and the guardrail total cannot disagree.

## Key Unknowns

- [ ] [Technical] Gemini's formula: tile-based counting per Google's docs was not verified this session. Design Sensitivity: if a tile formula is documented, add the Gemini family; if it is pixel-based, a different branch; if undocumented, fold into the conservative fallback. Resolve from primary docs.
- [ ] [Technical] Anthropic's constants: the `w·h/750` ratio, the 1568 long-edge clamp, and the ~1.15 MP ceiling rest on a third-party summary because the vendor page is JS-rendered. Design Sensitivity: if confirmed against primary source or a token-count endpoint, implement as a family; if the constants differ, adjust before shipping.
- [ ] [Technical] Making the budget total family-aware: `get_token_count(messages)` counts the image part flat inside litellm, so the guardrail total still under-counts unless the image contribution is corrected where both messages and dimensions are known. Design Sensitivity: if the flat contribution can be subtracted and replaced locally, the change is localized; if not, the total-count path must be restructured. Resolve via prototype.
- [ ] [Technical] Family resolution from the model string: mapping aliases (`openrouter/~deepseek/…`, `azure/gpt-4o`, `bedrock/anthropic.claude-*`) to the four families without a per-provider table. Design Sensitivity: if a small ordered substring matcher suffices, families key on the model token; if aliasing defeats it, fall back to the conservative cap.

## Impact

1. `[NEW]` An image-token estimator in `core/utils/` taking media type, width, height, and the model string, returning a token figure with a documented family table and a conservative fallback.
2. `[NEW]` A family resolver from the model string (OpenAI, Anthropic, DeepSeek, Gemini, fallback) keyed on the model token rather than the provider prefix.
3. `[MIGRATE]` `ContextService._count_image_tokens` — replace the flat `get_token_count` over a data URL with the dimension-aware estimator, sourcing dimensions from `ImageAttachment`.
4. `[MIGRATE]` The budget total path in `PlanningService`/`ContextService` — correct the image contribution so the guardrail total and the reviewer figure agree.
5. `[MIGRATE]` `context_service.md`, `litellm_adapter.md`, `context-payload-format.md` — describe the family-aware estimate, the branch/divergence note, and remove the "roughly eighty-five tokens regardless of resolution" claim as universally true.

## Deliverables

- [ ] **Interface** - Define the estimator and family-resolver signatures over dimensions and the model string, with a stated conservative fallback.
- [ ] **Harness** - Add deterministic image fixtures at known dimensions covering the square tiers, an extreme aspect ratio, and an unknown-family model string.
- [ ] **Core** - Implement the four families and the fallback, wire the estimator into `_count_image_tokens`, and correct the budget total's image contribution so both faces agree.
- [ ] **Migration** - Update `context_service.md`, `litellm_adapter.md`, and `context-payload-format.md` to describe the family-aware estimate and the provider divergence.

## Implementation Notes

Not started. Blocked on the `[Technical]` Key Unknowns (Gemini verification, Anthropic primary-source confirmation, and the budget-total integration) until the Prototyper resolves them. Independent of `url-image-read`, though both benefit from shared image fixtures; if either ships a dimension-bearing fixture first, the other reuses it.

## Verification

1. **Large image is counted realistically:**
   Plan a turn carrying a 1024×1024 image on an OpenAI-family model.
   Confirm the counted figure is in the low thousands, not 92, and the budget total reflects it.
2. **Unknown model is conservative:**
   Set an unrecognized model string and read an image.
   Confirm the estimate never reports less than the highest documented per-image cap.
3. **Alias resolves to the right family:**
   Use `openrouter/~deepseek/deepseek-flash-latest`.
   Confirm the DeepSeek family (capped at 1024) applies rather than a flat 92.
4. **Faces agree:**
   Open the plan reviewer with a large image and read the guardrail's total.
   Confirm the reviewer per-item figure and the budget total use the same estimate.
5. **Text unchanged:**
   Plan a text-only turn.
   Confirm text counting and the budget total are unchanged.
