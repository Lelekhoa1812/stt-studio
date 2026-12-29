#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"  # uvicorn imports backend.app, so it must run from the repository root
BACKEND_DIR="$ROOT_DIR/backend"
FRONTEND_DIR="$ROOT_DIR/frontend"
VENV_DIR="$BACKEND_DIR/.venv"
BACKEND_PORT="${STT_STUDIO_PORT:-8765}"
# --app (what scripts/start.sh runs): build the web app once and serve it from the engine, as one process.
APP_MODE=false
[[ "${1:-}" == "--app" ]] && APP_MODE=true

# If something already answers on the backend port, the new uvicorn would exit unseen while the health check
# passed against the other process. Refuse to start instead.
if (exec 3<>"/dev/tcp/127.0.0.1/$BACKEND_PORT") 2>/dev/null; then
  printf 'Port %s is already in use on 127.0.0.1: another process is answering there.\n' "$BACKEND_PORT" >&2
  printf 'Stop that process (or the earlier STT Studio backend), then run this script again.\n' >&2
  exit 1
fi

missing=()
for command_name in python3.12 node npm ffmpeg ffprobe; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    missing+=("$command_name")
  fi
done
if ((${#missing[@]})); then
  printf 'Missing required tools: %s\n' "${missing[*]}" >&2
  printf 'On macOS, install them with Homebrew: brew install python@3.12 node ffmpeg\n' >&2
  exit 1
fi

if [[ ! -x "$VENV_DIR/bin/uvicorn" ]]; then
  python3.12 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/python" -m pip install -r "$BACKEND_DIR/requirements.txt"
if [[ "$(uname -s)" == "Darwin" && "$(uname -m)" == "arm64" ]]; then
  # Optional MLX-Audio runtime (Apple Silicon only). Failure here should not block the Whisper runtime.
  "$VENV_DIR/bin/python" -m pip install -r "$BACKEND_DIR/requirements-mlx.txt" \
    || printf 'Warning: MLX-Audio could not be installed; MLX models will stay unavailable.\n' >&2
fi

if [[ ! -d "$FRONTEND_DIR/node_modules" || ! -f "$FRONTEND_DIR/node_modules/.package-lock.json" || \
      "$FRONTEND_DIR/package-lock.json" -nt "$FRONTEND_DIR/node_modules/.package-lock.json" ]]; then
  (cd "$FRONTEND_DIR" && npm ci)
fi

if [[ "$APP_MODE" == true ]]; then
  (cd "$FRONTEND_DIR" && npm run build)
  printf '\nSTT Studio: open http://127.0.0.1:%s once the engine reports it is running.\n' "$BACKEND_PORT"
  printf 'Keep this terminal open; press Ctrl+C to stop.\n\n'
  exec "$VENV_DIR/bin/uvicorn" backend.app:app --host 127.0.0.1 --port "$BACKEND_PORT" --timeout-graceful-shutdown 5
fi

frontend_pid=""
stop_services() {
  kill "$backend_pid" 2>/dev/null || true
  [[ -z "$frontend_pid" ]] || kill "$frontend_pid" 2>/dev/null || true
  wait "$backend_pid" 2>/dev/null || true
  [[ -z "$frontend_pid" ]] || wait "$frontend_pid" 2>/dev/null || true
}
"$VENV_DIR/bin/uvicorn" backend.app:app --host 127.0.0.1 --port "$BACKEND_PORT" --timeout-graceful-shutdown 5 &
backend_pid=$!
trap stop_services EXIT INT TERM

backend_ready=false
for _attempt in {1..30}; do
  # /api/session is open to every caller. 200 means the engine answers; 401 means it answers and wants the token.
  status="$(curl --silent --output /dev/null --write-out '%{http_code}' "http://127.0.0.1:$BACKEND_PORT/api/session" || true)"
  if [[ "$status" == 200 || "$status" == 401 ]]; then
    backend_ready=true
    break
  fi
  if ! kill -0 "$backend_pid" 2>/dev/null; then
    printf 'The local backend exited during startup.\n' >&2
    exit 1
  fi
  sleep 1
done
if [[ "$backend_ready" != true ]]; then
  printf 'The local backend did not become ready within 30 seconds.\n' >&2
  exit 1
fi

# The token is created with the data folder on first start. Printed here so the web app can be unlocked once.
token_file="${WHISPER_DATA_DIR:-$ROOT_DIR/data}/api-token"
if [[ -r "$token_file" ]]; then
  printf '\nAPI token (paste it once into the web app, or set STT_STUDIO_TOKEN for scripts): %s\n' "$(tr -d '\n' < "$token_file")"
  printf 'It is also in %s. Keep it private: it unlocks the local engine.\n' "$token_file"
fi

(
  cd "$FRONTEND_DIR"
  # Replaces the subshell, so the process stop_services ends is Vite itself and none is left running.
  STT_STUDIO_URL="http://127.0.0.1:$BACKEND_PORT" exec ./node_modules/.bin/vite --host 127.0.0.1
) &
frontend_pid=$!

printf '\nSTT Studio is starting. Open the local URL printed by Vite.\n'
printf 'Keep this terminal open; press Ctrl+C to stop both services.\n\n'
wait
