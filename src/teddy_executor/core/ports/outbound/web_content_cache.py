from typing import Mapping, Optional, Protocol, runtime_checkable

from teddy_executor.core.domain.models import CachedWebContent


@runtime_checkable
class IWebContentCache(Protocol):
    """
    An outbound port for the session-scoped store of fetched remote content.
    """

    def load_entries(self, session_root: Optional[str]) -> dict[str, CachedWebContent]:
        """
        Reads every URL-keyed fetch outcome stored for the session.

        Args:
            session_root: The session directory, or None when no session is in scope.

        Returns:
            A URL-keyed map of fetch outcome records. A missing, unparseable, or
            malformed cache reads as an empty map.
        """
        ...

    def merge_entries(
        self, session_root: Optional[str], entries: Mapping[str, CachedWebContent]
    ) -> None:
        """
        Merges the supplied outcomes into the session map without dropping siblings.

        Args:
            session_root: The session directory, or None when no session is in scope.
            entries: Fetch outcome records, each body untruncated.

        Raises:
            WebContentCacheError: The merge could not be persisted.
        """
        ...
