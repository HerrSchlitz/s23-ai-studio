#!/usr/bin/env bash
# S23 AI Studio launcher.
#   ./start.sh            terminal menu
#   ./start.sh web        mobile web UI (opens in your browser)
#   ./start.sh status     which LLM nodes are reachable
# Flags: --local-llm (force phone model on)  --no-local-llm (never start it)
set -uo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

MODE="menu"; LOCAL="auto"; EXTRA=()
for a in "$@"; do
  case "$a" in
    web|status|menu) MODE="$a" ;;
    --local-llm) LOCAL="yes" ;;
    --no-local-llm) LOCAL="no" ;;
    *) EXTRA+=("$a") ;;
  esac
done

[ -f .env ] && { set -a; . ./.env; set +a; }
[ -f mesh_config.json ] || cp mesh_config.example.json mesh_config.json
export ANDROID_HOME="${ANDROID_HOME:-$HOME/android-sdk}"
command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock

SERVER_PID=""
LOG_FILE="$REPO_DIR/llama-server.log"
MODEL="$REPO_DIR/models/qwen2.5-coder-7b-instruct-q4_0.gguf"
DRAFT="$REPO_DIR/models/qwen2.5-coder-0.5b-instruct-q4_0.gguf"

cleanup() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then echo; echo "Stopping phone LLM..."; kill "$SERVER_PID" 2>/dev/null; fi
  command -v termux-wake-unlock >/dev/null 2>&1 && termux-wake-unlock
}
trap cleanup EXIT

port_in_use() { (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; }
health_code() { curl -s -o /dev/null -w '%{http_code}' --max-time 2 "http://127.0.0.1:8080/health" 2>/dev/null; }

start_local_llm() {
  [ -f "$MODEL" ] || { echo "(phone model not installed - skipping; run ./setup.sh)"; return 1; }
  if port_in_use 8080; then echo "Port 8080 already in use - assuming an LLM server is running."; return 0; fi
  local variant bin ngl
  for variant in opencl cpu; do
    bin="$REPO_DIR/llama.cpp/build-$variant/bin/llama-server"
    [ -x "$bin" ] || continue
    ngl=99; [ "$variant" = cpu ] && ngl=0
    local args=(-m "$MODEL" --host 127.0.0.1 --port 8080 -ngl "$ngl" -t 6 -c 8192 -np 1 --jinja)
    [ -f "$DRAFT" ] && args+=(-md "$DRAFT" -ngld "$ngl" --draft-max 8 --draft-min 2)
    echo "Starting phone LLM ($variant build)..."
    if [ "$variant" = opencl ]; then
      LD_LIBRARY_PATH="/vendor/lib64:${LD_LIBRARY_PATH:-}" "$bin" "${args[@]}" > "$LOG_FILE" 2>&1 &
    else
      "$bin" "${args[@]}" > "$LOG_FILE" 2>&1 &
    fi
    SERVER_PID=$!
    echo -n "Loading model"
    for _ in $(seq 1 60); do
      if [ "$(health_code)" = "200" ]; then echo " ready ($variant)."; return 0; fi
      kill -0 "$SERVER_PID" 2>/dev/null || break
      echo -n "."; sleep 2
    done
    echo " failed ($variant) - see llama-server.log"
    kill "$SERVER_PID" 2>/dev/null; SERVER_PID=""
  done
  return 1
}

case "$LOCAL" in
  yes) start_local_llm ;;
  auto) if python3 swarm/router.py --need-local; then start_local_llm; fi ;;
  no) ;;
esac

case "$MODE" in
  web)    python3 swarm/webui.py "${EXTRA[@]}" ;;
  status) python3 swarm/router.py ;;
  *)      python3 swarm/orchestrator.py ;;
esac
