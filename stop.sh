#!/usr/bin/env bash
# Stops the services started by ./start.sh: backend (8000), Inngest dev server
# (8288), Streamlit UI (8501) and the Qdrant container (qdrantRagDb).
#
# Usage (from the project root):   ./stop.sh
#
# 1. If ./start.sh is running, it is asked to stop (same as Ctrl+C in its
#    terminal): it stops its services, and Qdrant if it started it.
# 2. Anything of this project still listening on ports 8000, 8288 or 8501
#    (for example a service started by hand, or left over after start.sh was
#    killed) is stopped too. Processes of other programs on those ports are
#    left alone.
# 3. The Qdrant container is stopped. Its data stays in qdrant_storage/, and
#    Docker Desktop is left open.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

QDRANT_CONTAINER="qdrantRagDb"
PID_FILE="$ROOT/logs/start.pid"

case "${1:-}" in
  "") ;;
  -h|--help) sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
  *) echo "Unknown option: $1 (use --help)" >&2; exit 2 ;;
esac

# --- Output helpers ----------------------------------------------------------
if [ -t 1 ]; then
  BOLD=$'\e[1m'; GREEN=$'\e[32m'; YELLOW=$'\e[33m'; RESET=$'\e[0m'
else
  BOLD=""; GREEN=""; YELLOW=""; RESET=""
fi
step() { echo "${BOLD}==> $*${RESET}"; }
ok()   { echo "    ${GREEN}✓${RESET} $*"; }
warn() { echo "    ${YELLOW}!${RESET} $*"; }

# wait_gone <pid> <seconds>: true once the process has exited.
wait_gone() {
  local pid="$1" i=0
  while kill -0 "$pid" 2>/dev/null; do
    i=$((i + 1)); [ "$i" -gt $(($2 * 2)) ] && return 1
    sleep 0.5
  done
}

# --- 1. The running start.sh -------------------------------------------------
step "Stopping ./start.sh"
pid="$(cat "$PID_FILE" 2>/dev/null || true)"
if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null && ps -p "$pid" -o command= | grep -q "start.sh"; then
  kill -TERM "$pid"
  if wait_gone "$pid" 20; then
    ok "start.sh stopped (PID $pid) with its services"
  else
    warn "start.sh (PID $pid) did not exit within 20s: stopping its services directly"
  fi
else
  ok "start.sh is not running"
  rm -f "$PID_FILE"
fi

# --- 2. Anything of this project still on the service ports ------------------
step "Checking ports 8000, 8288, 8501"
for entry in "8000:Backend:uvicorn|rag_application" "8288:Inngest:inngest" "8501:UI:streamlit"; do
  port="${entry%%:*}"; rest="${entry#*:}"; name="${rest%%:*}"; pattern="${rest#*:}"
  pids="$(lsof -nP -t -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u)"
  if [ -z "$pids" ]; then
    ok "$name: port $port free"
    continue
  fi
  for p in $pids; do
    cmd="$(ps -p "$p" -o command= 2>/dev/null)"
    if ! echo "$cmd" | grep -Eqi "$pattern"; then
      warn "$name: port $port is used by another program, left alone: $cmd"
      continue
    fi
    kill -TERM "$p" 2>/dev/null
    if wait_gone "$p" 10; then
      ok "$name stopped (PID $p, port $port)"
    else
      kill -KILL "$p" 2>/dev/null
      ok "$name killed (PID $p, port $port): it did not stop within 10s"
    fi
  done
done

# --- 3. Qdrant ---------------------------------------------------------------
step "Stopping Qdrant"
running="$(docker inspect -f '{{.State.Running}}' "$QDRANT_CONTAINER" 2>/dev/null || true)"
if [ "$running" != "true" ]; then
  ok "Container $QDRANT_CONTAINER not running"
elif docker stop "$QDRANT_CONTAINER" >/dev/null; then
  ok "Container $QDRANT_CONTAINER stopped"
else
  warn "Could not stop $QDRANT_CONTAINER. Try: docker stop $QDRANT_CONTAINER"
fi

echo
echo "${GREEN}${BOLD}Done.${RESET}"
