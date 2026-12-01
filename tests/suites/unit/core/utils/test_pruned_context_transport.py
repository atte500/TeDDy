"""The one-line transport that carries a deselection into the next turn.

A comma is a legal character in a path, so the value cannot be a comma-joined
string: it is a JSON array, written by both producers of a reviewed plan and
read by the one consumer that hands the paths to the session service.
"""

import pytest

from teddy_executor.core.utils.context_paths import (
    decode_pruned_context,
    encode_pruned_context,
)


def test_a_path_holding_a_comma_survives_the_round_trip():
    paths = ["docs/a,b.md", "docs/c.md"]

    assert decode_pruned_context(encode_pruned_context(paths)) == paths


def test_the_encoding_is_a_json_array():
    encoded = encode_pruned_context(["docs/a.md", "docs/b.md"])

    assert encoded == '["docs/a.md", "docs/b.md"]'


def test_no_value_decodes_to_no_paths():
    assert decode_pruned_context("") == []


def test_a_comma_joined_value_is_rejected_rather_than_split():
    with pytest.raises(AssertionError, match="pruned_context must be a JSON array"):
        decode_pruned_context("docs/a.md,docs/b.md")
