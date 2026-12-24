# 15. Packaging, install, network, updates, licensing

## Target platforms
| Platform | Priority | Package |
|----------|----------|---------|
| macOS Apple silicon (arm64) | 1 (Vijay's laptop) | `.dmg` with `SnapMatch.app` |
| Windows 10 and 11 x64 | 1 (most organisers in India) | `.exe` installer (Inno Setup, free) |
| macOS Intel | 2 | separate `.dmg` |
| Linux x64 and Docker | 3 | Docker image, for technical users |

Minimum laptop spec is published **only after** doc 16 measurements. Working assumption: 4 cores, 8 GB RAM, 20 GB free disk.

## Packaging
- **PyInstaller, one folder mode**, built per OS on GitHub Actions runners (macos and windows). `dlib-bin` gives prebuilt dlib wheels, so no compiler is needed.
- Bundle inside the app: Python runtime, the two dlib model files, the `cloudflared` binary for that OS (Apache 2.0, include its licence), fonts, icons, JS.
- `THIRD_PARTY_NOTICES.txt` generated at build time listing every bundled licence (dlib Boost, FastAPI MIT, Pillow, NumPy BSD, cloudflared Apache 2.0, htmx BSD, Lucide ISC, fonts OFL). Check the licence text of the two dlib model files before the first public release **[Verify]**.
- **Code signing**: Apple notarization needs the Apple Developer Program (paid yearly) and Windows signing needs a paid certificate. Under the zero cost rule, ship **unsigned** for the beta, with an install guide that shows the "Open Anyway" step (macOS: System Settings, Privacy and Security) and "More info, Run anyway" (Windows SmartScreen). Revisit signing when there is revenue. This is the biggest friction point for non technical users.
- **Docker**: `docker compose up` with a volume for data. Same app, tunnel runs in a second container. Not the main path, because organisers will not install Docker.

## One click start
The launcher (`app/launcher.py`, the PyInstaller entry point) does this in order and shows each step in a small start page in the browser:
1. Create the data folder on first run; run database migrations (Alembic), taking a backup copy of the database first.
2. Pick two free ports (guest, admin), bound to 127.0.0.1.
3. Start the face process pool and warm the models (load once, run on a tiny test image).
4. Start `cloudflared tunnel --url http://127.0.0.1:<guest port>`, read the `trycloudflare.com` address from its output, check `/healthz` through it.
5. Register the address with the relay for every live event.
6. Keep the laptop awake while the app runs: macOS `caffeinate -i -w <pid>`, Windows `SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)` through ctypes. Tell the organiser to keep it plugged in and the lid open (closing the lid sleeps most laptops regardless).
7. Open the dashboard in the default browser at `http://127.0.0.1:<admin port>`.
8. Watch the tunnel: if it exits or `/healthz` through it fails 3 times in a row, restart it and register the new address. Target: back online within 60 s.

Quitting: a "Stop SnapMatch" button in the dashboard and on the start page; Ctrl+C in Docker. Phase 2 adds a menu bar or tray icon.

## How guests reach the laptop
### Mode A: Internet via relay (default)
```
QR -> https://<relay>.workers.dev/e/<public_id> -> https://<random>.trycloudflare.com/e/<public_id> -> laptop
```
- **Quick tunnel**: no Cloudflare account or domain needed. Facts from Cloudflare's docs (checked 30 Nov 2026): the hostname changes each time, up to 200 in flight requests then `429`, no Server Sent Events, no uptime guarantee, and it is described as being for testing and development.
- **Relay**: a tiny Cloudflare Worker on Vijay's free account maps `public_id` to the current tunnel address, so the printed QR never changes. Workers KV free plan (checked 30 Nov 2026): 100,000 reads and 1,000 writes per day, 1 GB storage. One KV write per tunnel restart per event, one read per guest visit. Workers free plan request limit: about 100,000 per day **[Verify]**. Guests only touch the relay when opening a link, never for images or polling.
- Works with the laptop on venue Wi-Fi, a phone hotspot, or home broadband (no port forwarding, so CGNAT is not a problem).

### Mode B: Local Wi-Fi only (fallback for venues with no internet)
- Laptop joins a travel router or makes its own hotspot. Dashboard shows two QRs: one to join the Wi-Fi (`WIFI:T:WPA;S:<name>;P:<password>;;` format, phones join by scanning) and one for `http://<laptop LAN IP>:<port>/e/<public_id>`.
- Selfie works over plain HTTP because G2 uses the file picker, not a live camera stream.
- Known issue **[Assumption, test]**: some Android phones leave a Wi-Fi with no internet or keep using mobile data. Tell guests to stay connected when asked.
- Galleries opened in Mode B only work on that Wi-Fi. When the laptop is back online in Mode A, the same tokens work through the relay link, so G4 always shows the relay link if a relay is configured.
- macOS and Windows will ask to allow incoming connections the first time. The start page explains this.

### Mode C: Own domain (advanced, later)
A named Cloudflare Tunnel on the organiser's own domain (needs a Cloudflare account and a domain, which costs money) or Tailscale Funnel **[Verify free plan limits]**. Gives a stable address and removes the relay dependency. Settings field only; no wizard in v1.

### Recommended pattern for real events
- **At the venue**: laptop on venue Wi-Fi or the organiser's phone hotspot. Guests sign up on their own mobile data. Selfies are small, so a hotspot is enough.
- **After the event**: laptop at home on broadband, plugged in, app running for the viewing window (the organiser sets "Guests can view until"). This is when most photos arrive and most viewing happens.
- Honest limit: **when the laptop is off, guests cannot see photos**. The relay shows a friendly offline page. A cloud copy option is Phase 3 (doc 18).

### Relay spec (Cloudflare Worker, about 150 lines)
| Route | What it does |
|-------|--------------|
| `POST /api/install` | Creates `install_id` and a random secret, returns both once. Rate limited per IP. |
| `POST /api/register` | Body `{install_id, public_id, target, title, ts}` with header `X-Sig: HMAC(secret, body)`. Rejects old `ts` (over 5 min), any `target` not matching `^https://[a-z0-9-]+\.trycloudflare\.com$`, and a `public_id` owned by another install. Writes KV only if the target changed. |
| `GET /e/<public_id>` | Returns a small HTML page (event title only) whose script: saves `#g=` token to localStorage if present, otherwise reads a saved one, calls `<target>/healthz` with a 4 s timeout, then `location.replace(target + "/e/" + public_id + hash)`. If unhealthy, shows the offline page and retries every 30 s. |
| `POST /api/unregister` | Signed, removes an event mapping (on event delete). |

The relay stores no personal data: event id, title, tunnel address, install id. Turn Worker logs off. Source lives in `relay/` in the same repo with its own README and `wrangler.toml`.

## Offline and venue network problems
| Problem | Handling |
|---------|---------|
| Venue Wi-Fi drops | Tunnel restarts automatically; guests see the relay "checking" page for up to 60 s |
| No venue internet | Switch laptop to phone hotspot, or Mode B |
| Weak mobile data for guests | Selfie resized to about 200 KB on the phone; gallery thumbs 400 px; retries on failure |
| Laptop sleeps | Prevented while app runs; on wake the app reports how long it was away |
| Laptop restarts | Launcher at login is optional (setting); everything resumes from the database |
| Many guests at once (MC announcement) | Selfie queue with priority; rate limit per IP set high enough for shared venue Wi-Fi (one IP for many guests): 60 per 10 min per IP **[tune in doc 16]** |

## Updates
- On start and every 24 h, fetch a small JSON from GitHub Releases (public releases repo) or GitHub Pages: `{version, url, notes, min_supported}`.
- Show "Update available" in the dashboard. Never update automatically, and hide the prompt while an event is Live.
- Update = download and install the new version over the old one. The data folder is untouched; migrations run on next start after a backup.
- Keep the last 3 database backups made before migrations.

## Licensing
- **Beta (now to launch)**: free, no licence key, "Made with SnapMatch" footer on.
- **Later (if paid)**: offline licence file signed with Ed25519. The app holds the public key and checks the file locally, so no licence server is needed and it works offline. The licence unlocks tiers (for example white label footer off, more events at once). Be realistic: Python apps can be unpacked, so the key stops casual copying only.
- App licence choice (closed source, source available, or open source) is a decision for Vijay (doc 18).
- End user terms must say the organiser is responsible for guest data on their laptop (doc 17).

## Backup and export
- Dashboard: "Back up now" to any folder or external drive (SQLite online backup API plus photo files).
- "Export event" to a zip that another SnapMatch install can import (for moving to a better laptop).
- "Delete event" removes the event folder and rows, then confirms the disk space freed.

### Mode D: always-on edge (added 24 Dec 2026, recommended once deployed)
Phone → Cloudflare edge (static page, Worker, Durable Objects) ← laptop connects out on 443.
No inbound tunnel, so a sleeping laptop, a changed Wi-Fi or a blocked tunnel no longer stops
the QR from opening. Design: docs/20-edge.md. Progress and proof: docs/EDGE_PROGRESS.md.
Promise: "The page always opens while the guest has internet and Cloudflare is up. Photos
already matched always open until the event expires. NEW matches need the laptop awake and
online. If it is not, the selfie waits safely and is matched when it returns."
Turn on: `SNAP_GUEST_PATH=edge`, `SNAP_EDGE_URL=https://<worker>.workers.dev` (or own domain).
