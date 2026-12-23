#!/usr/bin/env bash
# One command, one address: build the web app and serve it from the local engine.
exec "$(dirname "${BASH_SOURCE[0]}")/dev.sh" --app "$@"
