"""Fetch provider vision docs that the READ action cannot see.

platform.openai.com (redirected from developers.openai.com) and
platform.claude.com render client-side, so READ returns an empty body. This
probe reaches those pages over HTTP with a browser User-Agent, then extracts
readable text with trafilatura (already a project dependency) and prints every
window that mentions WebP. Plain-text ``llms-full.txt`` mirrors are tried too,
because they carry the same guide body with no JavaScript.

Run: uv run python spikes/prototypes/image-inspection/fetch_provider_docs.py
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

CANDIDATES = {
    "openai": [
        "https://platform.openai.com/docs/guides/vision",
        "https://platform.openai.com/docs/guides/vision.md",
        "https://developers.openai.com/api/docs/guides/images-vision",
        "https://developers.openai.com/api/docs/guides/images-vision.md",
        "https://platform.openai.com/llms.txt",
        "https://developers.openai.com/llms.txt",
        "https://developers.openai.com/llms-full.txt",
    ],
    "anthropic": [
        "https://docs.anthropic.com/en/docs/build-with-claude/vision",
        "https://docs.anthropic.com/en/docs/build-with-claude/vision.md",
        "https://docs.claude.com/en/docs/build-with-claude/vision",
        "https://platform.claude.com/docs/en/build-with-claude/vision",
        "https://docs.anthropic.com/llms.txt",
        "https://docs.anthropic.com/llms-full.txt",
        "https://platform.claude.com/llms.txt",
    ],
}


def fetch(url: str) -> tuple[int, bytes]:
    request = urllib.request.Request(
        url, headers={"User-Agent": UA, "Accept": "*/*"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.status, response.read()


def readable_text(raw_text: str) -> str:
    try:
        import trafilatura

        extracted = trafilatura.extract(raw_text)
        if extracted:
            return extracted
    except Exception as exc:  # noqa: BLE001 - probe reports, never raises
        print(f"    trafilatura unavailable: {type(exc).__name__}: {exc}")
    return re.sub(r"<[^>]+>", " ", raw_text)


def windows(
    haystack: str, token: str, limit: int = 3, width: int = 160
) -> list[str]:
    found: list[str] = []
    lowered = haystack.lower()
    needle = token.lower()
    start = 0
    while len(found) < limit:
        index = lowered.find(needle, start)
        if index == -1:
            break
        snippet = haystack[max(0, index - width) : index + width]
        found.append(re.sub(r"\s+", " ", snippet).strip())
        start = index + len(needle)
    return found


def main() -> None:
    for provider, urls in CANDIDATES.items():
        print(f"\n########## {provider} ##########")
        for url in urls:
            try:
                status, raw = fetch(url)
            except urllib.error.HTTPError as exc:
                print(f"\n=== {url} ===\n  HTTP {exc.code}")
                continue
            except Exception as exc:  # noqa: BLE001 - probe reports, never raises
                print(f"\n=== {url} ===\n  fetch failed: {type(exc).__name__}: {exc}")
                continue

            raw_text = raw.decode("utf-8", "ignore")
            text = readable_text(raw_text)
            haystack = text + "\n" + raw_text
            has_webp = "webp" in haystack.lower()
            print(
                f"\n=== {url} ===\n"
                f"  status={status} bytes={len(raw)} "
                f"readable={len(text)} webp_mentioned={has_webp}"
            )
            if has_webp:
                for snippet in windows(haystack, "webp"):
                    print(f"  webp> {snippet}")


if __name__ == "__main__":
    main()
