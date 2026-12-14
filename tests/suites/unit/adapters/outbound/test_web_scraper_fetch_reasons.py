"""Per-cause fetch-failure reasons for ``WebScraperAdapter``.

Contract under test: when the User-Agent rotation and the trafilatura fallback
both leave a URL unanswered, ``get_content`` raises ``WebContentFetchError``
whose reason begins with the URL host and names the most informative cause —
an origin status, a proxy refusal, a timeout, or a connection failure. An
answered 2xx stops the rotation even when its body is empty, and a fetched page
with no extractable text still returns ``""``.
"""

import pytest
import requests

from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter
from teddy_executor.core.domain.models.exceptions import WebContentFetchError

URL = "https://example.com/page"
HOST = "example.com"


class _Response:
    """A minimal requests response double for the rotation.

    A real ``requests.Response`` exposes ``.content`` (bytes) beside ``.text``,
    and the fetch edge sniffs the raw bytes before extraction, so the double
    mirrors ``.text`` as its UTF-8 bytes.
    """

    def __init__(self, text, status_code, reason=""):
        self.text = text
        self.content = text.encode("utf-8")
        self.status_code = status_code
        self.reason = reason

    def raise_for_status(self):
        if 400 <= self.status_code < 600:
            raise requests.exceptions.HTTPError(
                f"Error {self.status_code}", response=self
            )


class _RetryConfig:
    """Serves a one-attempt retry budget so no backoff sleep is reached."""

    def get_setting(self, key, default=None):
        if key == "research.max_scraper_retries":
            return 1
        return default


class _FakeTrafilatura:
    """Stand-in for the trafilatura module recording fetch and extract calls."""

    def __init__(self, fetch_url_result=None, extract_result=None):
        self._fetch_url_result = fetch_url_result
        self._extract_result = extract_result
        self.fetch_url_calls = 0
        self.extract_calls = 0

    def fetch_url(self, url):
        self.fetch_url_calls += 1
        return self._fetch_url_result

    def extract(self, *args, **kwargs):
        self.extract_calls += 1
        return self._extract_result


class _ScriptedAdapter(WebScraperAdapter):
    """Adapter whose trafilatura dependency is the injected fake."""

    def __init__(self, fake):
        super().__init__(config_service=_RetryConfig())
        self._fake = fake

    def _get_trafilatura(self):
        return self._fake


def _install_get(monkeypatch, behaviors):
    """Replace ``requests.get`` with a scripted, call-recording double.

    A single behavior replays for every attempt; a list is consumed in order and
    its last entry repeats, so a mixed-cause case can script per-attempt answers.
    """
    calls = []

    def fake_get(url, **kwargs):
        calls.append(url)
        behavior = behaviors[min(len(calls) - 1, len(behaviors) - 1)]
        if isinstance(behavior, Exception):
            raise behavior
        return behavior

    monkeypatch.setattr(requests, "get", fake_get)
    return calls


def _adapter(monkeypatch, behaviors, *, fetch_url_result=None, extract_result=None):
    fake = _FakeTrafilatura(
        fetch_url_result=fetch_url_result, extract_result=extract_result
    )
    calls = _install_get(monkeypatch, behaviors)
    return _ScriptedAdapter(fake), calls, fake


def test_connection_refusal_raises_a_host_prefixed_error(monkeypatch):
    adapter, _, fake = _adapter(
        monkeypatch, [requests.exceptions.ConnectionError("connection refused")]
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content(URL)

    reason = str(excinfo.value)
    assert reason.startswith(HOST)
    assert "connect" in reason.lower()
    assert excinfo.value.url == URL
    assert fake.fetch_url_calls == 1, (
        "a connection refusal is soft, so the trafilatura fallback is tried once"
    )


def test_proxy_refusal_names_the_proxy(monkeypatch):
    adapter, _, _ = _adapter(
        monkeypatch, [requests.exceptions.ProxyError("proxy refused the request")]
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content(URL)

    reason = str(excinfo.value)
    assert reason.startswith(HOST)
    assert "proxy" in reason.lower()


def test_timeout_is_reported_as_a_timeout(monkeypatch):
    adapter, _, _ = _adapter(monkeypatch, [requests.exceptions.Timeout("timed out")])

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content(URL)

    reason = str(excinfo.value)
    assert reason.startswith(HOST)
    assert "timed out" in reason.lower()


def test_origin_status_reported_when_every_agent_gets_503(monkeypatch):
    adapter, _, fake = _adapter(
        monkeypatch, [_Response("err", 503, "Service Unavailable")]
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content(URL)

    reason = str(excinfo.value)
    assert reason.startswith(HOST)
    assert "503" in reason
    assert fake.fetch_url_calls == 0, (
        "an exhausted retryable origin status suppresses the fallback fetch, "
        "keeping the attempt count unchanged"
    )


def test_mixed_causes_prefer_the_origin_status(monkeypatch):
    connection = requests.exceptions.ConnectionError("connection refused")
    adapter, _, _ = _adapter(monkeypatch, [connection, _Response("err", 503)])

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content(URL)

    reason = str(excinfo.value)
    assert reason.startswith(HOST)
    assert "503" in reason


def test_fallback_recovers_a_403_with_extracted_text(monkeypatch):
    adapter, _, _ = _adapter(
        monkeypatch,
        [_Response("Forbidden", 403)],
        fetch_url_result="<html><body>fallback body</body></html>",
        extract_result="fallback text",
    )

    result = adapter.get_content(URL)

    assert result == "fallback text"


def test_answered_empty_2xx_stops_the_rotation(monkeypatch):
    adapter, calls, fake = _adapter(
        monkeypatch,
        [_Response("", 200)],
        fetch_url_result="<html>should not be fetched</html>",
    )

    result = adapter.get_content(URL)

    assert result == ""
    assert len(calls) == 1, (
        "an answered 2xx stops the User-Agent rotation even when its body is empty"
    )
    assert fake.fetch_url_calls == 0


def test_answered_2xx_with_no_extractable_text_returns_empty(monkeypatch):
    adapter, calls, _ = _adapter(
        monkeypatch,
        [_Response("<html><body></body></html>", 200)],
        extract_result=None,
    )

    result = adapter.get_content(URL)

    assert result == ""
    assert len(calls) == 1


def test_pre_connection_failure_names_the_exception_type(monkeypatch):
    """A request that never connected names its own type, not a network fault.

    A malformed URL raises inside ``requests`` before a socket opens, so the
    reason states the exception type rather than claiming a connection failure
    the operator cannot act on, and the fallback is never attempted.
    """
    adapter, _, fake = _adapter(
        monkeypatch,
        [requests.exceptions.MissingSchema("Invalid URL 'nope': No scheme supplied")],
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content("nope")

    reason = str(excinfo.value)
    assert "MissingSchema" in reason
    assert "connection failed" not in reason.lower()
    assert fake.fetch_url_calls == 0, (
        "a request rejected before connecting cannot be recovered by the fallback"
    )


def test_reason_does_not_echo_url_credentials(monkeypatch):
    """The failure marker never leaks a URL's userinfo or query string.

    ``requests`` exceptions often repeat the request URL, so the adapter scrubs
    the URL's userinfo and query from the detail before it reaches the payload.
    """
    secret_url = "https://user:pass@example.com/page?token=supersecret"  # pragma: allowlist secret
    adapter, _, _ = _adapter(
        monkeypatch,
        [
            requests.exceptions.ConnectionError(
                "Max retries exceeded with url: /page?token=supersecret "
                "(user:pass@example.com)"
            )
        ],
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        adapter.get_content(secret_url)

    reason = str(excinfo.value)
    assert reason.startswith("example.com")
    assert "supersecret" not in reason
    assert "user:pass" not in reason
