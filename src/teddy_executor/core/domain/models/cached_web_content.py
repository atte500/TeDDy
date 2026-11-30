"""The typed outcome of one remote content fetch."""

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CachedWebContent:
    """One stored remote fetch outcome: either a body or a failure reason.

    Exactly one outcome is stated, so a failure can never be mistaken for fetched
    content: ``body`` refuses on a failure record and ``failure_reason`` refuses
    on a body record. Build records through ``of_body`` / ``of_failure``.
    """

    _body: Optional[str] = None
    _failure_reason: Optional[str] = None

    def __post_init__(self) -> None:
        assert (self._body is None) != (self._failure_reason is None), (
            "CachedWebContent states exactly one outcome: a body or a failure reason"
        )

    @classmethod
    def of_body(cls, body: str) -> "CachedWebContent":
        """A successful fetch, holding ``body`` verbatim."""
        assert body is not None, "a body outcome requires a body value"
        return cls(_body=body)

    @classmethod
    def of_failure(cls, reason: str) -> "CachedWebContent":
        """A failed fetch, holding the single-line ``reason``.

        A reason spans at most one line, because the payload renders it inside a
        one-line marker. A blank reason states nothing, so it is refused.
        """
        collapsed = " ".join(
            part.strip() for part in reason.splitlines() if part.strip()
        )
        assert collapsed, "a failure outcome requires a stated reason"
        return cls(_failure_reason=collapsed)

    @property
    def is_failure(self) -> bool:
        """Whether this record states a failure rather than a body."""
        return self._failure_reason is not None

    @property
    def body(self) -> str:
        """The fetched body; a failure record has none."""
        assert self._body is not None, (
            "a failed fetch outcome holds no body; check is_failure first"
        )
        return self._body

    @property
    def failure_reason(self) -> str:
        """Why the fetch failed; a body record has no reason."""
        assert self._failure_reason is not None, (
            "a successful fetch outcome holds no failure reason"
        )
        return self._failure_reason
