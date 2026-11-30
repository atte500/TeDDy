"""Pin how litellm's ``num_retries`` interacts with ``max_retries`` on the chat path.

``request_count_probe`` established that one ``litellm.completion`` call issues
``max_retries + 1`` HTTP requests, but two arms did not fit that model:
``num_retries=3`` alone issued 4 requests and then failed on an absent
``tenacity``, and ``max_retries=3 + num_retries=0`` issued only 1. Both involve a
knob Teddy never sets, so this matrix exists only to record why that knob is not
a lever, with a measured reason instead of a generalisation.

Run: uv run python spikes/prototypes/retry-window/retry_knob_matrix.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from typing import Any, Dict, List, Tuple

from request_count_probe import API_KEY, MODEL, RequestCounter, start_server

VARIANTS: List[Tuple[str, Dict[str, Any]]] = [
    ("control: no retry keys", {}),
    ("max_retries=0", {"max_retries": 0}),
    ("num_retries=0 only", {"num_retries": 0}),
    ("num_retries=3 only", {"num_retries": 3}),
    ("max_retries=3, num_retries=0", {"max_retries": 3, "num_retries": 0}),
    ("max_retries=0, num_retries=3", {"max_retries": 0, "num_retries": 3}),
]


def run_worker(port: int, params: Dict[str, Any]) -> int:
    """Issues exactly one litellm.completion call against the probe server."""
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
    try:
        litellm.completion(**kwargs)
    except Exception as exc:  # the 500 is the expected outcome, not a fault
        print(f"WORKER_ERROR {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    else:
        print("WORKER_OK unexpected success", flush=True)
    print(f"WORKER_ELAPSED {time.monotonic() - started:.2f}", flush=True)
    return 0


def main() -> int:
    if "--worker" in sys.argv:
        index = sys.argv.index("--worker")
        return run_worker(int(sys.argv[index + 1]), json.loads(sys.argv[index + 2]))

    counter = RequestCounter()
    server = start_server(counter)
    port = int(server.server_address[1])
    print(f"probe server on http://127.0.0.1:{port} (always answers 500)\n")

    results: List[Tuple[str, int, str]] = []
    for label, params in VARIANTS:
        before = counter.read()
        completed = subprocess.run(
            [sys.executable, __file__, "--worker", str(port), json.dumps(params)],
            capture_output=True,
            text=True,
            timeout=180,
        )
        requests = counter.read() - before
        elapsed = "-"
        outcome = "-"
        for line in completed.stdout.splitlines():
            if line.startswith("WORKER_ELAPSED"):
                elapsed = line.split()[1]
            elif line.startswith(("WORKER_ERROR", "WORKER_OK")):
                outcome = line
        results.append((label, requests, f"{elapsed}s  {outcome}"))
        print(f"=== {label} ===")
        print(f"requests: {requests}")
        print(f"elapsed: {elapsed}s")
        print(outcome)
        if completed.returncode != 0:
            print(f"worker exit {completed.returncode}")
            print(completed.stderr[-600:])
        print()

    print("=== summary: one litellm.completion call, permanent 500 ===")
    for label, requests, tail in results:
        print(f"  {label:<32} HTTP={requests:<3} {tail}")

    server.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
