"""Provider-family image token estimation.

Replaces litellm's provider-blind flat per-image figure with a formula keyed on
the model's billed family and the image's pixel dimensions, so a large image
counts against the spend guard roughly as the provider will bill it. The module
is pure and dependency-free: it reads only ``math``, the ``ImageTokenFamily``
enum, and the ``ImageAttachment`` DTO, so no adapter library reaches ``core``.
"""

from __future__ import annotations

import math
from enum import Enum
from typing import Optional, Sequence

from teddy_executor.core.domain.models.project_context import ImageAttachment

# litellm charges exactly this flat figure per image part for every model and
# geometry (its ``calculate_img_tokens`` base), so the budget total subtracts
# this per attachment before adding the family-aware estimate.
FLAT_PER_IMAGE_TOKENS = 85

_OPENAI_BASE_TOKENS = 85
_OPENAI_TOKENS_PER_TILE = 170
_OPENAI_TILE = 512
_OPENAI_MAX_SHORT_SIDE = 768
_OPENAI_MAX_LONG_SIDE = 2000

_ANTHROPIC_PATCH = 28
_ANTHROPIC_MAX_EDGE = 1568
_ANTHROPIC_MAX_PATCH_TOKENS = 1568

_DEEPSEEK_FLOOR_AREA = 544 * 544
_DEEPSEEK_CEILING_AREA = 1300 * 1300
_DEEPSEEK_MAX_TOKENS = 1024

_GEMINI_SMALL_MAX_SIDE = 384
_GEMINI_SMALL_TOKENS = 258
_GEMINI_TILE = 768


class ImageTokenFamily(Enum):
    """The provider families whose image billing is documented.

    ``FALLBACK`` is the conservative bucket for a model string that matches no
    documented family: it reports the most expensive known family at the same
    geometry, so a spend guard never under-reports.
    """

    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    DEEPSEEK = "deepseek"
    GEMINI = "gemini"
    FALLBACK = "fallback"


# Ordered matcher: the first match wins. Provider-specific tokens precede the
# bare OpenAI tokens so an alias such as ``openrouter/~deepseek/...`` resolves
# to DeepSeek rather than to a generic provider prefix.
_FAMILY_RULES: tuple[tuple[str, ImageTokenFamily], ...] = (
    ("deepseek", ImageTokenFamily.DEEPSEEK),
    ("claude", ImageTokenFamily.ANTHROPIC),
    ("anthropic", ImageTokenFamily.ANTHROPIC),
    ("gemini", ImageTokenFamily.GEMINI),
    ("gpt", ImageTokenFamily.OPENAI),
    ("chatgpt", ImageTokenFamily.OPENAI),
    ("openai", ImageTokenFamily.OPENAI),
)


def resolve_image_token_family(model: Optional[str]) -> ImageTokenFamily:
    """Resolve the billing family from the model string's own token.

    Matching is an ordered substring scan over the lower-cased model string, so
    an OpenRouter alias (``openrouter/~deepseek/...``), an Azure deployment
    (``azure/gpt-4o``), and a Bedrock ARN (``bedrock/anthropic.claude-*``) all
    classify by their model token rather than their provider prefix. An absent
    or unrecognized name falls to the conservative ``FALLBACK``.
    """
    lowered = (model or "").lower()
    for needle, family in _FAMILY_RULES:
        if needle in lowered:
            return family
    return ImageTokenFamily.FALLBACK


def estimate_image_tokens(model: Optional[str], width: int, height: int) -> int:
    """Estimate the provider's image token cost for ``model`` at ``width``x``height``."""
    assert width > 0 and height > 0, (
        f"image dimensions must be positive, got {width}x{height}"
    )
    return _estimate_for_family(resolve_image_token_family(model), width, height)


def correct_image_token_total(
    raw_total: int,
    model: Optional[str],
    attachments: Sequence[ImageAttachment],
) -> int:
    """Replace litellm's flat per-image cost with the family-aware estimate.

    ``litellm.token_counter`` adds exactly ``FLAT_PER_IMAGE_TOKENS`` per image
    part for every model and geometry, so subtracting that flat figure per
    attachment and adding the family estimate preserves the framed text count
    while making the guardrail total and the reviewer's per-item figure agree. A
    text-only turn (no attachments) is returned unchanged.
    """
    if not attachments:
        return raw_total
    estimate = sum(
        estimate_image_tokens(model, attachment.width, attachment.height)
        for attachment in attachments
    )
    return raw_total - FLAT_PER_IMAGE_TOKENS * len(attachments) + estimate


def _estimate_for_family(family: ImageTokenFamily, width: int, height: int) -> int:
    if family is ImageTokenFamily.OPENAI:
        return _estimate_openai(width, height)
    if family is ImageTokenFamily.ANTHROPIC:
        return _estimate_anthropic(width, height)
    if family is ImageTokenFamily.DEEPSEEK:
        return _estimate_deepseek(width, height)
    if family is ImageTokenFamily.GEMINI:
        return _estimate_gemini(width, height)
    return max(
        _estimate_openai(width, height),
        _estimate_anthropic(width, height),
        _estimate_deepseek(width, height),
        _estimate_gemini(width, height),
    )


def _estimate_openai(width: int, height: int) -> int:
    """85 base + 170 per 512px tile after clamping the short and long sides.

    litellm's own image calculation clamps the short side to 768 and the long
    side to 2000 before tiling, so a square image is at most four tiles (765)
    and the documented ceiling is eight tiles (1445).
    """
    short_side, long_side = min(width, height), max(width, height)
    scale = 1.0
    if short_side > _OPENAI_MAX_SHORT_SIDE:
        scale = min(scale, _OPENAI_MAX_SHORT_SIDE / short_side)
    if long_side > _OPENAI_MAX_LONG_SIDE:
        scale = min(scale, _OPENAI_MAX_LONG_SIDE / long_side)
    tiles = math.ceil(width * scale / _OPENAI_TILE) * math.ceil(
        height * scale / _OPENAI_TILE
    )
    return _OPENAI_BASE_TOKENS + _OPENAI_TOKENS_PER_TILE * tiles


def _anthropic_patch_count(width: int, height: int) -> int:
    """Visual tokens for an already-sized image: one per 28x28 pixel patch."""
    return math.ceil(width / _ANTHROPIC_PATCH) * math.ceil(height / _ANTHROPIC_PATCH)


def _anthropic_resized_size(width: int, height: int) -> tuple[int, int]:
    """The size Claude resizes an image to, ported from the primary source.

    Standard resolution tier defaults (max_edge=1568, max_tokens=1568), copied
    from Anthropic's published reference implementation. Images that already fit
    are returned unchanged; larger ones are binary-searched along the long edge
    for the largest aspect-preserving size whose ceil'd edges and patch count
    both fit.
    """

    def fits(candidate_w: int, candidate_h: int) -> bool:
        return (
            math.ceil(candidate_w / _ANTHROPIC_PATCH) * _ANTHROPIC_PATCH
            <= _ANTHROPIC_MAX_EDGE
            and math.ceil(candidate_h / _ANTHROPIC_PATCH) * _ANTHROPIC_PATCH
            <= _ANTHROPIC_MAX_EDGE
            and _anthropic_patch_count(candidate_w, candidate_h)
            <= _ANTHROPIC_MAX_PATCH_TOKENS
        )

    if fits(width, height):
        return (width, height)
    if height > width:
        resized_h, resized_w = _anthropic_resized_size(height, width)
        return (resized_w, resized_h)

    aspect_ratio = width / height
    lo, hi = 1, width  # lo always fits; hi never fits
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if fits(mid, max(round(mid / aspect_ratio), 1)):
            lo = mid
        else:
            hi = mid
    return (lo, max(round(lo / aspect_ratio), 1))


def _estimate_anthropic(width: int, height: int) -> int:
    resized_w, resized_h = _anthropic_resized_size(width, height)
    return _anthropic_patch_count(resized_w, resized_h)


def _estimate_deepseek(width: int, height: int) -> int:
    """Area-linear estimate over a clamped area with a 544^2 floor.

    DeepSeek's primary vision guide scales images below roughly 544^2 total
    pixels up and larger images down to roughly 1300^2 total pixels, aspect
    preserved, with an upper bound of 1024 tokens per image. The vendor states
    no exact ratio or rounding, so the estimate anchors area-linearly at
    1300^2 -> 1024 and rounds up, which is the conservative direction for a
    spend guard.
    """
    clamped = min(max(width * height, _DEEPSEEK_FLOOR_AREA), _DEEPSEEK_CEILING_AREA)
    return math.ceil(clamped * _DEEPSEEK_MAX_TOKENS / _DEEPSEEK_CEILING_AREA)


def _estimate_gemini(width: int, height: int) -> int:
    """258 for images <=384px in both dimensions, else 768px tiles at 258 each.

    The tile total is unbounded in the primary docs, so tiling (never a clamp)
    is the conservative direction for a spend guard.
    """
    if width <= _GEMINI_SMALL_MAX_SIDE and height <= _GEMINI_SMALL_MAX_SIDE:
        return _GEMINI_SMALL_TOKENS
    return (
        _GEMINI_SMALL_TOKENS
        * math.ceil(width / _GEMINI_TILE)
        * math.ceil(height / _GEMINI_TILE)
    )
