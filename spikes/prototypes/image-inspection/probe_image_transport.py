"""Empirical probe for the [Harness] Key Unknown in image-inspection.

Question: can interleaved content parts be asserted through one harness
helper, or does the slice need a first-class observer beside ReportParser?

Method: construct a deterministic PNG in code (mirroring pdf_fixture.py),
shape the messages litellm would receive (text prefix, label part, image
part), hand them to FakeLlmClient, then measure how readable the recorded
list is against two candidate assertion shapes.

Run: uv run python spikes/prototypes/image-inspection/probe_image_transport.py
"""

from __future__ import annotations

import base64
import hashlib
import struct
import zlib
import sys
from pathlib import Path
from typing import Any, Dict, List

# Put the project root on sys.path so the real harness double imports when the
# probe runs directly under `uv run python`.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tests.harness.setup.fake_llm_client import FakeLlmClient  # noqa: E402

# --- Deterministic PNG builder (mirrors pdf_fixture.py's approach) -------


def build_minimal_png(width: int = 2, height: int = 2) -> bytes:
    """Return a valid RGB PNG of ``width`` x ``height`` px of solid red.

    Builds signature + IHDR + IDAT + IEND with hand-computed CRCs, so no
    binary fixture is committed and the bytes are accepted by any PNG
    validator (Pillow, browser, vision API).
    """

    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    signature = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    # Each scanline: filter byte (0) + width * 3 RGB bytes.
    raw = b"".join(
        b"\x00" + b"\xff\x00\x00" * width for _ in range(height)
    )
    idat = zlib.compress(raw, level=9)
    return signature + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def assert_png(bytes_: bytes) -> bool:
    """Minimal structural validation: signature, IHDR, IEND present."""
    return (
        bytes_.startswith(b"\x89PNG\r\n\x1a\n")
        and b"IHDR" in bytes_[:33]
        and bytes_.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
    )


# --- Candidate assertion shapes ------------------------------------------


def assert_content_parts(
    messages: List[Dict[str, Any]],
    expected_types: List[str],
) -> None:
    """Candidate single-helper assertion: compare the sequence of part types.

    Walks the last user message's content list, extracts each part's ``type``
    in order, and compares to ``expected_types``. Reports base64 dims only
    (the payload digest) so failures stay readable.
    """
    assert messages, "expected at least one message"
    user = next((m for m in reversed(messages) if m["role"] == "user"), None)
    assert user is not None, "expected a user message"

    content = user["content"]
    assert isinstance(content, list), (
        f"expected content list, got {type(content).__name__}"
    )

    observed = [part.get("type", "?") for part in content]
    assert observed == expected_types, (
        f"content part order mismatch: expected {expected_types}, got {observed}"
    )


def describe_parts(messages: List[Dict[str, Any]]) -> List[str]:
    """Renders each part as a one-line human-readable descriptor."""
    user = next((m for m in reversed(messages) if m["role"] == "user"), None)
    if not user or not isinstance(user["content"], list):
        return ["<no user content list>"]
    out: List[str] = []
    for part in user["content"]:
        kind = part.get("type", "?")
        if kind == "text":
            out.append(f"text: {part['text'][:60]!r}")
        elif kind == "image_url":
            url = part["image_url"]["url"]
            if url.startswith("data:"):
                b64 = url.split(",", 1)[1]
                digest = hashlib.sha256(base64.b64decode(b64)).hexdigest()[:16]
                out.append(f"image_url: data URL, sha256:{digest}…")
            else:
                out.append(f"image_url: {url[:60]}")
        else:
            out.append(f"{kind}: {part}")
    return out


# --- Real harness double (imported, never modified) ---------------------
# FakeLlmClient already records ``messages`` verbatim under
# ``completion_calls``, so the probe drives the real double rather than a copy.


# --- Main demonstration -------------------------------------------------


def main() -> None:
    png = build_minimal_png(width=4, height=3)
    assert assert_png(png), "constructed PNG failed structural validation"
    print(f"[ok] built PNG: {len(png)} bytes, sha256:{hashlib.sha256(png).hexdigest()[:16]}…")

    b64 = base64.b64encode(png).decode("ascii")
    data_url = f"data:image/png;base64,{b64}"

    messages = [
        {"role": "system", "content": "You are a helpful agent."},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "Turn context follows."},
                {"type": "text", "text": "[artifacts/shop.png]"},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]

    fake = FakeLlmClient()
    fake.get_completion(messages)

    recorded = fake.completion_calls[0]["messages"]

    print("\n--- Raw inspection (what a test sees without a helper) ---")
    for i, part in enumerate(recorded[1]["content"]):
        snippet = str(part)[:80]
        print(f"  [{i}] {type(part).__name__}: {snippet}…")

    print("\n--- describe_parts helper output ---")
    for line in describe_parts(recorded):
        print(f"  {line}")

    print("\n--- assert_content_parts single-helper assertion ---")
    assert_content_parts(recorded, expected_types=["text", "text", "image_url"])
    print("  [ok] asserted: text → label → image_url")

    print(
        "\n[conclusion] Raw list is readable only per-part dicts; "
        "the describe_parts + assert_content_parts pair operates directly on "
        "the already-recorded FakeLlmClient.completion_calls value with no "
        "new observer class. But the label (a plain text part) and the "
        "prefix (another text part) are indistinguishable without reading "
        "the dict; an observer that folds parts into typed descriptors "
        "improves readability materially."
    )


if __name__ == "__main__":
    main()
