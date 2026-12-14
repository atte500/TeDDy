#!/usr/bin/env bash
# Drive one real TeDDy planning turn against an LLM that answers empty content
# after a fixed delay, so the retry notices and their spacing are observable.
set -euo pipefail

REPO_ROOT="$(git rev-parse --show-toplevel)"
SPIKE_DIR="$REPO_ROOT/spikes/prototypes/empty-llm-responses"
WORK="$(mktemp -d)"
PORT="${EMPTY_LLM_PORT:-8123}"

export EMPTY_LLM_PORT="$PORT"

cleanup() {
  # Reap the server after killing it, otherwise bash prints a job-control
  # "Terminated" line right below TeDDy's own terminal failure.
  kill "${SERVER_PID:-}" 2>/dev/null || true
  wait "${SERVER_PID:-}" 2>/dev/null || true
  if [ "${EMPTY_LLM_KEEP:-0}" = "1" ]; then
    echo "workspace kept at: $WORK"
  else
    rm -rf "$WORK"
  fi
}
trap cleanup EXIT

echo "workspace: $WORK"
python3 "$SPIKE_DIR/empty_llm_server.py" &
SERVER_PID=$!
sleep 1

# Throwaway project pointed at the fake model.
cd "$WORK"
git init -q
git config user.email spike@teddy.local
git config user.name "TeDDy Spike"
echo "# Empty Response Spike" > README.md
git add -A && git commit -qm init
mkdir -p .teddy
cat > .teddy/config.yaml <<EOF
checks:
  prompts: false
  templates: false
  update: false
llm:
  model: "openai/empty-model"
  api_key: "sk-fake"
  api_base: "http://127.0.0.1:$PORT/v1"
  max_retries: 3
  timeout: 60
plan:
  max_retries: 3
EOF

uv run --project "$REPO_ROOT" teddy start -a developer -m "trigger empty LLM responses"
