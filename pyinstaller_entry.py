"""The PyInstaller entry *script*, separate from app/launcher.py itself.

PyInstaller runs its entry script with no parent package (it is not imported as
`app.launcher`, it is executed directly as `__main__`), so app/launcher.py's own
relative imports (`from . import keepawake, ...`) fail at runtime with "attempted
relative import with no known parent package" -- found by actually running the
frozen build, not by reading the PyInstaller docs. Importing app.launcher as a
normal package import from here, instead of pointing PyInstaller at it directly,
keeps launcher.py's relative imports valid (it is genuinely imported as part of the
`app` package this way) and `python -m app.launcher` keeps working unchanged for
dev-time testing.

**`multiprocessing.freeze_support()` is required here and must run first.** Found
by actually running the frozen build with real data (not caught by any test, which
all use the in-process TestClient and never spawn a real child process): without
it, every child the face pool spawns re-executes this *entire* frozen binary from
the top under `spawn` (macOS/Windows's default start method), lands on
`if __name__ == "__main__"` again since that is always true for a frozen entry
script, and calls `run()` again -- which warms its own pool and spawns its own
children. That is a genuine fork bomb, not a slow leak: it produced 80+ runaway
processes within 6 seconds in a real test run on this laptop, before the guest/admin
ports ever opened. `freeze_support()` detects the child's special multiprocessing
bootstrap arguments and runs *only* the child's task, returning before `run()` is
ever reached.
"""
import multiprocessing

if __name__ == "__main__":
    multiprocessing.freeze_support()
    from app.launcher import run

    run()
