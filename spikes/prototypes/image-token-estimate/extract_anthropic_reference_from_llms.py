"""Extract Anthropic's exact resize rule and token formula from the full bundle.

The vision page's .md mirror carries the guide prose and the token table but
not the reference code, so the 28x28 patch formula and ``resized_size`` live
only in the full documentation bundle. This probe caches that bundle once and
prints compact windows around each anchor, so later turns never re-download.

Run: uv run python spikes/prototypes/image-token-estimate/extract_anthropic_reference_from_llms.py
"""

from __future__ import annotations

import urllib.request
from pathlib import Path

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
URL = "https://docs.anthropic.com/llms-full.txt"
CACHE = Path(__file__).resolve().parent / ".cache" / "anthropic_llms_full.txt"

# (anchor, chars printed after the anchor, max windows to print)
ANCHORS: list[tuple[str, int, int]] = [
    ("def count_image_tokens", 900, 2),
    ("def resized_size", 1400, 2),
    ("28x28", 500, 2),
    ("max_tokens: int = 1568", 600, 2),
]


def load() -> str:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    if CACHE.exists() and CACHE.stat().st_size > 0:
        print(f"using cache {CACHE} ({CACHE.stat().st_size} bytes)")
        return CACHE.read_text(encoding="utf-8", errors="ignore")

    print(f"downloading {URL} ...")
    request = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=180) as response:
        payload = response.read()
    CACHE.write_bytes(payload)
    print(f"cached {CACHE} ({len(payload)} bytes)")
    return payload.decode("utf-8", "ignore")


def dump(text: str, anchor: str, width: int, limit: int) -> None:
    start = 0
    shown = 0
    while shown < limit:
        index = text.find(anchor, start)
        if index == -1:
            break
        print(f"\n{'=' * 72}\n{anchor} @ {index}\n{'=' * 72}")
        print(text[max(0, index - 300) : index + width])
        start = index + len(anchor)
        shown += 1
    if shown == 0:
        print(f"\n[missing] {anchor}")


def main() -> None:
    text = load()
    print(f"bundle chars={len(text)}")
    for anchor, width, limit in ANCHORS:
        dump(text, anchor, width, limit)


if __name__ == "__main__":
    main()
