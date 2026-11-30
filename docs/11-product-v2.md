# 11. SnapMatch v2: the laptop product

Written 30 Nov 2026. This doc and docs 12 to 18 describe the next version. Where they conflict with docs 01 to 10, **docs 11 to 18 win**.

## What changes from the prototype
| Prototype | v2 |
|-----------|----|
| Photos reach guests by email link | Photos appear **in the web app** right after the selfie, and keep arriving live. Email is an optional extra. |
| One person (Vijay) runs it from source | Any organiser installs it on their own laptop and runs it per event |
| Rough pages | Designed, branded, mobile first pages with proper loading, empty and error states (docs 12, 13) |
| Untested limits | Measured capacity per laptop, with pass/fail targets (doc 16) |
| Photographer accounts and signup | One local organiser profile per install. No public signup. |

## Who uses it
- **Organiser**: photographer, studio, event planner, or a family member. Installs the app, creates an event, prints the QR, adds photos. Not technical.
- **Guest**: scans the QR on their phone, takes a selfie, sees their photos. No app install, no account.

## How it works
```
 Guest phone (mobile data or venue Wi-Fi)
        |
        v
 Stable link  https://<relay>.workers.dev/e/<event>     (free Cloudflare Worker run by Vijay, doc 15)
        |  redirects to the laptop's current tunnel address
        v
 Cloudflare quick tunnel  https://<random>.trycloudflare.com   (free, no account)
        |
        v
 Organiser laptop: SnapMatch app
   Guest server   127.0.0.1:PORT_GUEST                <- only this port goes through the tunnel
   Admin server   127.0.0.1:PORT_ADMIN                <- dashboard, never tunnelled
   Face pool      N-1 worker processes (dlib)
   SQLite (WAL) + photo files in the app data folder
   Optional: SMTP (organiser's own Gmail) for email extras
```

## Architecture rules (for Claude Code)
1. **Two listeners in one app.** Guest routes on one port, admin routes on another, both bound to 127.0.0.1. Only the guest port is given to the tunnel. In LAN mode (doc 15) the guest port binds to the LAN address; admin stays on 127.0.0.1. This removes the risk of the dashboard leaking through the tunnel.
2. **Face work runs in a process pool**, not threads, so it uses all cores and never blocks web requests. Pool size: CPU cores minus 1, at least 1. Selfies jump the queue ahead of photo indexing.
3. **The database is the queue.** Photos with status `pending` are picked up in order. A crash or restart loses nothing.
4. **SQLite in WAL mode**, one writer at a time through the main process. Workers return results; the main process writes them.
5. **Every guest facing asset is vendored** (fonts, icons, JS). The app must work at a venue with no internet in LAN mode.
6. **No Node build step.** Plain CSS with tokens, Jinja templates, small vanilla JS modules, htmx for dashboard partial updates.
7. **Data folder per OS user**: macOS `~/Library/Application Support/SnapMatch`, Windows `%APPDATA%\SnapMatch`, Linux `~/.local/share/snapmatch`. One subfolder per event so an event can be exported or deleted as a unit.

## Data model changes
| Table | Change |
|-------|--------|
| organiser (was photographers) | One row. Name, optional dashboard password (scrypt), created_at |
| events | Add `public_id` (random, goes in links), `status` (draft, live, closed, archived), `slug_title`, branding fields (see doc 12), `delivery_email` (bool), `guest_zip_size` (web or original), `guest_view_until` (date) |
| guests | `email` becomes nullable. Add `last_seen_at`, `email_opt_in` (bool), `link_reset_at`. Remove the unique (event, email) rule; keep a unique token. |
| photos | Add `seq` (increasing number per event, used as the live feed cursor), `source` (photographer, guest, watch_folder), `sha1` |
| matches | Add `seq` so a guest's feed can ask "anything after N?" |
| settings (new) | Key value: install_id, relay secret, ports, update channel, licence |

## What stays
dlib engine and models (CLAUDE.md rule 2), selfie never stored, threshold 0.55 default, guest uploads (doc 09), retention purge, "Not me", "Delete my data".

## Decisions made in this plan
| Topic | Decision | Why |
|-------|----------|-----|
| Delivery | In app gallery, live via polling every 10 s | Quick tunnels do not support Server Sent Events (Cloudflare docs, checked 30 Nov 2026) |
| Email | Optional, off by default, needs the organiser's own SMTP | Useful for "come back later" but needs setup and has daily caps |
| Return later | Link saved on the phone, "Send to my WhatsApp" button, optional email, and re selfie as a last resort | Covers people who lose the tab without needing accounts |
| Packaging | PyInstaller app for macOS and Windows; Docker image for technical users | Organisers will not install Python |
| Stable link | Small free relay on Cloudflare Workers, run by Vijay | QR is printed once but the tunnel address changes on every restart |
| Frontend | Jinja + CSS tokens + vanilla JS + htmx, no React | Works offline, no build step, fast on cheap phones |

## Decisions only Vijay can make
Listed in doc 18, section "Open decisions".
