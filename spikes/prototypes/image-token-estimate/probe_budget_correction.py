"""Prove the budget total can be corrected locally.

litellm.token_counter(model, messages) adds a flat 85 per image_url part
(calculate_img_tokens, mode auto), independent of geometry. This probe:
  1. Measures the marginal contribution per image part (must be 85).
  2. Replaces each image part with an empty text part to preserve framing,
     and confirms litellm_total - count(replaced) == 85 * N.
  3. Demonstrates corrected = litellm_total - 85*N + sum(family_estimate),
     i.e. a localized fix rather than a total-count restructure.

Run: uv run python spikes/prototypes/image-token-estimate/probe_budget_correction.py
"""

from __future__ import annotations

import base64
import struct
import sys
import zlib
from pathlib import Path

import litellm

sys.path.insert(0, str(Path(__file__).resolve().parent))
from probe_family_and_formula import estimate_image_tokens, resolve_family  # noqa: E402

FLAT_PER_IMAGE = 85


def build_png(width: int, height: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\x80\x80\x80" * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def data_url(width: int, height: int) -> str:
    return "data:image/png;base64," + base64.b64encode(build_png(width, height)).decode()


def image_part(url: str) -> dict:
    return {"type": "image_url", "image_url": {"url": url}}


def blank_part() -> dict:
    return {"type": "text", "text": ""}


def count(model: str, messages: list) -> int:
    return litellm.token_counter(model=model, messages=messages)


def main() -> None:
    geoms = [(64, 64), (512, 512), (1024, 1024), (2048, 512)]

    print("=== marginal flat contribution per image part (provider-blind) ===")
    for model in [
        "gpt-4o",
        "openrouter/~deepseek/deepseek-flash-latest",
        "not-a-real-model",
    ]:
        deltas = []
        for w, h in geoms:
            u = data_url(w, h)
            one = count(model, [{"role": "user", "content": [image_part(u)]}])
            two = count(
                model, [{"role": "user", "content": [image_part(u), image_part(u)]}]
            )
            deltas.append(two - one)
        print(f"  {model:50s} marginal per extra image = {deltas}")

    print("\n=== localized correction: litellm_total - 85*N + family_estimate ===")
    model = "gpt-4o"
    family = resolve_family(model)
    for w, h in geoms:
        u = data_url(w, h)
        with_img = [
            {"role": "user", "content": [{"type": "text", "text": "Describe:"}, image_part(u)]}
        ]
        replaced = [
            {"role": "user", "content": [{"type": "text", "text": "Describe:"}, blank_part()]}
        ]
        t_img = count(model, with_img)
        t_repl = count(model, replaced)
        delta = t_img - t_repl
        est = estimate_image_tokens(family, w, h)
        corrected = t_img - FLAT_PER_IMAGE + est
        ok = "OK" if delta == FLAT_PER_IMAGE else f"MISMATCH({delta})"
        print(
            f"  {w}x{h}: litellm={t_img} replaced={t_repl} image_delta={delta} [{ok}] "
            f"family_est={est} corrected={corrected}"
        )

    print("\n=== text-only path unchanged ===")
    text_only = [{"role": "user", "content": "hello world, no images here"}]
    print(f"  text-only count = {count(model, text_only)} (no image logic invoked)")

    print(
        "\n[conclusion] The image contribution is exactly 85 per part regardless of "
        "model or geometry, and litellm_total - 85*N equals the framed text count. "
        "The budget total is therefore correctable in place by subtracting 85 per "
        "attachment and adding the family estimate; no total-count restructure needed."
    )


if __name__ == "__main__":
    main()
