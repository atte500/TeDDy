# Empty LLM Responses Spike

Runs one real TeDDy planning turn against an LLM that answers every completion with empty content after a fixed delay. The planning retry loop treats each empty completion as a retryable failure, so the run shows the retry notices and the gap between them.

## Run it

```shell
bash spikes/prototypes/empty-llm-responses/run_empty_llm.sh
```

The runner creates a throwaway git workspace with `mktemp -d`, writes a `.teddy/config.yaml` that points `llm.api_base` at a local fake server, and deletes the workspace when it exits. Nothing in your checkout is modified.

## What happens

TeDDy makes four attempts, each answered with empty content after `EMPTY_LLM_DELAY` seconds:

1. One waiting spinner spans the whole retry loop, so it runs continuously for the full `EMPTY_LLM_DELAY × 4` window instead of restarting per attempt.
2. `Empty response received (Attempt N/4). Retrying...` prints on its own line between attempts.
3. After the fourth attempt TeDDy reports the terminal failure and the runner exits non-zero, for example:

```text
Error: LLM returned empty plan content after 4 attempt(s).
```

The spinner only renders in a real terminal; piped output keeps the notices and the final error.

## Knobs

| Variable | Default | Meaning |
| --- | --- | --- |
| `EMPTY_LLM_DELAY` | `5` | Seconds the fake server sleeps before answering each completion. |
| `EMPTY_LLM_PORT` | `8123` | Loopback port the fake server listens on. |
| `EMPTY_LLM_KEEP` | `0` | Set to `1` to keep the throwaway workspace (session logs live under its `.teddy/sessions/`). |

The attempt total is `plan.max_retries + 1` in the generated config (`3` retries plus the first attempt, so four attempts), and there is no client-side sleep between attempts: the spacing you observe is exactly `EMPTY_LLM_DELAY`. `llm.max_retries` is set in the same config but bounds only the provider client's transport retries, never this content loop.

## Files

- `empty_llm_server.py` — OpenAI-compatible fake endpoint returning empty `content` after the delay.
- `run_empty_llm.sh` — one-command runner that starts the server and drives a real `teddy start` turn.
