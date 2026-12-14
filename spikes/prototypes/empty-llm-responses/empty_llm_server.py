#!/usr/bin/env python3
"""OpenAI-compatible fake LLM that answers every completion with empty content.

Serves the chat-completions endpoint LiteLLM calls when TeDDy's llm.model is
"openai/<name>" and llm.api_base points here. Each request sleeps
EMPTY_LLM_DELAY seconds (default 5) before returning empty `content`, so the
planning retry loop spends one visible wait per attempt and reports a retry
between attempts.
"""

import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _delay() -> float:
    return float(os.environ.get("EMPTY_LLM_DELAY", "5"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _json(self, code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._json(
                200,
                {"object": "list", "data": [{"id": "empty-model", "object": "model"}]},
            )
        else:
            self._json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        if length:
            self.rfile.read(length)
        delay = _delay()
        print(
            "completion request received; waiting "
            + f"{delay:g}s before returning empty content",
            flush=True,
        )
        time.sleep(delay)
        self._json(
            200,
            {
                "id": "empty-1",
                "object": "chat.completion",
                "created": 0,
                "model": "empty-model",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": ""},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 1000,
                    "completion_tokens": 0,
                    "total_tokens": 1000,
                },
            },
        )


def main():
    port = int(os.environ.get("EMPTY_LLM_PORT", "8123"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(
        f"empty LLM listening on http://127.0.0.1:{port} (delay {_delay():g}s)",
        flush=True,
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
