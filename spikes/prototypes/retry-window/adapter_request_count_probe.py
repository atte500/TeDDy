"""Measure the Teddy adapter's real HTTP request count, not only litellm's own loop.

The first probe showed that one ``litellm.completion`` call issues
``max_retries + 1`` HTTP requests on the openai chat path. The adapter reads that
same key as its own attempt count, so the end-to-end count is the product of the
two loops, and that product is what the retry budget actually pays for. This
probe drives ``LiteLLMAdapter.get_completion`` against the same counting server
and reports requests, elapsed wall time, and the surfaced error per variant. It
also replays the ``num_retries`` variant with a full traceback, because that knob
produced 4 requests and then a missing-``tenacity`` failure.

Run: uv run python spikes/prototypes/retry-window/adapter_request_count_probe.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Tuple

MODEL = "openai/gpt-4o-mini"
API_KEY = "sk-probe-key"  # pragma: allowlist secret
ERROR_BODY = json.dumps(
    {
        "error": {
            "message": "probe: deliberate server error",
            "type": "server_error",
            "code": 500,
        }
    }
).encode("utf-8")

ADAPTER_VARIANTS: List[Tuple[str, Dict[str, Any]]] = [
    ("llm.max_retries: 3", {"max_retries": 3}),
    ("llm.max_retries absent", {}),
    ("llm.max_retries: 1", {"max_retries": 1}),
    ("llm.max_retries: 0", {"max_retries": 0}),
]


class RequestCounter:
    """Thread-safe POST counter shared with the server thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    def bump(self) -> None:
        with self._lock:
            self._value += 1

    def read(self) -> int:
        with self._lock:
            return self._value


def start_server(counter: RequestCounter) -> ThreadingHTTPServer:
    """Serves a fixed 500 for every POST and counts it."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 - stdlib hook name
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            counter.bump()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(ERROR_BODY)))
            self.end_headers()
            self.wfile.write(ERROR_BODY)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            """Silences the per-request stderr line the stdlib server prints."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class StubConfigService:
    """Minimal IConfigService stand-in exposing one ``llm`` block."""

    def __init__(self, llm_block: Dict[str, Any]) -> None:
        self._llm_block = llm_block

    def get_setting(self, key: str, default: Any = None) -> Any:
        if key == "llm":
            return dict(self._llm_block)
        if key.startswith("llm."):
            return self._llm_block.get(key.split(".", 1)[1], default)
        return default


def run_adapter_worker(port: int, overrides: Dict[str, Any]) -> int:
    """Calls LiteLLMAdapter.get_completion exactly once against the server."""
    from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter

    llm_block: Dict[str, Any] = {
        "model": MODEL,
        "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": API_KEY,
        "timeout": 10,
    }
    llm_block.update(overrides)

    started = time.monotonic()
    try:
        LiteLLMAdapter(StubConfigService(llm_block)).get_completion(
            messages=[{"role": "user", "content": "probe"}]
        )
    except Exception as exc:  # the 500 is the expected outcome, not a fault
        elapsed = time.monotonic() - started
        print(f"WORKER_ERROR {type(exc).__name__}: {str(exc)[:180]}", flush=True)
        print(f"WORKER_ELAPSED {elapsed:.2f}", flush=True)
        return 0
    print(f"WORKER_OK unexpected success after {time.monotonic() - started:.2f}s", flush=True)
    return 0


def run_num_retries_worker(port: int, params: Dict[str, Any]) -> int:
    """Replays the num_retries variant and prints where it fails."""
    import traceback

    import litellm

    kwargs: Dict[str, Any] = {
        "model": MODEL,
        "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": API_KEY,
        "timeout": 10,
        "messages": [{"role": "user", "content": "probe"}],
    }
    kwargs.update(params)
    try:
        litellm.completion(**kwargs)
    except Exception as exc:  # the 500 is the expected outcome, not a fault
        print(f"WORKER_ERROR {type(exc).__name__}: {str(exc)[:180]}", flush=True)
        print("WORKER_TRACEBACK_BEGIN", flush=True)
        print("".join(traceback.format_exception(exc))[-2500:], flush=True)
        print("WORKER_TRACEBACK_END", flush=True)
    else:
        print("WORKER_OK unexpected success", flush=True)
    return 0


def run_worker(port: int, mode: str, payload: str) -> int:
    """Dispatches one isolated worker run."""
    params = json.loads(payload)
    if mode == "--adapter":
        return run_adapter_worker(port, params)
    return run_num_retries_worker(port, params)


def main() -> int:
    if "--worker" in sys.argv:
        index = sys.argv.index("--worker")
        return run_worker(int(sys.argv[index + 1]), sys.argv[index + 2], sys.argv[index + 3])

    counter = RequestCounter()
    server = start_server(counter)
    port = int(server.server_address[1])
    print(f"probe server on http://127.0.0.1:{port} (always answers 500)\n")

    results: List[Tuple[str, int, str]] = []
    for label, overrides in ADAPTER_VARIANTS:
        before = counter.read()
        completed = subprocess.run(
            [sys.executable, __file__, "--worker", str(port), "--adapter", json.dumps(overrides)],
            capture_output=True,
            text=True,
            timeout=300,
        )
        requests = counter.read() - before
        elapsed = "-"
        error = "-"
        for line in completed.stdout.splitlines():
            if line.startswith("WORKER_ELAPSED"):
                elapsed = line.split()[1]
            elif line.startswith("WORKER_ERROR") or line.startswith("WORKER_OK"):
                error = line
        results.append((label, requests, f"{elapsed}s  {error}"))
        print(f"=== {label} ===")
        print(f"requests: {requests}")
        print(f"elapsed: {elapsed}s")
        print(error)
        if completed.returncode != 0:
            print(f"worker exit {completed.returncode}")
            print(completed.stderr[-800:])
        print()

    print("=== num_retries replay ===")
    before = counter.read()
    replay = subprocess.run(
        [sys.executable, __file__, "--worker", str(port), "--num-retries", json.dumps({"num_retries": 3})],
        capture_output=True,
        text=True,
        timeout=300,
    )
    print(f"requests: {counter.read() - before}")
    print(replay.stdout)
    if replay.returncode != 0:
        print(f"worker exit {replay.returncode}")
        print(replay.stderr[-800:])

    print("=== summary: one adapter call against a permanent 500 ===")
    for label, requests, tail in results:
        print(f"  {label:<24} HTTP={requests:<3} {tail}")

    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
