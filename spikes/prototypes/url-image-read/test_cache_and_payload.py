"""Prototype: prove an image outcome survives the cache and reaches the request.

Run under the automated test runner:
    uv run pytest spikes/prototypes/url-image-read/ -q

Resolves the [Technical] contract-widening unknown and the cache/blank-body
collision for url-image-read:

1. The real CachedWebContent has no third outcome, and the real adapter reads an
   image-shaped record as damage (empty cache), so both must be extended.
2. A replica record that adds an image outcome round-trips through the same
   atomic JSON shape with its bytes intact.
3. The blank-body healing check must branch on the outcome type, or an image
   record would be re-fetched every turn.
4. The planning content builder can source a URL attachment's bytes from the
   cache and place `detail` inside the `image_url` object.
5. The context renderer names a URL image and collects its attachment in one pass.
6. The reviewer preview reads the fetch result as `str`, so a widened outcome
   cannot be consumed unchanged.
"""

import base64
import json

import pytest

from teddy_executor.adapters.outbound.web_content_cache_adapter import (
    WebContentCacheAdapter,
)
from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
    image_request_label,
    to_data_url,
)


PNG_1X1 = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
URL = "https://example.com/iu/?file=.jpg"


def test_real_dto_has_no_image_outcome():
    # CachedWebContent states exactly body xor failure; a neither-set record is
    # rejected by __post_init__, so a body-less image outcome cannot exist today.
    with pytest.raises(AssertionError):
        CachedWebContent()


def test_real_adapter_reads_an_image_record_as_damage(tmp_path):
    adapter = WebContentCacheAdapter()
    record = {"image": {"media_type": "image/png", "payload": "AAAA"}}
    (tmp_path / WebContentCacheAdapter.CACHE_FILENAME).write_text(
        json.dumps({URL: record}), encoding="utf-8"
    )
    # The adapter only knows {body} and {failure}, so the whole cache reads empty.
    assert adapter.load_entries(str(tmp_path)) == {}


class Outcome:
    """A replica of the widened fetch result: a body, a failure, or an image."""

    def __init__(self, *, body=None, failure=None, image=None):
        self.body = body
        self.failure = failure
        self.image = image  # tuple: (media_type: str, payload: bytes)


def encode(record):
    """Replica of the adapter's encode, extended with an image branch."""
    if record.image is not None:
        media_type, payload = record.image
        return {
            "image": {
                "media_type": media_type,
                "payload": base64.b64encode(payload).decode("ascii"),
            }
        }
    if record.failure is not None:
        return {"failure": record.failure}
    return {"body": record.body}


def decode(value):
    """Replica of the adapter's decode, extended with an image branch."""
    if set(value) == {"image"}:
        image = value["image"]
        return Outcome(image=(image["media_type"], base64.b64decode(image["payload"])))
    if set(value) == {"failure"}:
        return Outcome(failure=value["failure"])
    return Outcome(body=value["body"])


def serves_no_content(record):
    """Replica of WebContentService._serves_no_content branching on outcome type."""
    if record.failure is not None:
        return False
    if record.image is not None:
        return False  # an image has no text to strip; never re-fetch it
    return not record.body.strip()


def test_replica_image_record_round_trips_with_bytes_intact(tmp_path):
    original = Outcome(image=("image/png", PNG_1X1))
    path = tmp_path / ".web_cache.json"
    path.write_text(json.dumps({URL: encode(original)}), encoding="utf-8")

    stored = json.loads(path.read_text(encoding="utf-8"))
    restored = decode(stored[URL])

    assert restored.image[0] == "image/png"
    assert restored.image[1] == PNG_1X1  # bytes survive base64 + JSON


def test_blank_body_healing_must_branch_on_the_outcome_type():
    assert serves_no_content(Outcome(body="   ")) is True  # blank text re-fetched
    assert serves_no_content(Outcome(image=("image/png", PNG_1X1))) is False
    assert serves_no_content(Outcome(failure="host: HTTP 404")) is False


def build_user_content(full_context, attachments, image_bytes, detail=""):
    """Replica of PlanningService._build_user_content sourcing URL bytes from cache."""
    if not attachments:
        return full_context
    content = [{"type": "text", "text": full_context}]
    for attachment in attachments:
        data = image_bytes[attachment.path]
        content.append({"type": "text", "text": image_request_label(attachment)})
        image_url = {"url": to_data_url(attachment.media_type, data)}
        if detail:
            image_url["detail"] = detail
        content.append({"type": "image_url", "image_url": image_url})
    return content


def test_content_part_carries_detail_inside_the_image_url_object():
    attachment = build_image_attachment(URL, PNG_1X1)
    content = build_user_content("context", [attachment], {URL: PNG_1X1}, detail="low")

    label = content[1]
    image_part = content[2]
    assert label["type"] == "text"
    assert label["text"].startswith(URL)
    assert image_part["type"] == "image_url"
    assert image_part["image_url"]["url"].startswith("data:image/png;base64,")
    assert image_part["image_url"]["detail"] == "low"
    # detail must not leak to the completion-level part.
    assert "detail" not in image_part


def test_unset_detail_omits_the_key():
    attachment = build_image_attachment(URL, PNG_1X1)
    content = build_user_content("context", [attachment], {URL: PNG_1X1}, detail="")
    assert "detail" not in content[2]["image_url"]


def test_context_names_a_url_image_and_collects_its_attachment():
    attachment = build_image_attachment(URL, PNG_1X1)

    parts = []
    collected = []
    parts.append("\n---")
    parts.append(f"### [{URL}]({URL})")
    parts.append(f"```\n{image_reference_line(attachment)}\n```")
    collected.append(attachment)

    rendered = "\n".join(parts)
    assert f"### [{URL}]({URL})" in rendered
    assert "--- IMAGE: image/png" in rendered
    assert "1x1" in rendered
    assert attachment.digest in rendered
    assert collected == [attachment]


def test_reviewer_preview_cannot_consume_a_widened_outcome():
    widened = Outcome(image=("image/png", PNG_1X1))
    # The preview does `content.strip()` and writes the result to a .md file.
    with pytest.raises(AttributeError):
        widened.strip()
    # A migration must render image_reference_line(attachment) as text instead.
    attachment = build_image_attachment(URL, PNG_1X1)
    preview_text = image_reference_line(attachment)
    assert preview_text.startswith("--- IMAGE: image/png")
