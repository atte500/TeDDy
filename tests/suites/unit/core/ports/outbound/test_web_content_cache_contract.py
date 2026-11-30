from typing import Mapping, Optional, get_type_hints

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.ports.outbound import IWebContentCache


class _ConformingCache:
    def load_entries(self, session_root: Optional[str]) -> dict[str, CachedWebContent]:
        return {}

    def merge_entries(
        self, session_root: Optional[str], entries: Mapping[str, CachedWebContent]
    ) -> None:
        return None


class _MissingMergeEntries:
    def load_entries(self, session_root: Optional[str]) -> dict[str, CachedWebContent]:
        return {}


def test_object_with_both_members_satisfies_the_port():
    assert isinstance(_ConformingCache(), IWebContentCache)


def test_object_without_merge_entries_does_not_satisfy_the_port():
    assert not isinstance(_MissingMergeEntries(), IWebContentCache)


def test_port_declares_load_entries():
    assert callable(getattr(IWebContentCache, "load_entries", None)), (
        "IWebContentCache must declare load_entries"
    )


def test_port_declares_merge_entries():
    assert callable(getattr(IWebContentCache, "merge_entries", None)), (
        "IWebContentCache must declare merge_entries"
    )


def test_port_states_records_as_its_cache_value():
    """The cache value type is the fetch outcome record, never a bare body.

    A structural protocol cannot enforce its annotations at runtime, so the
    annotation is the only thing keeping implementors honest. Pinning it here
    makes a drift back to ``str`` a red build instead of a silent rule that a
    failure may be stored as if it were content.
    """
    load_hints = get_type_hints(IWebContentCache.load_entries)
    merge_hints = get_type_hints(IWebContentCache.merge_entries)

    assert load_hints["return"] == dict[str, CachedWebContent]
    assert merge_hints["entries"] == Mapping[str, CachedWebContent]
