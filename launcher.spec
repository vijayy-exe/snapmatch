# PyInstaller spec for the packaged app (docs/15 "Packaging": "PyInstaller, one
# folder mode"). Entry point is app/launcher.py, never app/run.py -- app.run is the
# dev/live-event entry point and stays untouched by packaging.
#
# Build (macOS arm64, this machine):
#   source .venv/bin/activate
#   pyinstaller launcher.spec --noconfirm
# Output: dist/SnapMatch/SnapMatch (+ dist/SnapMatch/_internal/...)
#
# Not yet done (T12 follow-up): a GitHub Actions workflow running this per-OS,
# code-signing/notarization steps (deliberately skipped under the zero-cost rule --
# docs/15 ships unsigned for the beta).

import subprocess
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

block_cipher = None

# Regenerate from the *current* venv every build (docs/15: "generated at build
# time listing every bundled licence") -- a stale committed copy would silently
# drift from whatever requirements.txt actually resolves to on the next
# `pip install`. Run in-process (not import it directly) so a failure here is a
# build failure, not a silently-skipped step.
subprocess.run([sys.executable, "scripts/generate_third_party_notices.py"], check=True)

datas = [
    ("app/templates", "app/templates"),
    ("app/static", "app/static"),
    ("app/i18n", "app/i18n"),
    ("models", "models"),
    ("bin", "bin"),
    ("migrations", "migrations"),
    ("alembic.ini", "."),
    ("THIRD_PARTY_NOTICES.txt", "."),
]
datas += collect_data_files("dlib")

hiddenimports = collect_submodules("app") + [
    "uvicorn.lifespan.on",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.loops.auto",
]

a = Analysis(
    ["pyinstaller_entry.py"],
    pathex=["."],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    excludes=["playwright", "pytest"],  # test-only, never needed at runtime
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SnapMatch",
    console=True,  # becomes False once the start page (T12 follow-up) replaces the
                   # console as the only visible startup feedback
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="SnapMatch",
)
