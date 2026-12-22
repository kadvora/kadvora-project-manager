#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

# Strip any Hub-only catalog/management secrets inherited from the parent shell
unset ARTIFICIAL_ANALYSIS_API_KEY ARTIFICIAL_ANALYSIS_TIER OPENROUTER_MANAGEMENT_KEY

# Load .env files safely without executing shell expansions and preserving precedence:
# shell env > ~/.config/kadvora-pm/.env > repo/.env
load_env_file() {
  local env_file="$1"
  [[ -f "$env_file" ]] || return 0
  while IFS= read -r line || [[ -n "$line" ]]; do
    [[ -z "$line" || "$line" =~ ^[[:space:]]*# ]] && continue
    if [[ "$line" =~ ^([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      key="${BASH_REMATCH[1]}"
      val="${BASH_REMATCH[2]}"
      val="${val%\"}"
      val="${val#\"}"
      val="${val%\'}"
      val="${val#\'}"
      case "$key" in
        PM_*|ARTIFICIAL_ANALYSIS_API_KEY|ARTIFICIAL_ANALYSIS_TIER|OPENROUTER_MANAGEMENT_KEY)
          continue
          ;;
      esac
      if [[ -n "$val" && -z "${!key:-}" ]]; then
        export "$key=$val"
      fi
    fi
  done < "$env_file"
}

load_env_file "${KADVORA_PM_CONFIG_DIR:-$HOME/.config/kadvora-pm}/.env"
load_env_file ".env"

# Ensure fnm Node 26 is available if needed for frontend builds
FNM_NODE_BIN="$HOME/.local/share/fnm/aliases/default/bin"
if [[ -d "$FNM_NODE_BIN" ]]; then
  export PATH="$FNM_NODE_BIN:$PATH"
fi

HOST="${KADVORA_PM_HOST:-127.0.0.1}"
PORT="${KADVORA_PM_PORT:-4310}"
BUILD_FRONTEND=false
RELOAD_FLAG=""

for arg in "$@"; do
  case "$arg" in
    --build) BUILD_FRONTEND=true ;;
    --reload) RELOAD_FLAG="--reload --reload-dir backend/src" ;;
  esac
done

STATIC_INDEX="$ROOT_DIR/backend/src/kadvora_pm/static/index.html"
if [[ "$BUILD_FRONTEND" == "true" || ! -f "$STATIC_INDEX" ]]; then
  if [[ -d "$ROOT_DIR/frontend" && -f "$ROOT_DIR/frontend/package.json" ]]; then
    echo "[kadvora-pm] Building frontend..."
    (
      cd "$ROOT_DIR/frontend" && env -i \
        HOME="${HOME}" \
        PATH="${PATH}" \
        USER="${USER:-}" \
        LOGNAME="${LOGNAME:-}" \
        TMPDIR="${TMPDIR:-/tmp}" \
        LANG="${LANG:-C.UTF-8}" \
        NODE_ENV="production" \
        npm run build
    )
  fi
fi

# Cleanly restart any previous kadvora-pm uvicorn instance bound to the same port
# (Send SIGCONT first so even a Ctrl+Z suspended process receives SIGTERM properly)
EXISTING_PIDS="$(pgrep -f "uvicorn kadvora_pm\.api:app.*--port ${PORT}" || true)"
if [[ -n "$EXISTING_PIDS" ]]; then
  echo "[kadvora-pm] Stopping previous instance on port ${PORT} (${EXISTING_PIDS})..."
  kill -CONT $EXISTING_PIDS 2>/dev/null || true
  kill -TERM $EXISTING_PIDS 2>/dev/null || true
  sleep 1
  STILL_ALIVE="$(pgrep -f "uvicorn kadvora_pm\.api:app.*--port ${PORT}" || true)"
  if [[ -n "$STILL_ALIVE" ]]; then
    kill -KILL $STILL_ALIVE 2>/dev/null || true
    sleep 0.5
  fi
fi

UVICORN_CMD=(uv run --no-sync uvicorn)
if [[ -x "$ROOT_DIR/.venv/bin/uvicorn" ]]; then
  UVICORN_CMD=("$ROOT_DIR/.venv/bin/uvicorn")
fi

# Strip any inherited PM_* worker orchestration vars so the Hub daemon starts clean
for pm_var in $(compgen -e PM_ || true); do
  unset "$pm_var"
done

echo "[kadvora-pm] Starting Kadvora Project Manager on http://${HOST}:${PORT}"
if [[ -n "$RELOAD_FLAG" ]]; then
  exec "${UVICORN_CMD[@]}" kadvora_pm.api:app \
    --host "$HOST" \
    --port "$PORT" \
    --reload \
    --reload-dir backend/src \
    --timeout-graceful-shutdown 2
else
  exec "${UVICORN_CMD[@]}" kadvora_pm.api:app \
    --host "$HOST" \
    --port "$PORT" \
    --timeout-graceful-shutdown 2
fi
