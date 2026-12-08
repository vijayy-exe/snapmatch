"""scripts/generate_third_party_notices.py (docs/15: "THIRD_PARTY_NOTICES.txt
generated at build time listing every bundled licence"). Exercises the real
venv's installed distributions -- there is nothing to fake here, the whole point
of the script is to read whatever is actually installed.
"""
from __future__ import annotations

from scripts.generate_third_party_notices import DEV_ONLY, VENDORED_STATIC_LICENSES, build_notices


def test_includes_known_runtime_dependencies():
    notices = build_notices()
    for pkg in ("fastapi", "uvicorn", "numpy", "pillow", "dlib-bin", "SQLAlchemy"):
        assert pkg in notices, f"{pkg} missing from generated notices"


def test_excludes_dev_only_tooling():
    # Checked against section *headers* specifically (package name immediately
    # followed by a version number, with a dashed underline on the next line),
    # not a bare substring search -- "click" would otherwise false-positive
    # match text inside some unrelated licence body that happens to mention it.
    notices = build_notices()
    lines = notices.splitlines()
    headers = {lines[i].split(" ")[0].lower() for i in range(len(lines) - 1)
               if lines[i + 1].startswith("-") and " " in lines[i]}
    assert headers.isdisjoint(DEV_ONLY)


def test_every_vendored_static_license_file_exists():
    # If one of these paths is wrong or a file got moved, the generator falls back
    # to a "not found" placeholder instead of failing loudly -- this test is the
    # thing that actually catches that, since build_notices() itself cannot tell
    # a deliberately-missing license from a broken path.
    for label, path in VENDORED_STATIC_LICENSES:
        assert path.exists(), f"{label}: expected licence file at {path}"


def test_no_package_falls_back_to_the_no_license_found_placeholder():
    # Every real runtime dependency ships an actual licence file in its dist-info
    # today (checked by hand, 8 Dec 2026) -- if a future dependency bump drops one
    # that no longer does, this is the test that notices, rather than silently
    # shipping a placeholder line in a legal document.
    notices = build_notices()
    assert "Licence: not declared in package metadata" not in notices


def test_cloudflared_and_header_present():
    notices = build_notices()
    assert "cloudflared" in notices
    assert "Apache License 2.0" in notices
    assert "THIRD_PARTY_NOTICES.txt" in notices
