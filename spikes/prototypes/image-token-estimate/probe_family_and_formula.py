"""Resolve model string -> provider family, and estimate image tokens locally.

Resolves two [Technical] Key Unknowns:
1. Does an ordered substring matcher map openrouter/~deepseek/...,
   azure/gpt-4o, and bedrock/anthropic.claude-* to the right family?
2. What per-family formula and conservative fallback should a pure local
   estimator use, given primary-source formulas?

Run: uv run python spikes/prototypes/image-token-estimate/probe_family_and_formula.py
"""

from __future__ import annotations

import math

# Ordered matcher: first match wins. Provider-specific tokens (deepseek,
# claude, gemini) before the bare OpenAI token, so an alias like
# openrouter/~deepseek/... resolves to DeepSeek, not to a provider prefix.
_FAMILY_RULES = [
    ("deepseek", "deepseek"),
    ("claude", "anthropic"),
    ("anthropic", "anthropic"),
    ("gemini", "gemini"),
    ("gpt", "openai"),
    ("chatgpt", "openai"),
    ("openai", "openai"),
]

FAMILIES = ("openai", "anthropic", "deepseek", "gemini", "fallback")


def resolve_family(model: str) -> str:
    lowered = (model or "").lower()
    for needle, family in _FAMILY_RULES:
        if needle in lowered:
            return family
    return "fallback"


def estimate_openai_tokens(width: int, height: int) -> int:
    # 85 base + 170 per 512px tile; clamp short->768, long->2000 (litellm source).
    scale = 1.0
    short, long = min(width, height), max(width, height)
    if short > 768:
        scale = min(scale, 768 / short)
    if long > 2000:
        scale = min(scale, 2000 / long)
    rw, rh = width * scale, height * scale
    tiles = math.ceil(rw / 512) * math.ceil(rh / 512)
    return 85 + 170 * tiles


def _anthropic_count_patches(width: int, height: int) -> int:
    """Visual tokens for an already-sized image: one per 28x28 pixel patch."""
    return math.ceil(width / 28) * math.ceil(height / 28)


def _anthropic_resized_size(
    width: int,
    height: int,
    max_edge: int = 1568,
    max_tokens: int = 1568,
) -> tuple[int, int]:
    """The size Claude resizes an image to, ported from the primary source.

    Standard resolution tier defaults (max_edge=1568, max_tokens=1568), copied
    from Anthropic's published reference implementation. Images that already fit
    are returned unchanged; larger ones are binary-searched along the long edge
    for the largest aspect-preserving size that fits.
    """

    def fits(w: int, h: int) -> bool:
        return (
            math.ceil(w / 28) * 28 <= max_edge
            and math.ceil(h / 28) * 28 <= max_edge
            and _anthropic_count_patches(w, h) <= max_tokens
        )

    if fits(width, height):
        return (width, height)
    if height > width:
        resized_h, resized_w = _anthropic_resized_size(
            height, width, max_edge, max_tokens
        )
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


def estimate_anthropic_tokens(width: int, height: int) -> int:
    # Patch-based per the primary source: ceil(w/28)*ceil(h/28) after Claude's
    # aspect-preserving standard-tier resize. The slice's w*h/750 ratio was a
    # third-party approximation and is retired.
    resized_w, resized_h = _anthropic_resized_size(width, height)
    return _anthropic_count_patches(resized_w, resized_h)


def estimate_gemini_tokens(width: int, height: int) -> int:
    # <=384 in both dims = 258; else 768x768 tiles at 258 each (primary source).
    if width <= 384 and height <= 384:
        return 258
    return 258 * math.ceil(width / 768) * math.ceil(height / 768)


def estimate_deepseek_tokens(width: int, height: int) -> int:
    # Primary source (api-docs.deepseek.com/guides/vision): images below roughly
    # 544x544 total pixels are scaled up, larger images are scaled down to
    # roughly 1300x1300 total pixels, aspect ratio preserved, giving an upper
    # bound of 1024 tokens per image (2000^2 == 5000^2 after resize). The doc
    # states no exact tokens-per-pixel ratio or rounding and calls the figure
    # "an estimate only ... may vary slightly", so we anchor area-linearly at
    # 1300^2 -> 1024 with a 544^2 floor, rounding up (conservative spend guard).
    floor_area = 544 * 544
    ceiling_area = 1300 * 1300
    clamped = min(max(width * height, floor_area), ceiling_area)
    return math.ceil(clamped * 1024 / ceiling_area)


def estimate_image_tokens(family: str, width: int, height: int) -> int:
    if family == "openai":
        return estimate_openai_tokens(width, height)
    if family == "anthropic":
        return estimate_anthropic_tokens(width, height)
    if family == "gemini":
        return estimate_gemini_tokens(width, height)
    if family == "deepseek":
        return estimate_deepseek_tokens(width, height)
    # Fallback: the most expensive documented family at this geometry, so an
    # unknown model never under-reports relative to any family we know.
    return max(
        estimate_openai_tokens(width, height),
        estimate_anthropic_tokens(width, height),
        estimate_gemini_tokens(width, height),
        estimate_deepseek_tokens(width, height),
    )


def main() -> None:
    print("=== family resolution ===")
    models = [
        "openrouter/~deepseek/deepseek-flash-latest",
        "azure/gpt-4o",
        "bedrock/anthropic.claude-3-5-sonnet-20241022",
        "gpt-4o",
        "claude-3-5-sonnet-20241022",
        "gemini-1.5-pro",
        "openrouter/google/gemini-pro-1.5",
        "not-a-real-model",
        "cohere/command-r-plus",
        "mistral/mistral-large-latest",
    ]
    for m in models:
        print(f"  {m:50s} -> {resolve_family(m)}")

    print("\n=== per-family estimate (tokens) ===")
    geoms = [(64, 64), (384, 384), (512, 512), (1024, 1024), (2048, 512), (768, 768)]
    header = "geometry".ljust(14) + "".join(f.ljust(10) for f in FAMILIES)
    print(header)
    for w, h in geoms:
        row = f"{w}x{h}".ljust(14)
        for fam in FAMILIES:
            row += str(estimate_image_tokens(fam, w, h)).ljust(10)
        print(row)

    print("\n=== per-family global maxima (for a conservative constant) ===")
    print(f"  openai    max @ 2000x768 = {estimate_openai_tokens(2000, 768)}")
    print(f"  anthropic max @ ~1.15MP  = {estimate_anthropic_tokens(1072, 1072)}")
    print(f"  deepseek  hard cap       = 1024")
    print(f"  gemini    @ 10000x10000  = {estimate_gemini_tokens(10000, 10000)} (unbounded per doc?)")
    print("\n=== Anthropic fidelity vs the primary source ===")
    a4 = _anthropic_resized_size(1075, 1520)
    print(f"  resized_size(1075,1520) = {a4} (doc: (924, 1307))")
    for w, h, expected in [(200, 200, 64), (1000, 1000, 1296), (1092, 1092, 1521)]:
        got = _anthropic_count_patches(w, h)
        verdict = "OK" if got == expected else "MISMATCH"
        print(f"  {w}x{h}: doc={expected} patches={got} [{verdict}]")

    print("\n[note] o1/o3 model tokens are not matched (bare 'o1' substring is")
    print("       false-positive risk); add only with boundary-aware matching.")


if __name__ == "__main__":
    main()
