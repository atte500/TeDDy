"""Contract tests for the provider-family image token estimator.

The estimator replaces litellm's flat 85-per-image figure with a formula keyed
on the model's provider family and the image's dimensions. These tests pin the
public contract: the family resolver's classification (including aliases and the
conservative fallback), the estimator's per-family dispatch, and the budget-total
correction that keeps the guardrail total and the reviewer's per-item figure in
agreement. Vendor-fidelity anchors live in the dedicated anchor suite.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.domain.models.project_context import ImageAttachment
from teddy_executor.core.utils.image_tokens import (
    FLAT_PER_IMAGE_TOKENS,
    ImageTokenFamily,
    correct_image_token_total,
    estimate_image_tokens,
    resolve_image_token_family,
)


def _attachment(width: int, height: int) -> ImageAttachment:
    return ImageAttachment(
        path=f"artifacts/{width}x{height}.png",
        media_type="image/png",
        width=width,
        height=height,
        byte_size=1,
        digest="sha256:00",
    )


def test_family_members_are_the_documented_names():
    assert {family.value for family in ImageTokenFamily} == {
        "openai",
        "anthropic",
        "deepseek",
        "gemini",
        "fallback",
    }


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("gpt-4o", ImageTokenFamily.OPENAI),
        ("azure/gpt-4o", ImageTokenFamily.OPENAI),
        ("openai/o3-mini", ImageTokenFamily.OPENAI),
        ("claude-3-5-sonnet-20241022", ImageTokenFamily.ANTHROPIC),
        ("bedrock/anthropic.claude-3-5-sonnet-20241022", ImageTokenFamily.ANTHROPIC),
        ("gemini-1.5-pro", ImageTokenFamily.GEMINI),
        ("openrouter/google/gemini-pro-1.5", ImageTokenFamily.GEMINI),
        ("openrouter/~deepseek/deepseek-flash-latest", ImageTokenFamily.DEEPSEEK),
        ("deepseek/deepseek-vl", ImageTokenFamily.DEEPSEEK),
        ("not-a-real-model", ImageTokenFamily.FALLBACK),
        ("cohere/command-r-plus", ImageTokenFamily.FALLBACK),
        ("mistral/mistral-large-latest", ImageTokenFamily.FALLBACK),
        ("", ImageTokenFamily.FALLBACK),
    ],
)
def test_resolver_classifies_the_model_token_not_the_provider_prefix(model, expected):
    assert resolve_image_token_family(model) is expected


def test_resolver_treats_an_absent_model_as_the_conservative_fallback():
    assert resolve_image_token_family(None) is ImageTokenFamily.FALLBACK


@pytest.mark.parametrize(
    ("model", "width", "height", "expected"),
    [
        ("gpt-4o", 1024, 1024, 765),
        ("claude-3-5-sonnet-20241022", 1024, 1024, 1369),
        ("openrouter/~deepseek/deepseek-flash-latest", 1024, 1024, 636),
        ("gemini-1.5-pro", 384, 384, 258),
    ],
)
def test_estimator_dispatches_by_family(model, width, height, expected):
    assert estimate_image_tokens(model, width, height) == expected


@pytest.mark.parametrize(
    ("width", "height"),
    [(64, 64), (384, 384), (512, 512), (1024, 1024), (2048, 512), (2000, 768)],
)
def test_unknown_family_never_under_reports_the_known_families(width, height):
    conservative = estimate_image_tokens("unrecognized-model", width, height)
    known = max(
        estimate_image_tokens("gpt-4o", width, height),
        estimate_image_tokens("claude-3-5-sonnet-20241022", width, height),
        estimate_image_tokens("gemini-1.5-pro", width, height),
        estimate_image_tokens(
            "openrouter/~deepseek/deepseek-flash-latest", width, height
        ),
    )
    assert conservative == known


def test_text_only_total_is_unchanged():
    assert correct_image_token_total(1000, "gpt-4o", []) == 1000


def test_correction_replaces_the_flat_per_image_cost_with_the_estimate():
    raw = 500 + FLAT_PER_IMAGE_TOKENS
    corrected = correct_image_token_total(raw, "gpt-4o", [_attachment(1024, 1024)])
    assert corrected == 500 + 765


def test_correction_scales_with_each_attachment():
    raw = 500 + FLAT_PER_IMAGE_TOKENS * 2
    corrected = correct_image_token_total(
        raw, "gpt-4o", [_attachment(1024, 1024), _attachment(1024, 1024)]
    )
    assert corrected == 500 + 765 * 2


def test_correction_uses_the_resolved_family_estimate():
    corrected = correct_image_token_total(
        FLAT_PER_IMAGE_TOKENS,
        "openrouter/~deepseek/deepseek-flash-latest",
        [_attachment(1024, 1024)],
    )
    assert corrected == 636
