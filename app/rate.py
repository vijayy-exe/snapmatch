"""Measured indexing throughput, for O4's processing panel ("about 95 photos per
minute") and its ETA, and for the guest feed's processing.eta_seconds (T5 left this
out, pending a real number rather than a guess -- this is that real number).

docs/16 B5's formula is `delay ~= backlog * seconds_per_photo / processes +
poll_interval`. Rather than a hardcoded seconds_per_photo (not yet benchmarked --
that is T7's own job), this tracks the actual measured pool-wide completion rate
in the running process, which already reflects however many processes are
actually indexing right now and self-corrects if that changes -- so this *is* the
same formula, just with "photos / processes" read directly off real completions
instead of multiplied out from an assumed constant.
"""
from __future__ import annotations

import time
from collections import deque

_WINDOW = 50
_timestamps: deque[float] = deque(maxlen=_WINDOW)


def record_completion() -> None:
    _timestamps.append(time.time())


def photos_per_minute() -> float | None:
    if len(_timestamps) < 2:
        return None
    span = _timestamps[-1] - _timestamps[0]
    if span <= 0:
        return None
    return (len(_timestamps) - 1) / span * 60


def eta_seconds(pending: int) -> int | None:
    if pending <= 0:
        return 0
    rate = photos_per_minute()
    if not rate:
        return None
    return int(pending / rate * 60)


def reset() -> None:
    """Test-only."""
    _timestamps.clear()
