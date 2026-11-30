"""Measure whether a forwarded retry loop lets one attempt consume the window.

``dead_socket_probe`` measured a socket that refuses connections, where a
forwarded ``max_retries`` costs nothing and shortens recovery. A socket killed by
sleep more often accepts the connection and never answers, so the client waits
out its own ``timeout``. The openai client applies ``timeout`` per HTTP request
and retries a timeout itself, so a forwarded ``max_retries`` multiplies the wall
time of a single outer attempt -- and the window is only consulted between
attempts, which is how a 30 s budget silently becomes 20 minutes at the bundled
``timeout: 300``.

The probe uses ``timeout=2`` and a 10 s window so the multiplication is visible
in seconds instead of quarter hours.

Run: uv run python spikes/prototypes/retry-window/hanging_socket_probe.py
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Tuple

MODEL = "openai/gpt-4o-mini"
API_KEY = "sk-probe-key"  # pragma: allowlist secret
REQUEST_TIMEOUT_SECONDS = 2
RETRY_WINDOW_SECONDS = 10.0
BACKOFF_CAP_SECONDS = 5.0
MINIMUM_USEFUL_DELAY_SECONDS = 0.5

TRANSIENT_TYPE_NAMES = frozenset(
    {
        "APIConnectionError",
        "APITimeoutError",
        "Timeout",
        "ConnectError",
        "ConnectTimeout",
        "ReadTimeout",
        "RemoteProtocolError",
        "TransportError",
        "InternalServerError",
        "ServiceUnavailableError",
        "BadGatewayError",
        "RateLimitError",
    }
)


class HangingServer:
    """Accepts every connection, reads the request, and never answers."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(32)
        self._sock.settimeout(0.2)
        self._lock = threading.Lock()
        self._count = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    @property
    def port(self) -> int:
        return int(self._sock.getsockname()[1])

    def count(self) -> int:
        with self._lock:
            return self._count

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=5)
        self._sock.close()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except OSError:
                continue
            with self._lock:
                self._count += 1
            threading.Thread(target=self._hold, args=(conn,), daemon=True).start()

    def _hold(self, conn: socket.socket) -> None:
        """Swallows the request and keeps the socket open without responding."""
        try:
            conn.settimeout(0.2)
            while not self._stop.is_set():
                try:
                    if not conn.recv(4096):
                        break
                except TimeoutError:
                    continue
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


def _base_kwargs(port: int) -> Dict[str, Any]:
    """Builds the completion call shared by both worker modes."""
    return {
        "model": MODEL,
        "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": API_KEY,
        "timeout": REQUEST_TIMEOUT_SECONDS,
        "messages": [{"role": "user", "content": "probe"}],
    }


def _is_transient(error: Exception) -> bool:
    """Classifies a failure the way the slice's predicate proposes."""
    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status in (408, 409, 429) or status >= 500
    return type(error).__name__ in TRANSIENT_TYPE_NAMES


def run_inner(port: int, params: Dict[str, Any]) -> int:
    """Issues exactly one litellm.completion call against the hanging socket."""
    import litellm

    kwargs = _base_kwargs(port)
    kwargs.update(params)
    started = time.monotonic()
    try:
        litellm.completion(**kwargs)
    except Exception as exc:  # the hang is the expected outcome
        print(f"WORKER_OUTCOME FAIL {type(exc).__name__}: {str(exc)[:80]}", flush=True)
    else:
        print("WORKER_OUTCOME SUCCESS", flush=True)
    print(f"WORKER_ELAPSED {time.monotonic() - started:.2f}", flush=True)
    return 0


def run_window(port: int, params: Dict[str, Any]) -> int:
    """Runs one window-bounded loop that forwards the retry key untouched."""
    import litellm

    kwargs = _base_kwargs(port)
    kwargs.update(params)
    started = time.monotonic()
    attempts = 0
    outcome = "no attempt"

    while attempts == 0 or (time.monotonic() - started) < RETRY_WINDOW_SECONDS:
        attempts += 1
        try:
            litellm.completion(**kwargs)
        except Exception as exc:  # a hang is the expected outcome
            outcome = f"{type(exc).__name__}: {str(exc)[:80]}"
            if not _is_transient(exc):
                outcome = f"NON-TRANSIENT {outcome}"
                break
            remaining = RETRY_WINDOW_SECONDS - (time.monotonic() - started)
            backoff = min(
                MINIMUM_USEFUL_DELAY_SECONDS * (2 ** (attempts - 1)), BACKOFF_CAP_SECONDS
            )
            if remaining > 0:
                time.sleep(max(MINIMUM_USEFUL_DELAY_SECONDS, min(backoff, remaining)))
            else:
                break
        else:
            print(f"WORKER_ATTEMPTS {attempts}", flush=True)
            print("WORKER_OUTCOME SUCCESS", flush=True)
            print(f"WORKER_ELAPSED {time.monotonic() - started:.2f}", flush=True)
            return 0

    print(f"WORKER_ATTEMPTS {attempts}", flush=True)
    print(f"WORKER_OUTCOME FAIL {outcome}", flush=True)
    print(f"WORKER_ELAPSED {time.monotonic() - started:.2f}", flush=True)
    return 0


def run_worker(port: int, mode: str, payload: str) -> int:
    """Dispatches one isolated worker run."""
    params = json.loads(payload)
    if mode == "--inner":
        return run_inner(port, params)
    return run_window(port, params)


ARMS: List[Tuple[str, str, Dict[str, Any]]] = [
    ("hang | inner call | max_retries=0", "--inner", {"max_retries": 0}),
    ("hang | inner call | max_retries=3", "--inner", {"max_retries": 3}),
    ("hang | window loop | max_retries=0", "--window", {"max_retries": 0}),
    ("hang | window loop | max_retries=3", "--window", {"max_retries": 3}),
]


def main() -> int:
    if "--worker" in sys.argv:
        index = sys.argv.index("--worker")
        return run_worker(
            int(sys.argv[index + 1]), sys.argv[index + 2], sys.argv[index + 3]
        )

    print(
        f"per-request timeout {REQUEST_TIMEOUT_SECONDS}s, "
        f"outer window {RETRY_WINDOW_SECONDS:.0f}s\n"
    )

    results: List[Tuple[str, int, str, float, str]] = []
    for label, mode, params in ARMS:
        server = HangingServer()
        completed = subprocess.run(
            [
                sys.executable,
                __file__,
                "--worker",
                str(server.port),
                mode,
                json.dumps(params),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
        connections = server.count()
        server.stop()

        attempts = "-"
        elapsed_value = 0.0
        outcome = "-"
        for line in completed.stdout.splitlines():
            if line.startswith("WORKER_ATTEMPTS"):
                attempts = line.split()[1]
            elif line.startswith("WORKER_ELAPSED"):
                elapsed_value = float(line.split()[1])
            elif line.startswith("WORKER_OUTCOME"):
                outcome = line.split(" ", 1)[1] if " " in line else "-"
        results.append((label, connections, attempts, elapsed_value, outcome))
        print(f"=== {label} ===")
        print(f"connections: {connections}")
        print(f"outer attempts: {attempts}")
        print(f"elapsed: {elapsed_value:.2f}s")
        print(outcome)
        if completed.returncode != 0:
            print(f"worker exit {completed.returncode}")
            print(completed.stderr[-600:])
        print()

    print("=== summary: one hanging socket, per-request timeout 2s ===")
    for label, connections, attempts, elapsed_value, outcome in results:
        overrun = ""
        if "window loop" in label and elapsed_value > RETRY_WINDOW_SECONDS:
            overrun = f" OVERRUN +{elapsed_value - RETRY_WINDOW_SECONDS:.1f}s"
        print(
            f"  {label:<38} conn={connections:<2} attempts={attempts:<2} "
            f"{elapsed_value:>6.2f}s{overrun}"
        )

    print(
        "\n=== scaled to the bundled llm.timeout: 300s ===\n"
        "  one outer attempt at max_retries=3 can consume up to "
        "4 x 300s + backoff = ~1200s"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
