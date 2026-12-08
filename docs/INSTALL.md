# Installing SnapMatch (beta, unsigned)

For an organiser installing the packaged app on their own laptop -- not for
running from source (that's `python -m app.run`, see the main README), and not
for the 27 Jan 2027 wedding, which Vijay runs from source on his own Mac (see
`docs/RUNBOOK.md`). This guide is for Phase 2: packaging SnapMatch so other
organisers can use it without a Python install.

## Why this needs an extra step

SnapMatch is **unsigned** (docs/15 "Code signing"): Apple notarization needs a
paid Apple Developer Program membership, and Windows code signing needs a paid
certificate. Under the zero-cost rule, this beta ships without either. Your
operating system will warn you about that the first time you open it -- this is
expected, not a sign that something is broken or unsafe. The steps below are the
one-time way past that warning.

## macOS

1. Download `SnapMatch.app` (inside a `.zip`, or eventually a `.dmg`) and move it
   wherever you want to keep it (the Applications folder, or anywhere else --
   there is no installer, it's just an app you can move around and delete later).
2. **Double-click it.** macOS will refuse to open it and show:
   > "SnapMatch" cannot be opened because it is from an unidentified developer.
3. Open **System Settings -> Privacy & Security**, scroll down to the
   **Security** section. You'll see a line mentioning `SnapMatch` was blocked.
   Click **Open Anyway** next to it.
4. You'll be asked to confirm again (click **Open Anyway** a second time, and
   enter your Mac password or Touch ID if asked). This only happens once --
   after this, SnapMatch opens normally like any other app.
5. A Terminal window opens alongside the app and shows its startup log (this is
   normal for this beta -- there's no separate progress window yet, the
   in-browser start page is still a planned follow-up). Leave that window open;
   closing it stops SnapMatch. Your browser opens automatically to the
   dashboard once startup finishes.
6. To stop SnapMatch: use the **Stop SnapMatch** button in the dashboard, or
   close the Terminal window.

**If step 3 doesn't show the blocked-app line**: some macOS versions instead
show a plain "Move to Trash / Cancel" dialog with no "Open Anyway" option on the
first try. If that happens, right-click (or Control-click) the app and choose
**Open** from the menu -- that path offers "Open Anyway" even when
double-clicking doesn't.

## Windows

1. Download `SnapMatch.exe` (eventually an installer; today it's the raw
   PyInstaller one-folder build -- see "What's not built yet" below) and run it.
2. Windows SmartScreen will show:
   > Windows protected your PC. Microsoft Defender SmartScreen prevented an
   > unrecognized app from starting.
3. Click **More info**. A **Run anyway** button appears -- click it.
4. SnapMatch starts, opens a console window showing its startup log, and opens
   your browser to the dashboard once ready.
5. To stop SnapMatch: use the **Stop SnapMatch** button in the dashboard, or
   close the console window.

**This step is not yet hand-verified** on a real Windows machine -- the SmartScreen
wording above is Microsoft's own documented text, not something tested against a
real build (no Windows build exists yet; see below). Treat it as the expected
flow, not a confirmed one, until someone actually runs it on Windows.

## What's not built yet (be aware before relying on this guide)

- **No Windows build exists at all yet.** `launcher.spec` is written to be
  cross-platform, but has only ever actually been run and verified on this
  machine (macOS, Apple silicon). The GitHub Actions workflow that would build
  one on a `windows-latest` runner is still a T12 follow-up.
- **No `.dmg` or Inno Setup installer yet**, on either OS. What macOS actually
  produces today is `dist/SnapMatch.app` (verified: builds, opens, is ad-hoc
  signed, and `spctl` correctly reports it as Gatekeeper-rejected -- confirming
  the "Open Anyway" flow above is the real, necessary path, not a guess). What
  Windows would produce is `dist/SnapMatch/SnapMatch.exe` plus its `_internal/`
  folder, with no installer wrapping it -- just a folder to unzip and run from.
- **No code signing or notarization**, deliberately, under the zero-cost rule.
  Revisit when there's revenue (docs/15 "Licensing").

## Uninstalling

Delete the app (or the unzipped folder on Windows) -- that's the whole app.
Your data is separate and untouched by this (`app/config.py::_default_data_dir`):
it lives in `~/Library/Application Support/SnapMatch` on macOS, or
`%APPDATA%\SnapMatch` on Windows -- so deleting the app does not delete any
event or guest data. Delete that folder too if you want to remove everything.
