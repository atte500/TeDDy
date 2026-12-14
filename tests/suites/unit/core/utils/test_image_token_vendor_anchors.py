"""Regression anchors tying the estimator to each provider's primary docs.

Each anchor is a documented geometry and the token figure the provider states
for it. The vendor values are transcribed literally in the harness fixtures, so
these assertions prove the estimator still reproduces them instead of re-deriving
the oracle from the estimate under test.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.utils.image_tokens import estimate_image_tokens
from tests.harness.setup.image_token_fixtures import VENDOR_ANCHORS


@pytest.mark.parametrize(
    "anchor",
    VENDOR_ANCHORS,
    ids=lambda a: f"{a.model.rsplit('/', 1)[-1]}-{a.width}x{a.height}",
)
def test_estimate_reproduces_the_documented_token_figure(anchor):
    assert (
        estimate_image_tokens(anchor.model, anchor.width, anchor.height)
        == anchor.expected_tokens
    ), f"{anchor.source}: expected {anchor.expected_tokens} tokens"
