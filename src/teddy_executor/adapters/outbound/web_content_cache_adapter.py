"""Filesystem implementation of the session content cache port."""

import base64
import json
import logging
import threading
from pathlib import Path
from typing import Mapping, Optional

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.exceptions import WebContentCacheError

logger = logging.getLogger(__name__)

# One process-wide lock shared across adapter instances, because the adapter is
# registered transient: concurrent merges into one session root must serialize
# their read-modify-write window instead of dropping each other's entry.
_MERGE_LOCK = threading.Lock()

_TEMP_SUFFIX = ".tmp"

_BODY_KEY = "body"
_FAILURE_KEY = "failure"
_IMAGE_KEY = "image"
_MEDIA_TYPE_KEY = "media_type"
_PAYLOAD_KEY = "payload"


class WebContentCacheAdapter:
    """Stores fetched remote outcomes in ``.web_cache.json`` under a session root.

    The cache filename and the URL-to-record JSON shape live here alone, so no
    core component knows how the session cache is persisted. A record persists as
    ``{"body": ...}``, ``{"failure": ...}``, or
    ``{"image": {"media_type": ..., "payload": ...}}`` with the payload base64; a
    plain string written by an older version still reads as a body, so an
    in-flight session keeps its cache.
    """

    CACHE_FILENAME = ".web_cache.json"

    def load_entries(self, session_root: Optional[str]) -> dict[str, CachedWebContent]:
        """Read the session's URL-keyed outcomes, degrading to empty on damage."""
        if session_root is None:
            return {}
        parsed = self._read_parsed_cache(Path(session_root) / self.CACHE_FILENAME)
        if parsed is None:
            return {}
        entries = self._decode_entries(parsed)
        if entries is None:
            return {}
        return entries

    def merge_entries(
        self, session_root: Optional[str], entries: Mapping[str, CachedWebContent]
    ) -> None:
        """Layer the supplied bodies over the stored map, keeping siblings.

        The read-modify-write runs as one critical section under a lock shared by
        every instance, and the result replaces the cache file atomically, so a
        concurrent fetch can neither drop a sibling entry nor observe a partial
        document.
        """
        if session_root is None:
            return
        directory = Path(session_root)
        cache_path = directory / self.CACHE_FILENAME
        temp_path = cache_path.with_name(cache_path.name + _TEMP_SUFFIX)
        with _MERGE_LOCK:
            merged = self.load_entries(session_root)
            merged.update(entries)
            try:
                directory.mkdir(parents=True, exist_ok=True)
                temp_path.write_text(
                    json.dumps(
                        {
                            url: self._encode_record(record)
                            for url, record in merged.items()
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                    newline="",
                )
                temp_path.replace(cache_path)
            except OSError as exc:
                self._discard_temp_file(temp_path)
                raise WebContentCacheError(
                    f"cannot persist the session content cache: {exc}",
                    session_root=session_root,
                ) from exc

    def _read_parsed_cache(self, cache_path: Path) -> Optional[Mapping[object, object]]:
        """Read the cache file's JSON object, or None when absent or damaged."""
        if not cache_path.exists():
            return None
        try:
            parsed = json.loads(cache_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        return parsed if isinstance(parsed, dict) else None

    def _decode_entries(
        self, parsed: Mapping[object, object]
    ) -> Optional[dict[str, CachedWebContent]]:
        """Decode every stored outcome, or None when any entry is malformed.

        Damage is all-or-nothing: one unreadable entry leaves no trustworthy map,
        so the whole session reads as empty rather than as partially cached.
        """
        entries: dict[str, CachedWebContent] = {}
        for key, value in parsed.items():
            if not isinstance(key, str):
                return None
            record = self._decode_record(value)
            if record is None:
                return None
            entries[key] = record
        return entries

    def _decode_record(self, value: object) -> Optional[CachedWebContent]:
        """Read one stored value as an outcome record, or None when malformed.

        A plain string is a body written before records existed, so an in-flight
        session keeps its cache across the upgrade. Anything else must be a
        single-key record carrying a string value; a blank failure reason states
        nothing, so it counts as damage rather than as a recorded outcome.
        """
        if isinstance(value, str):
            return CachedWebContent.of_body(value)
        if not isinstance(value, dict):
            return None
        if set(value) == {_BODY_KEY}:
            return self._decode_body_record(value[_BODY_KEY])
        if set(value) == {_FAILURE_KEY}:
            return self._decode_failure_record(value[_FAILURE_KEY])
        if set(value) == {_IMAGE_KEY}:
            return self._decode_image_record(value[_IMAGE_KEY])
        return None

    def _decode_body_record(self, body: object) -> Optional[CachedWebContent]:
        """Read a stored body back as its outcome, or None when not text."""
        return CachedWebContent.of_body(body) if isinstance(body, str) else None

    def _decode_failure_record(self, reason: object) -> Optional[CachedWebContent]:
        """Read a stored failure reason as its outcome, or None when it states nothing."""
        if not isinstance(reason, str) or not reason.strip():
            return None
        return CachedWebContent.of_failure(reason)

    def _encode_record(self, record: CachedWebContent) -> dict[str, object]:
        """Render one outcome record as its single-key on-disk shape."""
        if record.is_failure:
            return {_FAILURE_KEY: record.failure_reason}
        if record.is_image:
            return {
                _IMAGE_KEY: {
                    _MEDIA_TYPE_KEY: record.image_media_type,
                    _PAYLOAD_KEY: base64.b64encode(record.image_payload).decode(
                        "ascii"
                    ),
                }
            }
        return {_BODY_KEY: record.body}

    def _decode_image_record(self, value: object) -> Optional[CachedWebContent]:
        """Read a stored image payload back as its outcome, or None when malformed.

        The payload is base64 text on disk, so damage includes a non-string
        payload, one that will not decode, or an empty image; each reads as
        damage rather than as an outcome carrying no inspectable image.
        """
        if not isinstance(value, dict) or set(value) != {
            _MEDIA_TYPE_KEY,
            _PAYLOAD_KEY,
        }:
            return None
        media_type = value[_MEDIA_TYPE_KEY]
        payload = value[_PAYLOAD_KEY]
        if not isinstance(media_type, str) or not media_type.strip():
            return None
        if not isinstance(payload, str):
            return None
        try:
            decoded = base64.b64decode(payload, validate=True)
        except ValueError:
            return None
        if not decoded:
            return None
        return CachedWebContent.of_image(media_type, decoded)

    def _discard_temp_file(self, temp_path: Path) -> None:
        """Remove a partial write, reporting a failure instead of hiding it."""
        try:
            temp_path.unlink(missing_ok=True)
        except OSError:
            logger.warning(
                "Could not remove the partial cache temp file %s.",
                temp_path,
                exc_info=True,
            )
