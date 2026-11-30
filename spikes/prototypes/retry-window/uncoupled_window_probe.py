"""Measure what forwarding ``llm.max_retries`` costs inside a window-bounded loop.

The adapter today reads ``llm.max_retries`` as its own attempt ceiling, so the
two retry loops multiply: 12 requests and 12.41 s for a permanent 500 at the
bundled default. Uncoupling removes that multiplication, but it leaves the openai
client's own retry loop running inside every window-bounded attempt. This probe
measures that residual: an outer loop that owns only the 30 s monotonic window
and passes the retry key through untouched, exactly as the pass-through contract
promises.

Run: uv run python spikes/prototypes/retry-window/uncoupled_window_probe.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import Any, Dict, List, Tuple

from request_count_probe import API_KEY, MODEL, RequestCounter, start_server

RETRY_WINDOW_SECONDS = 30.0
BACKOFF_CAP_SECONDS = 5.0
MINIMUM_USEFUL_DELAY_SECONDS = 0.5

TRANSIENT_TYPE_NAMES = frozenset(
    {
        "APIConnectionError",
        "APITimeoutError",
        "Timeout",
        "InternalServerError",
        "ServiceUnavailableError",
        "BadGatewayError",
        "RateLimitError",
    }
)

VARIANTS: List[Tuple[str, Dict[str, Any]]] = [
    ("max_retries=3 forwarded (bundled default)", {"max_retries": 3}),
    ("max_retries absent (SDK default 2)", {}),
    ("max_retries=0 forwarded", {"max_retries": 0}),
]


def _is_transient(error: Exception) -> bool:
    """Classifies a failure the way the slice's predicate does."""
    status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status in (408, 409, 429) or status >= 500
    return type(error).__name__ in TRANSIENT_TYPE_NAMES


def run_worker(port: int, params: Dict[str, Any]) -> int:
    """Runs one window-bounded retry loop against the probe server."""
    import litellm

    kwargs: Dict[str, Any] = {
        "model": MODEL,
        "api_base": f"http://127.0.0.1:{port}/v1",
        "api_key": API_KEY,
        "timeout": 10,
        "messages": [{"role": "user", "content": "probe"}],
    }
    kwargs.update(params)

    started = time.monotonic()
    attempts = 0
    outcome = "no attempt"

    while attempts == 0 or (time.monotonic() - started) < RETRY_WINDOW_SECONDS:
        attempts += 1
        try:
            litellm.completion(**kwargs)
        except Exception as exc:  # the 500 is the expected outcome, not a fault
            outcome = f"{type(exc).__name__}: {str(exc)[:90]}"
            if not _is_transient(exc):
                outcome = f"NON-TRANSIENT {outcome}"
                break
            remaining = RETRY_WINDOW_SECONDS - (time.monotonic() - started)
            backoff = MINIMUM_USEFUL_DELAY_SECONDS * (2 ** (attempts - 1))
            backoff = min(backoff, BACKOFF_CAP_SECONDS)
            if remaining > 0:
                time.sleep(max(MINIMUM_USEFUL_DELAY_SECONDS, min(backoff, remaining)))
            else:
                time.sleep(MINIMUM_USEFUL_DELAY_SECONDS)
        else:
            outcome = "unexpected success"
            break

    print(f"WORKER_ATTEMPTS {attempts}", flush=True)
    print(f"WORKER_ELAPSED {time.monotonic() - started:.2f}", flush=True)
    print(f"WORKER_OUTCOME {outcome}", flush=True)
    return 0


def main() -> int:
    if "--worker" in sys.argv:
        index = sys.argv.index("--worker")
        return run_worker(int(sys.argv[index + 1]), json.loads(sys.argv[index + 2]))

    counter = RequestCounter()
    server = start_server(counter)
    port = int(server.server_address[1])
    print(f"probe server on http://127.0.0.1:{port} (always answers 500)")
    print(f"outer retry window: {RETRY_WINDOW_SECONDS:.0f}s of monotonic time\n")

    results: List[Tuple[str, int, int, str, str]] = []
    for label, params in VARIANTS:
        before = counter.read()
        completed = subprocess.run(
            [sys.executable, __file__, "--worker", str(port), json.dumps(params)],
            capture_output=True,
            text=True,
            timeout=300,
        )
        requests = counter.read() - before
        attempts = 0
        elapsed = "-"
        outcome = "-"
        for line in completed.stdout.splitlines():
            if line.startswith("WORKER_ATTEMPTS"):
                attempts = int(line.split()[1])
            elif line.startswith("WORKER_ELAPSED"):
                elapsed = line.split()[1]
            elif line.startswith("WORKER_OUTCOME"):
                outcome = line.split(" ", 1)[1] if " " in line else "-"
        results.append((label, attempts, requests, f"{elapsed}s", outcome))
        print(f"=== {label} ===")
        print(f"outer attempts: {attempts}")
        print(f"HTTP requests:  {requests}")
        print(f"elapsed:        {elapsed}s")
        print(outcome)
        if completed.returncode != 0:
            print(f"worker exit {completed.returncode}")
            print(completed.stderr[-600:])
        print()

    print("=== summary: one window-bounded loop, permanent 500, 30 s budget ===")
    for label, attempts, requests, elapsed, _outcome in results:
        per_attempt = requests / attempts if attempts else 0
        print(
            f"  {label:<44} attempts={attempts:<3} "
            f"HTTP={requests:<3} ({per_attempt:.1f}/attempt) {elapsed}"
        )

    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
