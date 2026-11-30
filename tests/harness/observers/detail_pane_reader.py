"""Read a populated parameter pane into a keyed map of its rows.

The reviewer's right pane renders ``DetailItem`` rows, and asserting one panel
row at a time meant walking that pane by hand in every test. ``read_detail_rows``
is the single home for that walk, so a test names the row it reads instead of
re-deriving the traversal.
"""

from collections.abc import Iterable
from typing import Any

from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import DetailItem


def read_detail_rows(items: Iterable[Any]) -> dict[str, Any]:
    """Return each ``DetailItem`` in ``items`` as a ``{key: val}`` entry.

    Order follows the pane, so ``list(read_detail_rows(pane))`` states the rows
    as rendered. A later row whose key is already present replaces the earlier
    one, and an entry that is not a ``DetailItem`` is skipped, so a pane holding
    a placeholder row reads as the keys it actually states.
    """
    return {
        item.data["key"]: item.data["val"]
        for item in items
        if isinstance(item, DetailItem)
    }
