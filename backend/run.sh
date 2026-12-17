#!/usr/bin/env bash
# Start the pulsar-ph backend.
#
#   ./backend/run.sh          # from anywhere
#
# Binds to 0.0.0.0 so an iPhone on the same Wi-Fi network can reach it at
# http://<your-mac's-local-ip>:8000 (the iOS Simulator can just use http://127.0.0.1:8000).
# --reload restarts the server automatically whenever a Python file changes.
#
# Interactive API docs: http://127.0.0.1:8000/docs

set -euo pipefail

# Run from the repo root so `backend` is importable as a package
cd "$(dirname "$0")/.."

PORT="${PORT:-8000}"

# Print the Mac's Wi-Fi address to use from a physical iPhone
LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || true)"
if [[ -n "$LAN_IP" ]]; then
    echo "iPhone (same Wi-Fi): http://${LAN_IP}:${PORT}"
fi

# Use the pulsar_ph env's Python directly (works even when `conda` isn't on PATH,
# e.g. in non-interactive shells). Override with PULSAR_PYTHON=/path/to/python.
PYTHON="${PULSAR_PYTHON:-$HOME/miniconda3/envs/pulsar_ph/bin/python}"

exec "$PYTHON" -m uvicorn backend.app.main:app \
    --host 0.0.0.0 --port "$PORT" --reload --reload-dir backend
