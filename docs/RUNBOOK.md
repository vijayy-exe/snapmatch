# Wedding day runbook

For 27 Jan 2027. Keep this printed or on your phone -- do not rely on being
able to read code comments at the venue. Written for whoever is minding the
laptop (you, or the cousin at the help table), not just for Claude Code.

## Before you leave home (the night before)

1. Charge the laptop to 100%. Bring the charger.
2. Confirm the event in the dashboard is **Live** (not Draft) and
   "New guests can join" is on (event settings). The event page lists anything
   still to sort out: work through it until it says "Ready for guests".
3. Confirm the poster and table cards are printed (`/dashboard/events/<id>/share`)
   -- print a couple of spares.
4. Confirm `bench/data/`-style family test numbers from T10 are reflected in
   the event's match strictness (`/dashboard/events/<id>/edit`, Matching section)
   -- do not leave it at the raw default without checking T10's result.
5. Back up once: Settings, Backup, "Back up now", and keep the zip on a USB
   drive. This is the "if the laptop dies" plan.
6. Check there is at least 20 GB free (Health page).
7. Charge your own phone -- you'll use it to scan the QR and confirm
   everything works end to end before guests arrive.

## Starting the app at the venue

1. Plug the laptop in. **Keep it plugged in and the lid open all day** --
   closing the lid sleeps the laptop regardless of any keep-awake setting.
2. Open a terminal, `cd` into the snapmatch2 folder, run:
   ```
   source .venv/bin/activate
   python -m app.run
   ```
3. Wait for both lines to print (`Guest app:` and `Admin app:`). This takes a
   few seconds while the face models warm up.
4. Open `http://127.0.0.1:8001` (the admin URL it printed) in a browser.
5. Check the header's link-health dot on the Events page:
   - **Online** (green): guests can reach you over the internet. Good to go.
   - **Starting** (yellow): a new internet address takes about 4 to 5 minutes
     to work. Every scan fails until then. Leave SnapMatch running: a restart
     makes a new address and the wait begins again. So start it at least 15
     minutes before the first guest.
   - **Offline** (red) or stuck on **Starting**: see "Tunnel fails" below.
   - **Local only** (grey): you are in LAN mode on purpose, or the tunnel
     isn't running -- see "Venue has no internet" below if that's not what
     you intended.
6. **Scan your own event's QR with your own phone on mobile data** (not the
   venue Wi-Fi) before any guest does. Take a real selfie. Confirm you land in
   a gallery. This is the one check that actually proves guests can get in.
7. If that works: you're live. Tell the cousin at the help table it's working.

## During the event

- The laptop does not need anyone staring at it. Check back every 30-60
  minutes: open the dashboard, glance at the link-health dot and the
  processing panel.
- If someone can't get their selfie to work, the most common causes are:
  bad light, sunglasses, more than one face in frame, or being too far from
  the camera. The on-screen error message already says which one.
- A guest saying "it's stuck on Finding you" for more than ~15 seconds
  usually means a big photo backlog -- check the dashboard's processing
  panel for the pending count and ETA.

- If guests may add photos, the event page shows a count on "From guests".
  Nobody else sees those photos until you approve them there.
- Someone has another guest's link: the guest opens the menu in their gallery
  and taps "Get a new link". If links have spread widely, use "Replace all
  links" at the bottom of the Guests page. Everyone then takes a selfie again.

## If the tunnel fails

The dashboard's link-health dot will go **Offline** or stay **Starting**.

1. Wait 10 minutes and change nothing. SnapMatch restarts the tunnel by itself
   if it breaks, and a new address then needs 4 to 5 minutes.
2. If it's still not Online after that: stop the app (Ctrl+C in the
   terminal) and start it again (`python -m app.run`). This gets a fresh
   tunnel.
3. If a relay is deployed (see `relay/README.md`), the same QR keeps working
   once the new tunnel address registers (a few seconds). **If no relay is
   deployed, the QR itself changes** -- reprint it from
   `/dashboard/events/<id>/qr.png` or show guests the link directly from the
   dashboard.
4. Some networks block the tunnel (port 7844). One other Wi-Fi was seen doing
   this on 23 Dec 2026. Connect the laptop to a phone hotspot instead, and
   check the venue's Wi-Fi beforehand.
5. Still broken after a restart: switch to LAN mode (below) as a fallback so
   guests on venue Wi-Fi keep working while you debug the internet side.

## If the laptop restarts or crashes

- Nothing is lost. The database is the queue (docs/11) -- every photo still
  marked "pending" picks up again from where it left off, and no guest's
  gallery link stops working.
- Just run `python -m app.run` again. The tunnel will be a new address; see
  above for what that means for the QR.
- If the restart was unplanned (crash, power loss), run once before
  continuing:
  ```
  python -c "from app.db import SessionLocal; from sqlalchemy import text; print(SessionLocal().execute(text('PRAGMA integrity_check')).scalar())"
  ```
  It should print `ok`. If it doesn't, stop and restore from the backup you
  made before leaving home.

## If the disk fills up

- The dashboard shows a warning banner at 90% used, and uploads/imports are
  refused with a clear message once free space gets critically low (under
  200MB) -- nothing gets corrupted, existing galleries keep working.
- Free up space: move or delete anything unrelated to SnapMatch on the same
  drive, or plug in external storage and move `data/photos/<event-id>/`
  subfolders for *other*, finished events there (not the live one).
- Originals are the biggest consumer. If you're desperate, the organiser
  dashboard's photo delete (bulk select -> Delete) removes a batch, but this
  is destructive -- prefer freeing space elsewhere first.

## If the venue has no internet (LAN mode)

1. Go to `/dashboard/settings`, choose **This Wi-Fi only**, enter the
   venue Wi-Fi name and password (or your own phone's hotspot details if
   you're using a hotspot), save. The first time, the Mac may ask whether to
   accept incoming connections: choose **Allow**, or no phone can connect.
   Try this once at home before the day.
2. Go back to the event's dashboard page -- it now shows two QRs: one to
   join the Wi-Fi, one to open the event. Print or display both.
3. Tell guests explicitly to join the Wi-Fi first, then scan the second QR.
   Some Android phones leave a Wi-Fi with no internet on their own -- tell
   guests to stay connected to it even if their phone warns them.
4. Galleries opened this way only work on that Wi-Fi while you're on it.
   Once you're back on Mode A (internet via relay) later -- e.g. at home
   after the event -- the same guest tokens work again through that link,
   as long as a relay is deployed.
5. Switch back to **Over the internet** in Settings once you have internet
   again (e.g. back home), so the gallery keeps working for guests viewing
   later from their own homes.

## After the event

- Keep the laptop on and plugged in at home, connected to the internet, for
  the viewing window you set for this event (`guest_view_until` in Edit
  event). This is when most guests actually look at and download their
  photos.
- Import any remaining photographer batches as they arrive (Photos page,
  Import from folder or Watch a folder).
- When the retention period ends, the event and all its data are deleted
  automatically. Keep your own separate copy of the original photos if you
  want them after that -- SnapMatch's copy will be gone.

## Quick reference: pass lines this setup was measured against (docs/16)

Filled in once real family-test data (T10) and a rehearsal load test (T11)
have been run -- see `docs/16-performance-test-plan.md`'s capacity table for
the actual numbers measured on this laptop before deciding it's ready.
