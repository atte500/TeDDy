"""The typed outcome of one remote content fetch."""

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class CachedWebContent:
    """One stored remote fetch outcome: a body, a failure reason, or an image.

    Exactly one outcome is stated, so a failure can never be mistaken for fetched
    content and an image can never be mistaken for text: ``body`` refuses on a
    failure or image record, ``failure_reason`` refuses on a body or image
    record, and the image accessors refuse on a text record. Build records
    through ``of_body`` / ``of_failure`` / ``of_image``.
    """

    _body: Optional[str] = None
    _failure_reason: Optional[str] = None
    _image: Optional[Tuple[str, bytes]] = None

    def __post_init__(self) -> None:
        stated = sum(
            outcome is not None
            for outcome in (self._body, self._failure_reason, self._image)
        )
        assert stated == 1, (
            "CachedWebContent states exactly one outcome: a body, a failure "
            "reason, or an image"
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

    @classmethod
    def of_image(cls, media_type: str, payload: bytes) -> "CachedWebContent":
        """A successful fetch of image bytes, holding their media type and payload.

        The media type is the one sniffed from the payload's magic bytes, and a
        blank one states nothing; an empty payload carries no image to inspect.
        """
        assert media_type and media_type.strip(), (
            "an image outcome requires a stated media type"
        )
        assert payload, "an image outcome requires a non-empty payload"
        return cls(_image=(media_type, payload))

    @property
    def is_failure(self) -> bool:
        """Whether this record states a failure rather than content."""
        return self._failure_reason is not None

    @property
    def is_image(self) -> bool:
        """Whether this record states an image rather than text or a failure."""
        return self._image is not None

    @property
    def image_media_type(self) -> str:
        """The media type the image payload's bytes declare; text has none."""
        assert self._image is not None, (
            "a non-image fetch outcome holds no media type; check is_image first"
        )
        return self._image[0]

    @property
    def image_payload(self) -> bytes:
        """The raw image bytes; text and failure records carry none."""
        assert self._image is not None, (
            "a non-image fetch outcome holds no payload; check is_image first"
        )
        return self._image[1]

    @property
    def body(self) -> str:
        """The fetched body; a failure or image record has none."""
        assert self._body is not None, (
            "a non-body fetch outcome holds no body; check is_failure or is_image first"
        )
        return self._body

    @property
    def failure_reason(self) -> str:
        """Why the fetch failed; a body or image record has no reason."""
        assert self._failure_reason is not None, (
            "a successful fetch outcome holds no failure reason"
        )
        return self._failure_reason
