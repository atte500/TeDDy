"""Unit tests for the parameter-pane reader harness observer.

The reviewer's right pane renders ``DetailItem`` rows and several tests assert
those rows by key, so the traversal lives in one observer instead of in each
test module. These tests pin the reader itself, independent of any panel's
content.
"""

from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import DetailItem
from tests.harness.observers.detail_pane_reader import read_detail_rows


class TestRows:
    def test_reads_a_row_as_a_keyed_pair(self):
        rows = read_detail_rows([DetailItem("Context", "3.5k / 128k tokens")])

        assert rows == {"Context": "3.5k / 128k tokens"}

    def test_keeps_every_row_in_render_order(self):
        rows = read_detail_rows(
            [
                DetailItem("Context", "3.5k / 128k tokens"),
                DetailItem("Model", "openai/gpt-4o"),
                DetailItem("Session Cost", "$0.4200"),
            ]
        )

        assert list(rows) == ["Context", "Model", "Session Cost"]

    def test_skips_an_entry_that_is_not_a_detail_row(self):
        rows = read_detail_rows([object(), DetailItem("Model", "Unknown")])

        assert rows == {"Model": "Unknown"}

    def test_a_repeated_key_keeps_the_last_row(self):
        rows = read_detail_rows(
            [DetailItem("Model", "stale"), DetailItem("Model", "fresh")]
        )

        assert rows == {"Model": "fresh"}

    def test_an_empty_pane_reads_as_an_empty_map(self):
        assert read_detail_rows([]) == {}
