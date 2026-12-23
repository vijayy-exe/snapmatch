#!/bin/bash
# Put a commit into the live copy at ~/SnapMatchLive/current (outside Documents, which
# macOS can hide from launchd jobs). Does not start or restart anything.
#   scripts/live/deploy.sh [COMMIT]      default: HEAD
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
LIVE="${SNAP_LIVE_DIR:-$HOME/SnapMatchLive/current}"
COMMIT="$(git -C "$REPO" rev-parse "${1:-HEAD}")"
mkdir -p "$(dirname "$LIVE")"
if [ ! -e "$LIVE/.git" ]; then
  git -C "$REPO" worktree add --detach "$LIVE" "$COMMIT"
else
  if [ -n "$(git -C "$LIVE" status --porcelain --untracked-files=no)" ]; then
    echo "The live copy has local changes; not touching it." >&2; exit 1
  fi
  git -C "$LIVE" checkout --quiet --detach "$COMMIT"
fi
# Not in git: the Python environment, face models, cloudflared, settings.
if [ ! -x "$LIVE/.venv/bin/python" ] || ! cmp -s "$REPO/requirements.txt" "$LIVE/.venv/.requirements"; then
  rsync -a --delete "$REPO/.venv/" "$LIVE/.venv/"
  cp "$REPO/requirements.txt" "$LIVE/.venv/.requirements"
fi
rsync -a "$REPO/models/" "$LIVE/models/"
rsync -a "$REPO/bin/" "$LIVE/bin/"
install -m 600 "$REPO/.env" "$LIVE/.env"
echo "live copy at $LIVE is now $(git -C "$LIVE" log --oneline -1)"
