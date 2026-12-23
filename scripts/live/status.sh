#!/bin/bash
# SnapMatch: status (see scripts/live/snapmatch.py). Runs the live copy's own code.
LIVE="${SNAP_LIVE_DIR:-$HOME/SnapMatchLive/current}"
exec "$LIVE/.venv/bin/python" "$LIVE/scripts/live/snapmatch.py" status "$@"
