#!/usr/bin/env bash
# Optional macOS start-at-login service: a per-user launch agent that runs the engine, which serves the built web
# app. Like scripts/watch_service, this script never calls launchctl: it writes or removes one file and prints the
# launchctl command for you to run.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LABEL="com.sttstudio.server"
MARKER_KEY="com.sttstudio.generated-by"
MARKER_VALUE="stt-studio/scripts/login-service.sh"

usage() {
    cat <<'USAGE'
Usage: scripts/login-service.sh install | uninstall | status | --help

install    Writes ~/Library/LaunchAgents/com.sttstudio.server.plist so STT Studio starts when you log in.
           Run scripts/start.sh once first. The port is STT_STUDIO_PORT, or 8765. Safe to run again.
uninstall  Removes that file, and only if this script wrote it.
status     Shows whether it is installed, whether the port answers, and the last 20 log lines.

Nothing is loaded, started or stopped: the launchctl command for that is printed.
Logs: ~/Library/Logs/stt-studio/server.log
USAGE
}

fail() {
    printf 'error: %s\n' "$*" >&2
    exit 1
}

port_answers() {
    (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null
}

# missing, generated, or foreign (a file this script did not write).
plist_state() {
    if [[ ! -e "$plist" && ! -L "$plist" ]]; then
        echo missing
    elif [[ -f "$plist" ]] && grep -qF "<key>$MARKER_KEY</key>" "$plist" && grep -qF "<string>$MARKER_VALUE</string>" "$plist"; then
        echo generated
    else
        echo foreign
    fi
}

installed_port() {
    plutil -extract ProgramArguments.5 raw -o - "$plist" 2>/dev/null || true
}

print_stop() {
    printf '  launchctl bootout gui/%s/%s\n' "$(id -u)" "$LABEL"
}

install_agent() {
    [[ "$(uname -s)" == "Darwin" ]] || fail "start at login uses launchd, which only macOS has."

    local python="$ROOT_DIR/backend/.venv/bin/python" dist="$ROOT_DIR/frontend/dist"
    [[ -x "$python" && -x "$ROOT_DIR/backend/.venv/bin/uvicorn" ]] \
        || fail "the Python environment in backend/.venv is missing or incomplete. Run scripts/start.sh once, then install again."
    [[ -f "$dist/index.html" && -d "$dist/assets" ]] \
        || fail "the web app is not built (frontend/dist). Run scripts/start.sh once, then install again."

    # launchd starts agents with a minimal PATH, so the folders holding ffmpeg and ffprobe are recorded now.
    local tool found agent_path=""
    for tool in ffmpeg ffprobe; do
        found="$(command -v "$tool" || true)"
        [[ "$found" == /* ]] || fail "$tool was not found on PATH. On macOS: brew install ffmpeg"
        found="$(dirname "$found")"
        case ":$agent_path:" in *":$found:"*) ;; *) agent_path="${agent_path:+$agent_path:}$found" ;; esac
    done
    agent_path="$agent_path:/usr/bin:/bin:/usr/sbin:/sbin"

    local port="${STT_STUDIO_PORT:-8765}"
    [[ "$port" =~ ^[1-9][0-9]{0,4}$ ]] && ((port <= 65535)) || fail "STT_STUDIO_PORT must be a port number from 1 to 65535, got: $port"

    local state
    state="$(plist_state)"
    [[ "$state" != foreign ]] || fail "$plist exists and was not written by this script; move it aside first."
    if port_answers "$port"; then
        # Installing again while the service runs is fine. Anything else on the port is refused.
        [[ "$state" == generated && "$(installed_port)" == "$port" ]] \
            || fail "port $port is already in use on 127.0.0.1. Stop what is using it (for example scripts/start.sh), or set STT_STUDIO_PORT."
        printf 'Note: port %s is answering; taking it to be the service already installed here.\n' "$port"
    fi

    mkdir -p "$agent_dir" "$log_dir"
    # plistlib does the XML escaping. The file is checked beside the target and only then moved into place.
    staged="$(mktemp "$agent_dir/.$LABEL.XXXXXX")"
    trap 'rm -f "$staged"' EXIT
    "$python" -I - "$staged" "$LABEL" "$MARKER_KEY" "$MARKER_VALUE" "$ROOT_DIR" "$python" "$port" "$agent_path" "$log" <<'PY'
import plistlib
import sys

staged, label, marker_key, marker_value, root, python, port, path, log = sys.argv[1:]
# A second server would mark the first one's running jobs as interrupted before it failed to bind, so the port is
# checked before Python starts. Exit 0 means launchd does not try again. Paths are arguments, never shell text.
run = ('if (exec 3<>"/dev/tcp/127.0.0.1/$2") 2>/dev/null; then '
       'echo "$(date): port $2 is already in use, so STT Studio was not started." >&2; exit 0; fi; '
       'exec "$1" -m uvicorn backend.app:app --host 127.0.0.1 --port "$2" --timeout-graceful-shutdown 5')
with open(staged, "wb") as handle:
    plistlib.dump({
        "Label": label,
        marker_key: marker_value,
        "ProgramArguments": ["/bin/bash", "-c", run, "stt-studio-login", python, port],
        "WorkingDirectory": root,
        "EnvironmentVariables": {"PATH": path},
        "RunAtLoad": True,
        "KeepAlive": {"Crashed": True},
        "ThrottleInterval": 30,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }, handle)
PY
    plutil -lint "$staged" >/dev/null || fail "the generated plist failed plutil -lint; nothing was changed."
    chmod 644 "$staged"
    mv -f "$staged" "$plist"
    trap - EXIT

    printf 'Wrote %s\n' "$plist"
    printf '  runs: %s -m uvicorn backend.app:app on 127.0.0.1:%s, from %s\n' "$python" "$port" "$ROOT_DIR"
    printf '  PATH: %s\n' "$agent_path"
    printf '  log:  %s (created the folder; the file grows until you delete it)\n' "$log"
    printf 'No keys or tokens are in that file: the app reads %s itself. Variables exported in your shell are not passed on.\n' "$ROOT_DIR/.env"
    local name
    for name in $(compgen -e | grep -E '^(WHISPER_|STT_STUDIO_|NVIDIA_NIM_|HF_)' | grep -vx STT_STUDIO_PORT || true); do
        printf '  warning: %s is set in this shell and the service will not see it.\n' "$name"
    done
    case "$ROOT_DIR/" in
        "$HOME/Desktop/"* | "$HOME/Documents/"* | "$HOME/Downloads/"*)
            printf '\nWarning: macOS privacy protection can stop background services reading Desktop, Documents and Downloads.\n'
            printf 'If the server does not answer and the log says "Operation not permitted", move the project elsewhere, run\n'
            printf 'scripts/start.sh there and install again. Two "getcwd" lines from the shell alone are harmless.\n'
            ;;
    esac
    printf '\nIt starts at your next login. To start it now:\n'
    printf '  launchctl bootstrap gui/%s %q\n' "$(id -u)" "$plist"
    printf 'If it was already loaded, first run:\n'
    print_stop
    printf 'Then open http://127.0.0.1:%s. To remove it: scripts/login-service.sh uninstall\n' "$port"
    printf 'After updating the code, rebuild the web app (cd frontend && npm run build) and restart the service.\n'
}

uninstall_agent() {
    case "$(plist_state)" in
        missing) printf 'Nothing to remove: %s does not exist.\n' "$plist" ;;
        generated)
            rm -f "$plist"
            printf 'Removed %s\nLogs are kept in %s\n' "$plist" "$log_dir"
            ;;
        foreign) fail "$plist was not written by this script. Left it in place." ;;
    esac
    printf 'If the service is loaded, stop it with (this reports an error harmlessly when it is not loaded):\n'
    print_stop
}

show_status() {
    case "$(plist_state)" in
        missing)
            printf 'Not installed: no file at %s\n' "$plist"
            return
            ;;
        foreign) fail "$plist was not written by this script; not reading it." ;;
    esac
    local port
    port="$(installed_port)"
    printf 'Installed: %s\n' "$plist"
    if [[ -n "$port" ]] && port_answers "$port"; then
        printf 'Port %s on 127.0.0.1: something is answering (http://127.0.0.1:%s)\n' "$port" "$port"
    else
        printf 'Port %s on 127.0.0.1: nothing is answering\n' "${port:-unknown}"
    fi
    printf 'Loaded in launchd: not checked. To check: launchctl print gui/%s/%s\n' "$(id -u)" "$LABEL"
    if [[ -f "$log" ]]; then
        printf '\nLast 20 lines of %s:\n' "$log"
        tail -n 20 "$log"
    else
        printf 'No log yet at %s\n' "$log"
    fi
}

command_name="${1:-}"
case "$command_name" in
    -h | --help)
        usage
        exit 0
        ;;
    install | uninstall | status) [[ $# -eq 1 ]] || { usage >&2; exit 2; } ;;
    *)
        usage >&2
        exit 2
        ;;
esac
[[ "${HOME:-}" == /* ]] || fail "HOME must be an absolute path."
agent_dir="$HOME/Library/LaunchAgents"
plist="$agent_dir/$LABEL.plist"
log_dir="$HOME/Library/Logs/stt-studio"
log="$log_dir/server.log"

case "$command_name" in
    install) install_agent ;;
    uninstall) uninstall_agent ;;
    status) show_status ;;
esac
