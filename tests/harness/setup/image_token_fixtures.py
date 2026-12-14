"""Deterministic image geometry and vendor token anchors for the test harness.

Holds the model strings and pixel geometries the image-token tests share, plus
the documented token figures each provider states for a geometry. Every figure
here is transcribed from the provider's primary documentation (or, for OpenAI,
from litellm's source, which is the formula the provider bills), so an assertion
against it proves the estimator reproduces the vendor's own number rather than
re-deriving the oracle from the estimate under test.
"""

from __future__ import annotations

from dataclasses import dataclass

OPENAI_MODEL = "gpt-4o"
ANTHROPIC_MODEL = "claude-3-5-sonnet-20241022"
DEEPSEEK_MODEL = "openrouter/~deepseek/deepseek-flash-latest"
GEMINI_MODEL = "gemini-1.5-pro"
UNKNOWN_MODEL = "not-a-real-model"


@dataclass(frozen=True)
class VendorAnchor:
    """One documented geometry and the token figure its provider states."""

    model: str
    width: int
    height: int
    expected_tokens: int
    source: str


# Square geometries spanning the documented tiers: the small/flat tiers, the
# provider clamps, and the DeepSeek floor and ceiling.
SQUARE_TIERS: tuple[tuple[int, int], ...] = (
    (200, 200),
    (384, 384),
    (512, 512),
    (544, 544),
    (768, 768),
    (1000, 1000),
    (1024, 1024),
    (1092, 1092),
    (1300, 1300),
)

# Elongated geometries whose tile count exceeds a square's, exercising the
# clamp-and-tile ceiling rather than a single corner tile.
EXTREME_ASPECT_RATIOS: tuple[tuple[int, int], ...] = (
    (2048, 512),
    (512, 2048),
    (3000, 500),
)

ANTHROPIC_ANCHORS: tuple[VendorAnchor, ...] = (
    VendorAnchor(ANTHROPIC_MODEL, 200, 200, 64, "Anthropic docs: 200x200 = 64 tokens"),
    VendorAnchor(
        ANTHROPIC_MODEL, 1000, 1000, 1296, "Anthropic docs: 1000x1000 = 1296 tokens"
    ),
    VendorAnchor(
        ANTHROPIC_MODEL, 1092, 1092, 1521, "Anthropic docs: 1092x1092 = 1521 tokens"
    ),
    VendorAnchor(
        ANTHROPIC_MODEL,
        1075,
        1520,
        1551,
        "Anthropic reference: (1075,1520)->(924,1307) = 1551 tokens",
    ),
)

DEEPSEEK_ANCHORS: tuple[VendorAnchor, ...] = (
    VendorAnchor(
        DEEPSEEK_MODEL, 1300, 1300, 1024, "DeepSeek guide: 1300^2 area = 1024 ceiling"
    ),
    VendorAnchor(
        DEEPSEEK_MODEL, 1024, 1024, 636, "DeepSeek guide: area-linear over clamped area"
    ),
    VendorAnchor(
        DEEPSEEK_MODEL, 544, 544, 180, "DeepSeek guide: 544^2 area = ~180 floor"
    ),
    VendorAnchor(
        DEEPSEEK_MODEL, 100, 100, 180, "DeepSeek guide: below 544^2 scales up to floor"
    ),
)

OPENAI_ANCHORS: tuple[VendorAnchor, ...] = (
    VendorAnchor(OPENAI_MODEL, 512, 512, 255, "litellm: 85 + 170 per 512px tile"),
    VendorAnchor(
        OPENAI_MODEL,
        1024,
        1024,
        765,
        "litellm: 4 tiles after clamping the short side to 768",
    ),
    VendorAnchor(OPENAI_MODEL, 2000, 768, 1445, "litellm: 8-tile ceiling = 1445"),
    VendorAnchor(
        OPENAI_MODEL,
        2048,
        512,
        765,
        "litellm: the long side clamps to 2000, so an elongated image is 4 tiles",
    ),
)

GEMINI_ANCHORS: tuple[VendorAnchor, ...] = (
    VendorAnchor(
        GEMINI_MODEL, 384, 384, 258, "Google docs: <=384px both dims = 258 tokens"
    ),
    VendorAnchor(GEMINI_MODEL, 768, 768, 258, "Google docs: 768x768 tile = 258 tokens"),
    VendorAnchor(
        GEMINI_MODEL, 1024, 1024, 1032, "Google docs: 4x 768px tiles at 258 each"
    ),
    VendorAnchor(
        GEMINI_MODEL,
        2048,
        512,
        774,
        "Google docs: an elongated image tiles by width (3 x 768px tiles = 774)",
    ),
)

VENDOR_ANCHORS: tuple[VendorAnchor, ...] = (
    ANTHROPIC_ANCHORS + DEEPSEEK_ANCHORS + OPENAI_ANCHORS + GEMINI_ANCHORS
)
