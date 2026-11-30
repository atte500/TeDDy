"""Measure the dead-socket path: connection counts and whether a window recovers.

Every earlier probe used a server that *answers* 500. The slice's actual failure
is different: after an idle sleep the process holds a socket that is dead, so the
first attempt fails at the transport level with no status code at all. This probe
replaces the HTTP server with a raw socket listener, so it can count connection
attempts on that path, and it can start answering a valid completion after a
delay, which is the only way to prove a window-bounded loop *recovers* instead of
merely exhausting.

Two questions it answers:

1. How many connections one ``litellm.completion`` call spends on a dead socket,
   and therefore how many the uncoupled window loop spends per outer attempt.
2. Whether the openai SDK's own retry loop alone survives a network that returns
   after 5 s. If it does, the outer window is redundant; if it does not, the
   window is the reason the run completes on its own.

Run: uv run python spikes/prototypes/retry-window/dead_socket_probe.py
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

MODEL = "openai/gpt-4o-mini"
API_KEY = "sk-probe-key"  # pragma: allowlist secret
RETRY_WINDOW_SECONDS = 30.0
BACKOFF_CAP_SECONDS = 5.0
MINIMUM_USEFUL_DELAY_SECONDS = 0.5
RECOVERY_DELAY_SECONDS = 5.0

SUCCESS_BODY = json.dumps(
    {
        "id": "chatcmpl-probe",
        "object": "chat.completion",
        "created": 0,
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "recovered"},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
    }
).encode("utf-8")

TRANSPORT_ERROR_NAMES = frozenset(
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


class DeadSocketServer:
    """Accepts TCP connections, dropping them until recovery, then answering."""

    def __init__(self, recover_after: Optional[float]) -> None:
        self._recover_after = recover_after
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(32)
        self._sock.settimeout(0.2)
        self._lock = threading.Lock()
        self._count = 0
        self._first_at: Optional[float] = None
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
                if self._first_at is None:
                    self._first_at = time.monotonic()
                first_at = self._first_at
            recovered = (
                self._recover_after is not None
                and (time.monotonic() - first_at) >= self._recover_after
            )
            try:
                if recovered:
                    self._answer(conn)
            except OSError:
                pass
            finally:
                conn.close()

    @staticmethod
    def _answer(conn: socket.socket) -> None:
        conn.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data:
            chunk = conn.recv(4096)
            if not chunk:
                return
            data += chunk
        head, _, body = data.partition(b"\r\n\r\n")
        length = 0
        for line in head.split(b"\r\n"):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":", 1)[1].strip() or 0)
        while len(body) < length:
            chunk = conn.recv(4096)
            if not chunk:
                break
            body += chunk
        response = (
            b"HTTP/1.1 200 OK\r\n"
            b"Content-Type: application/json\r\n"
            b"Content-Length: "
            + str(len(SUCCESS_BODY)).encode("ascii")
            + b"\r\nConnection: close\r\n\r\n"
            + SUCCESS_BODY
        )
        conn.sendall(response)


def _base_kwargs(port: int) -> Dict[str, Any]:
    """Builds the completion call shared by both worker modes."""
    return {
        "model": MODEL,
        "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": API_KEY,
        "timeout": 10,
        "messages": [{"role": "user", "content": "probe"}],
    }


def _is_transient(error: Exception) -> bool:
    """Classifies a failure the way the slice's predicate proposes."""
    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status in (408, 409, 429) or status >= 500
    return type(error).__name__ in TRANSPORT_ERROR_NAMES


def run_inner(port: int, params: Dict[str, Any]) -> int:
    """Issues exactly one litellm.completion call against the dead socket."""
    import litellm

    kwargs = _base_kwargs(port)
    kwargs.update(params)
    started = time.monotonic()
    try:
        litellm.completion(**kwargs)
    except Exception as exc:  # the dead socket is the expected outcome
        print(f"WORKER_OUTCOME FAIL {type(exc).__name__}: {str(exc)[:90]}", flush=True)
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
        except Exception as exc:  # a dead socket is the expected outcome
            outcome = f"{type(exc).__name__}: {str(exc)[:90]}"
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
                time.sleep(MINIMUM_USEFUL_DELAY_SECONDS)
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


ARMS: List[Tuple[str, str, Dict[str, Any], Optional[float]]] = [
    ("dead socket | inner call | max_retries=0", "--inner", {"max_retries": 0}, None),
    ("dead socket | inner call | max_retries=3", "--inner", {"max_retries": 3}, None),
    ("dead socket | inner call | key absent", "--inner", {}, None),
    ("dead socket | window loop | max_retries=0", "--window", {"max_retries": 0}, None),
    ("dead socket | window loop | max_retries=3", "--window", {"max_retries": 3}, None),
    ("dead socket | window loop | key absent", "--window", {}, None),
    (
        "recovers at 5s | inner call | max_retries=3",
        "--inner",
        {"max_retries": 3},
        RECOVERY_DELAY_SECONDS,
    ),
    (
        "recovers at 5s | window loop | max_retries=0",
        "--window",
        {"max_retries": 0},
        RECOVERY_DELAY_SECONDS,
    ),
    (
        "recovers at 5s | window loop | max_retries=3",
        "--window",
        {"max_retries": 3},
        RECOVERY_DELAY_SECONDS,
    ),
]


def main() -> int:
    if "--worker" in sys.argv:
        index = sys.argv.index("--worker")
        return run_worker(
            int(sys.argv[index + 1]), sys.argv[index + 2], sys.argv[index + 3]
        )

    from openai._constants import (
        DEFAULT_MAX_RETRIES,
        INITIAL_RETRY_DELAY,
        MAX_RETRY_DELAY,
    )

    print(
        f"openai constants: DEFAULT_MAX_RETRIES={DEFAULT_MAX_RETRIES} "
        f"INITIAL_RETRY_DELAY={INITIAL_RETRY_DELAY} MAX_RETRY_DELAY={MAX_RETRY_DELAY}"
    )
    print(
        f"outer window {RETRY_WINDOW_SECONDS:.0f}s, recovery delay "
        f"{RECOVERY_DELAY_SECONDS:.0f}s\n"
    )

    results: List[Tuple[str, int, str, str, str]] = []
    for label, mode, params, recover_after in ARMS:
        server = DeadSocketServer(recover_after)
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
        elapsed = "-"
        outcome = "-"
        for line in completed.stdout.splitlines():
            if line.startswith("WORKER_ATTEMPTS"):
                attempts = line.split()[1]
            elif line.startswith("WORKER_ELAPSED"):
                elapsed = line.split()[1]
            elif line.startswith("WORKER_OUTCOME"):
                outcome = line.split(" ", 1)[1] if " " in line else "-"
        results.append((label, connections, attempts, elapsed, outcome))
        print(f"=== {label} ===")
        print(f"connections: {connections}")
        print(f"outer attempts: {attempts}")
        print(f"elapsed: {elapsed}s")
        print(outcome)
        if completed.returncode != 0:
            print(f"worker exit {completed.returncode}")
            print(completed.stderr[-600:])
        print()

    print("=== summary ===")
    for label, connections, attempts, elapsed, outcome in results:
        verdict = "RECOVERED" if outcome.startswith("SUCCESS") else "FAILED"
        print(
            f"  {label:<42} conn={connections:<3} attempts={attempts:<3} "
            f"{elapsed:>6}s {verdict}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
