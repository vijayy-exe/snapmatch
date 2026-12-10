"""This build's own version, for app/updates.py to compare against a release
feed's `version` field (docs/15 "Updates").

No release has happened yet -- BUILD_PLAN's T11 "Tag v0.9-wedding" is still
ahead of this -- so this starts at a pre-release placeholder. Bump it at each
real tag (keep it in sync with the git tag, minus any leading "v").
"""
from __future__ import annotations

CURRENT_VERSION = "0.1.0-dev"
