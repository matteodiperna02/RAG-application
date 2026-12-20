#!/usr/bin/env bash
# Starts everything the RAG application needs (README § 7), in order:
#   0. Qdrant (Docker container qdrantRagDb, port 6333)
#   1. FastAPI backend (uvicorn, port 8010)
#   2. Inngest dev server (port 8288)
#   3. Streamlit UI (port 8501), then opens it in the browser
#
# Usage (from the project root):   ./start.sh
# Ctrl+C (or ./stop.sh from another terminal) stops the backend, Inngest and the
# UI. Qdrant is stopped too, but only if this script started it. Logs of each
# process are written to logs/.

set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

QDRANT_CONTAINER="qdrantRagDb"
QDRANT_URL="http://localhost:6333"
BACKEND_URL="http://127.0.0.1:8010/api/inngest"
INNGEST_URL="http://127.0.0.1:8288"
UI_URL="http://localhost:8501"
LOG_DIR="$ROOT/logs"
PID_FILE="$LOG_DIR/start.pid"   # read by stop.sh

PIDS=()
NAMES=()
QDRANT_STARTED_BY_US=0

# --- Output helpers ----------------------------------------------------------
if [ -t 1 ]; then
  BOLD=$'\e[1m'; GREEN=$'\e[32m'; YELLOW=$'\e[33m'; RED=$'\e[31m'; RESET=$'\e[0m'
else
  BOLD=""; GREEN=""; YELLOW=""; RED=""; RESET=""
fi
step() { echo "${BOLD}==> $*${RESET}"; }
ok()   { echo "    ${GREEN}✓${RESET} $*"; }
warn() { echo "    ${YELLOW}!${RESET} $*"; }
die()  { echo "    ${RED}✗ $*${RESET}" >&2; exit 1; }

# wait_for <url> <name> <timeout_seconds> [pid]: polls the URL until it answers.
wait_for() {
  local url="$1" name="$2" timeout="$3" pid="${4:-}" i=0
  while ! curl -sf -o /dev/null --max-time 2 "$url"; do
    if [ -n "$pid" ] && ! kill -0 "$pid" 2>/dev/null; then
      die "$name exited during startup. Last lines of its log:
$(tail -n 20 "$LOG_DIR/$(echo "$name" | tr 'A-Z ' 'a-z-').log" 2>/dev/null)"
    fi
    i=$((i + 1))
    [ "$i" -ge "$timeout" ] && die "$name did not answer at $url within ${timeout}s (see logs/)."
    sleep 1
  done
  ok "$name is up ($url)"
}

port_in_use() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }

# start_bg <name> <command...>: runs the command in its own process group, logging to logs/.
start_bg() {
  local name="$1"; shift
  local log="$LOG_DIR/$(echo "$name" | tr 'A-Z ' 'a-z-').log"
  # Job control only while launching: the job gets its own process group (so
  # cleanup can kill its children too), while Ctrl+C still reaches this script.
  set -m
  "$@" >"$log" 2>&1 &
  PIDS+=("$!")
  set +m
  NAMES+=("$name")
}

# --- Shutdown ----------------------------------------------------------------
cleanup() {
  trap - INT TERM EXIT
  echo
  step "Stopping"
  local i
  for ((i = ${#PIDS[@]} - 1; i >= 0; i--)); do
    # Each process runs in its own group (set -m): kill the whole group, so the
    # children of uv / npx (uvicorn workers, the Inngest binary) stop too.
    if kill -0 "${PIDS[$i]}" 2>/dev/null; then
      kill -TERM -- "-${PIDS[$i]}" 2>/dev/null || kill -TERM "${PIDS[$i]}" 2>/dev/null
      ok "${NAMES[$i]} stopped"
    fi
  done
  wait 2>/dev/null
  # Only our own PID file: a second ./start.sh that fails its checks must not
  # remove the file of the instance that is running.
  [ "$(cat "$PID_FILE" 2>/dev/null)" = "$$" ] && rm -f "$PID_FILE"
  if [ "$QDRANT_STARTED_BY_US" -eq 1 ]; then
    docker stop "$QDRANT_CONTAINER" >/dev/null 2>&1 && ok "Qdrant stopped"
  else
    warn "Qdrant left running (it was already running). Stop it with: docker stop $QDRANT_CONTAINER"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# --- Prerequisites -----------------------------------------------------------
step "Checking prerequisites"
for cmd in uv docker npx curl lsof; do
  command -v "$cmd" >/dev/null 2>&1 || die "'$cmd' not found. See README § 5 (Prerequisites)."
done
ok "uv, docker, npx found"

[ -f .env ] || die ".env not found. Run: cp .env.example .env, then add your OPENAI_API_KEY (README § 6, step 3)."
grep -Eq '^[[:space:]]*OPENAI_API_KEY[[:space:]]*=[[:space:]]*[^[:space:]]+' .env \
  || die "OPENAI_API_KEY is empty in .env (README § 6, step 3)."
ok ".env with OPENAI_API_KEY"

if [ ! -d .venv ]; then
  warn ".venv not found: running uv sync"
  uv sync || die "uv sync failed."
fi
ok "Python environment ready"

for port in 8010 8288 8501; do
  port_in_use "$port" && die "Port $port is already in use (another instance running?). Check with: lsof -iTCP:$port -sTCP:LISTEN"
done
ok "Ports 8010, 8288, 8501 free"

mkdir -p "$LOG_DIR" qdrant_storage
echo $$ > "$PID_FILE"

# --- 0. Qdrant ---------------------------------------------------------------
step "Starting Qdrant (port 6333)"
if ! docker info >/dev/null 2>&1; then
  warn "Docker engine not running: opening Docker Desktop"
  open -a Docker 2>/dev/null || die "Could not open Docker Desktop. Start it by hand and retry."
  for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 1; done
  docker info >/dev/null 2>&1 || die "Docker engine did not start within 90s."
fi
ok "Docker engine running"

if [ "$(docker inspect -f '{{.State.Running}}' "$QDRANT_CONTAINER" 2>/dev/null)" = "true" ]; then
  ok "Container $QDRANT_CONTAINER already running"
elif docker inspect "$QDRANT_CONTAINER" >/dev/null 2>&1; then
  docker start "$QDRANT_CONTAINER" >/dev/null || die "docker start $QDRANT_CONTAINER failed."
  QDRANT_STARTED_BY_US=1
  ok "Container $QDRANT_CONTAINER started"
else
  warn "Container $QDRANT_CONTAINER does not exist: creating it (README § 6, step 4)"
  docker run -d --name "$QDRANT_CONTAINER" -p 6333:6333 \
    -v "$ROOT/qdrant_storage:/qdrant/storage" qdrant/qdrant >/dev/null \
    || die "docker run failed."
  QDRANT_STARTED_BY_US=1
  ok "Container $QDRANT_CONTAINER created"
fi
wait_for "$QDRANT_URL" "Qdrant" 30

# --- 1. FastAPI backend ------------------------------------------------------
step "Preparing the reranker model (downloaded once, about 0.6 GB, into models/)"
uv run python -m rag_application.backend.rerank || die "Could not download or load the reranker model (set RAG_RERANK_MODEL=none in .env to run without it)."
ok "Reranker ready"

step "Starting FastAPI backend (port 8010)"
start_bg "Backend" uv run uvicorn rag_application.backend.main:app --reload --port 8010
wait_for "$BACKEND_URL" "Backend" 60 "${PIDS[${#PIDS[@]}-1]}"

# --- 2. Inngest dev server ---------------------------------------------------
step "Starting Inngest dev server (port 8288)"
start_bg "Inngest" npx --yes inngest-cli@latest dev -u "$BACKEND_URL" --no-discovery
wait_for "$INNGEST_URL" "Inngest" 120 "${PIDS[${#PIDS[@]}-1]}"

# --- 3. Streamlit UI ---------------------------------------------------------
step "Starting Streamlit UI (port 8501)"
start_bg "UI" uv run streamlit run src/rag_application/ui/app.py --server.headless true
wait_for "$UI_URL/_stcore/health" "UI" 60 "${PIDS[${#PIDS[@]}-1]}"

open "$UI_URL" 2>/dev/null || true

cat <<EOF

${GREEN}${BOLD}All running.${RESET}
  App                 $UI_URL
  Inngest dashboard   http://localhost:8288
  Qdrant dashboard    $QDRANT_URL/dashboard
  Logs                logs/backend.log, logs/inngest.log, logs/ui.log

Press ${BOLD}Ctrl+C${RESET} to stop.
EOF

# --- Keep running; stop everything if any process dies -----------------------
while true; do
  for i in "${!PIDS[@]}"; do
    if ! kill -0 "${PIDS[$i]}" 2>/dev/null; then
      echo
      warn "${NAMES[$i]} exited unexpectedly. Last lines of its log:"
      tail -n 20 "$LOG_DIR/$(echo "${NAMES[$i]}" | tr 'A-Z ' 'a-z-').log"
      exit 1
    fi
  done
  sleep 2
done
