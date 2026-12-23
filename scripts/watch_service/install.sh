#!/usr/bin/env bash
# Writes the launch agent that runs scripts/watch_folder.py in the background. It does not load the agent:
# run the launchctl command this script prints when you want it started.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

usage() {
    cat <<'EOF'
Usage: install.sh WATCH_DIR OUTPUT_DIR [--format txt|srt|vtt|json|md|docx] [--model NAME] [--language CODE]
                  [--diarize] [--beam-size N] [--no-vad] [--prompt TEXT] [--compute-type TYPE]
                  [--chunk-seconds SECONDS] [--runtime NAME] [--interval SECONDS] [--url URL]
                  [--tag TAG]... [--keep-audio] [--mark-unsure]

Writes ~/Library/LaunchAgents/com.sttstudio.watch.plist (or $STT_WATCH_AGENT_DIR). Both folders must be
absolute, and OUTPUT_DIR must not be inside WATCH_DIR. The agent runs the python3 found on PATH now, pinned by
absolute path (override with STT_WATCH_PYTHON). Nothing is loaded or started.
EOF
}

fail() {
    echo "error: $*" >&2
    exit 2
}

format=txt
model=""
language=""
diarize=0
beam_size=""
no_vad=0
prompt=""
compute_type=""
chunk_seconds=""
runtime=""
interval=10
url=""
watch_arg=""
output_arg=""
positional=0
keep_audio=0
mark_unsure=0
tags=()

while [ $# -gt 0 ]; do
    case "$1" in
        --format | --model | --language | --interval | --url | --beam-size | --prompt | --compute-type | --chunk-seconds | --runtime)
            [ $# -ge 2 ] || fail "$1 needs a value"
            case "$1" in
                --format) format="$2" ;;
                --model) model="$2" ;;
                --language) language="$2" ;;
                --interval) interval="$2" ;;
                --url) url="$2" ;;
                --beam-size) beam_size="$2" ;;
                --prompt) prompt="$2" ;;
                --compute-type) compute_type="$2" ;;
                --chunk-seconds) chunk_seconds="$2" ;;
                --runtime) runtime="$2" ;;
            esac
            shift 2
            ;;
        --diarize)
            diarize=1
            shift
            ;;
        --no-vad)
            no_vad=1
            shift
            ;;
        --keep-audio)
            keep_audio=1
            shift
            ;;
        --mark-unsure)
            mark_unsure=1
            shift
            ;;
        --tag)
            [ $# -ge 2 ] || fail "$1 needs a value"
            tags+=("$2")
            shift 2
            ;;
        -h | --help)
            usage
            exit 0
            ;;
        -*) fail "unknown option: $1 (see --help)" ;;
        *)
            positional=$((positional + 1))
            if [ "$positional" -eq 1 ]; then
                watch_arg="$1"
            elif [ "$positional" -eq 2 ]; then
                output_arg="$1"
            else
                fail "too many arguments (see --help)"
            fi
            shift
            ;;
    esac
done
if [ "$positional" -ne 2 ]; then
    usage >&2
    exit 2
fi

agent_dir="${STT_WATCH_AGENT_DIR:-$HOME/Library/LaunchAgents}"
log_dir="${STT_WATCH_LOG_DIR:-$HOME/Library/Logs}"
case "$agent_dir" in /*) ;; *) fail "STT_WATCH_AGENT_DIR must be an absolute path" ;; esac
case "$log_dir" in /*) ;; *) fail "STT_WATCH_LOG_DIR must be an absolute path" ;; esac
plist="$agent_dir/com.sttstudio.watch.plist"

# The interpreter is resolved now and pinned into the agent, so launchd does not depend on PATH at login.
python_bin="${STT_WATCH_PYTHON:-}"
if [ -z "$python_bin" ]; then
    python_bin="$(command -v python3 || true)"
fi
[ -n "$python_bin" ] || fail "no python3 found on PATH; set STT_WATCH_PYTHON to an absolute path"
case "$python_bin" in /*) ;; *) fail "the Python interpreter must be an absolute path, got: $python_bin" ;; esac
[ -f "$python_bin" ] && [ -x "$python_bin" ] || fail "Python interpreter not found or not executable: $python_bin"

options=(write --python "$python_bin" --plist "$plist" --log-dir "$log_dir" --watch "$watch_arg"
    --output "$output_arg" --format "$format" --interval "$interval")
if [ -n "$model" ]; then options+=(--model "$model"); fi
if [ -n "$language" ]; then options+=(--language "$language"); fi
if [ "$diarize" -eq 1 ]; then options+=(--diarize); fi
if [ -n "$beam_size" ]; then options+=(--beam-size "$beam_size"); fi
if [ "$no_vad" -eq 1 ]; then options+=(--no-vad); fi
if [ -n "$prompt" ]; then options+=(--prompt "$prompt"); fi
if [ -n "$compute_type" ]; then options+=(--compute-type "$compute_type"); fi
if [ -n "$chunk_seconds" ]; then options+=(--chunk-seconds "$chunk_seconds"); fi
if [ -n "$runtime" ]; then options+=(--runtime "$runtime"); fi
if [ -n "$url" ]; then options+=(--url "$url"); fi
if [ "$keep_audio" -eq 1 ]; then options+=(--keep-audio); fi
if [ "$mark_unsure" -eq 1 ]; then options+=(--mark-unsure); fi
for tag in ${tags[@]+"${tags[@]}"}; do options+=(--tag "$tag"); done

staged="$("$python_bin" "$HERE/plist.py" "${options[@]}")"
trap 'rm -f "$staged"' EXIT

if ! plutil -lint "$staged"; then
    echo "error: the generated plist failed plutil -lint; the existing agent (if any) was not changed" >&2
    exit 1
fi
mv -f "$staged" "$plist"
trap - EXIT

uid="$(id -u)"
log="$log_dir/stt-studio-watch.log"
printf 'Wrote %s\n' "$plist"
printf 'Python: %s (pinned into the agent)\n' "$python_bin"
printf 'Watching %s -> %s (%s, every %s s)\n' "$watch_arg" "$output_arg" "$format" "$interval"
printf 'Log: %s\n' "$log"
echo
echo "Not loaded and not running. To start it now and at every login, run:"
printf '  launchctl bootstrap gui/%s %q\n' "$uid" "$plist"
echo "To stop it later, run:"
printf '  launchctl bootout gui/%s/com.sttstudio.watch\n' "$uid"
echo "If the agent is already loaded, run the bootout line before the bootstrap line so the new settings apply."
