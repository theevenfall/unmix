#!/bin/bash
# Install UnMIX's environment on Linux or macOS. Requires uv
# (https://docs.astral.sh/uv/) and ffmpeg on PATH. Installs nothing else by itself:
# it says what is missing and how to get it.
set -euo pipefail
cd "$(dirname "$0")"

if [ "$(uname -s)" = "Darwin" ]; then
    # torch's macOS wheels for Apple silicon need macOS 14; Intel Macs get an older
    # torch and were never tried.
    major=$(sw_vers -productVersion | cut -d. -f1)
    if [ "$major" -lt 14 ]; then
        echo "UnMIX needs macOS 14 (Sonoma) or later; this is $(sw_vers -productVersion)."
        exit 1
    fi
    [ "$(uname -m)" = "arm64" ] || echo "Warning: an Intel Mac was never tried; Apple silicon is."
    ffmpeg_hint="brew install ffmpeg   (Homebrew: https://brew.sh)"
else
    ffmpeg_hint="sudo apt install ffmpeg   (or your distribution's package)"
fi

command -v uv >/dev/null || { echo "uv not found: https://docs.astral.sh/uv/getting-started/installation/"; exit 1; }
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null \
    || echo "Warning: ffmpeg not found on PATH; UnMIX won't start without it: $ffmpeg_hint"

uv sync --locked

if [ "$(uname -s)" = "Darwin" ]; then
    echo "Done. Start it with ./run_web.sh, or make an app in ~/Applications:"
    echo "    uv run python -m scripts.make_shortcut"
else
    echo "Done. Start it with ./run_web.sh"
fi
