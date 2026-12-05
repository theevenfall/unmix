#!/usr/bin/env bash
# Start stem_remover and open it in a window of its own (Chrome or Edge, else
# the default browser); if it is already running, just open it. The server
# checks ffmpeg and the port itself. Ctrl+C stops it.
set -e
cd "$(dirname "$0")"
export STEM_REMOVER_OPEN=1
exec uv run stem-remover "$@"
