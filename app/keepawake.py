"""Keep the laptop awake while the app runs (docs/15 "One click start" step 6).
macOS: a `caffeinate -i -s -m -w <pid>` child (idle, system-on-charger and disk sleep) tied to this process's lifetime. It cannot stop sleep when the lid closes: keep the lid open, on the charger
(it exits on its own once we do). Windows: SetThreadExecutionState via ctypes,
reset on stop(). Linux: no equivalent attempted here -- same as docs/15, which
only lists macOS and Windows for this step.
"""
from __future__ import annotations

import logging
import os
import platform
import subprocess

log = logging.getLogger("snapmatch.keepawake")

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001

_caffeinate_proc: subprocess.Popen | None = None


def start() -> None:
    global _caffeinate_proc
    system = platform.system()
    if system == "Darwin":
        try:
            _caffeinate_proc = subprocess.Popen(["caffeinate", "-i", "-s", "-m", "-w", str(os.getpid())])
            log.info("caffeinate started (pid %s)", _caffeinate_proc.pid)
        except OSError:
            log.warning("caffeinate not found -- the laptop may sleep")
    elif system == "Windows":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
            log.info("SetThreadExecutionState: sleep prevented")
        except Exception:  # noqa: BLE001
            log.warning("SetThreadExecutionState failed -- the laptop may sleep")
    else:
        log.info("No keep-awake mechanism for %s -- rely on OS power settings", system)


def stop() -> None:
    global _caffeinate_proc
    if _caffeinate_proc:
        _caffeinate_proc.terminate()
        _caffeinate_proc = None
    if platform.system() == "Windows":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(_ES_CONTINUOUS)
        except Exception:  # noqa: BLE001
            pass
