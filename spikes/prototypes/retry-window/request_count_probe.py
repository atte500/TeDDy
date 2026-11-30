"""Count real HTTP requests per litellm.completion call on the openai chat path.

The server always answers 500 with an OpenAI-shaped error body, so the only
variable is which retry knob the caller sets. Each variant runs in a fresh
subprocess because litellm caches the OpenAI client and carries module-level
retry state, both of which would leak a previous variant's setting into the
next measurement.

Run: uv run python spikes/prototypes/retry-window/request_count_probe.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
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

VARIANTS: List[Tuple[str, Dict[str, Any]]] = [
    ("max_retries=0", {"max_retries": 0}),
    ("max_retries=1", {"max_retries": 1}),
    ("max_retries=3", {"max_retries": 3}),
    ("max_retries absent (library default)", {}),
    ("num_retries=3 only (litellm loop)", {"num_retries": 3}),
    ("max_retries=3 and num_retries=0", {"max_retries": 3, "num_retries": 0}),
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


def run_worker(port: int, params: Dict[str, Any]) -> int:
    """Issues exactly one litellm.completion call against the probe server."""
    import litellm

    kwargs: Dict[str, Any] = {
        "model": MODEL,
        "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": API_KEY,
        "timeout": 5,
        "messages": [{"role": "user", "content": "probe"}],
    }
    kwargs.update(params)
    try:
        litellm.completion(**kwargs)
    except Exception as exc:  # the 500 is the expected outcome, not a fault
        print(f"WORKER_ERROR {type(exc).__name__}: {str(exc)[:200]}", flush=True)
    else:
        print("WORKER_OK unexpected success", flush=True)
    return 0


def main() -> int:
    if "--worker" in sys.argv:
        index = sys.argv.index("--worker")
        return run_worker(int(sys.argv[index + 1]), json.loads(sys.argv[index + 2]))

    counter = RequestCounter()
    server = start_server(counter)
    port = int(server.server_address[1])
    print(f"probe server on http://127.0.0.1:{port} (always answers 500)\n")

    results: List[Tuple[str, int]] = []
    for label, params in VARIANTS:
        before = counter.read()
        completed = subprocess.run(
            [sys.executable, __file__, "--worker", str(port), json.dumps(params)],
            capture_output=True,
            text=True,
            timeout=180,
        )
        requests = counter.read() - before
        results.append((label, requests))
        print(f"=== {label} ===")
        print(f"requests: {requests}")
        for line in completed.stdout.splitlines():
            if line.startswith("WORKER_"):
                print(line)
        if completed.returncode != 0:
            print(f"worker exit {completed.returncode}")
            print(completed.stderr[-600:])
        print()

    print("=== summary: FCC = litellm.completion calls, R = HTTP requests ===")
    for label, requests in results:
        print(f"  {label:<38} FCC=1  R={requests}")

    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
