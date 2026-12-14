"""Gate test for the deterministic image geometry and vendor token fixtures.

Proves the fixture module stays internally consistent: every anchor geometry is
positive, the labeled alias and unknown model strings resolve as claimed, and
the required geometry sets are present and well shaped. The estimator's fidelity
to the vendor figures is asserted in the dedicated anchor suite, not here.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.utils.image_tokens import (
    ImageTokenFamily,
    resolve_image_token_family,
)
from tests.harness.setup.image_token_fixtures import (
    ANTHROPIC_ANCHORS,
    DEEPSEEK_ANCHORS,
    DEEPSEEK_MODEL,
    EXTREME_ASPECT_RATIOS,
    GEMINI_ANCHORS,
    OPENAI_ANCHORS,
    SQUARE_TIERS,
    UNKNOWN_MODEL,
    VENDOR_ANCHORS,
)


def test_the_alias_model_resolves_to_deepseek_from_its_token_not_provider_prefix():
    assert DEEPSEEK_MODEL.startswith("openrouter/")
    assert "deepseek" in DEEPSEEK_MODEL
    assert resolve_image_token_family(DEEPSEEK_MODEL) is ImageTokenFamily.DEEPSEEK


def test_the_unknown_model_resolves_to_the_conservative_fallback():
    assert resolve_image_token_family(UNKNOWN_MODEL) is ImageTokenFamily.FALLBACK


@pytest.mark.parametrize("geometry", SQUARE_TIERS, ids=lambda g: f"{g[0]}x{g[1]}")
def test_square_tiers_are_positive_and_square(geometry):
    width, height = geometry
    assert width > 0 and height > 0
    assert width == height


@pytest.mark.parametrize(
    "geometry", EXTREME_ASPECT_RATIOS, ids=lambda g: f"{g[0]}x{g[1]}"
)
def test_extreme_aspect_ratios_are_positive_and_elongated(geometry):
    width, height = geometry
    assert width > 0 and height > 0
    assert max(width, height) >= 4 * min(width, height)


def test_every_vendor_anchor_is_well_formed_and_positive():
    assert VENDOR_ANCHORS, "expected at least one vendor anchor"
    for anchor in VENDOR_ANCHORS:
        assert anchor.width > 0 and anchor.height > 0
        assert anchor.expected_tokens > 0
        assert anchor.source, "every anchor names its documented source"


def test_the_required_anchor_families_are_present():
    for group in (ANTHROPIC_ANCHORS, DEEPSEEK_ANCHORS, OPENAI_ANCHORS, GEMINI_ANCHORS):
        assert group, "each documented family contributes at least one anchor"
