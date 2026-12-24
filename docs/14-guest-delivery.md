# 14. Guest delivery in the web app

Replaces email as the main delivery. A guest scans, takes a selfie, and their photos appear on the same page within seconds. New photos keep arriving while the page is open, and the guest can come back any time with their saved link.

## Flow
1. QR opens `https://<relay>/e/<public_id>`. The relay redirects to the laptop's current address (doc 15).
2. Welcome and consent (G1), selfie (G2). Phone resizes the selfie and posts it to `POST /api/e/<public_id>/selfie`.
3. Server checks the face (exactly one, big enough, sharp enough), creates the guest with a random token (32 bytes, url safe), matches against the event, and answers with `{token, matches_count}`. Selfie bytes stay in memory only.
4. Browser sends the guest through `https://<relay>/e/<public_id>#g=<token>` once, so the relay page can remember the token on the relay's own origin (see "Coming back later"), then lands on the gallery.
5. Gallery (G5) loads the feed and polls for new photos.

## Why the token lives in the URL fragment
Links look like `https://<relay>/e/<public_id>#g=<token>`. Browsers never send the part after `#` to a server, so the relay (and its logs) only ever sees the event id, never a guest's key. Only the laptop sees the token, through an API header.

## Coming back later
The tunnel address changes whenever the laptop restarts, and a browser's saved data belongs to one address. So the **relay origin is the home of the link**:
- The relay page stores `{public_id: token}` in its own localStorage when it sees `#g=`.
- When the guest scans the QR again on the same phone (no `#g=`), the relay page finds the stored token and forwards with it. The guest lands straight in their gallery.
- G4 gives the guest the full link to keep: WhatsApp to self, copy, add to home screen, optional email.
- **Lost everything** (new phone, cleared browser): scan the QR and take a new selfie. Matching gives the same photos. "Not me" choices from the old gallery are not carried over. The old token keeps working until retention ends unless the guest resets it.

In LAN mode (no relay), the laptop's LAN address is stable, so the laptop page stores the token itself.

## API (guest port only)
All guest API calls send `X-Guest-Token: <token>`.

| Method and path | Purpose | Notes |
|-----------------|---------|-------|
| `GET /e/<public_id>` | Welcome page shell | Event branding, status |
| `POST /api/e/<public_id>/selfie` | Create guest | Rate limit 6 per 10 min per IP, max 12 MB |
| `GET /g` | Gallery page shell | Reads token from fragment or storage |
| `GET /api/g/feed?since=<seq>` | Photos added after cursor | Answers `304` via ETag when nothing changed |
| `POST /api/g/hide/<photo_id>`, `POST /api/g/unhide/<photo_id>` | Not me | |
| `GET /api/g/zip?size=web\|original` | Stream zip | Max 2 zips building at once; others get "Preparing, you are number 3" |
| `POST /api/g/reset-link` | New token | Old token stops working |
| `POST /api/g/email` | Opt in to email extras | Only when the event has email on |
| `POST /api/g/delete` | Delete my data | Option to delete own uploads |
| `GET /i/<photo_id>/<variant>?g=<guest_id>&d=<day>&s=<sig>` | Image file | Signed URL, see below |
| `GET /healthz` | Relay health check | Returns event status only, no data |

**Feed response**
```json
{
  "cursor": 1834,
  "total": 48,
  "items": [{"id": 912, "seq": 1830, "w": 1600, "h": 1067, "source": "photographer",
             "thumb": "/i/912/thumb?...", "web": "/i/912/web?...", "original": null}],
  "processing": {"pending": 420, "eta_seconds": 260},
  "event": {"status": "live", "guest_view_until": "2027-03-28"}
}
```

**Image URLs** are signed with HMAC (app secret) over photo id, variant, guest id and the day number. The server checks the signature and that the match still exists and is not hidden. Using the day (not a timestamp) keeps URLs stable for a day, so phones cache images. Responses carry `Cache-Control: private, max-age=86400` and `Referrer-Policy: no-referrer`.

## Live updates
- **Polling**, not Server Sent Events or WebSockets: Cloudflare quick tunnels do not support SSE (Cloudflare docs, checked 30 Nov 2026), and polling works through every network.
- Every 10 s while the page is visible, every 60 s when hidden, stop after 30 minutes hidden, resume on focus.
- On errors back off 10, 20, 40, 60 s and show the offline banner after 3 failures.
- An idle poll is a tiny request answered with 304. 300 open galleries cost about 30 requests per second, well within the tunnel's 200 in flight limit **[measure in doc 16]**.

## Image sizes
| Variant | Size | Format | Use |
|---------|------|--------|-----|
| thumb | 400 px long side | JPEG q75 (WebP later if all target phones decode it) | Grid |
| web | 1600 px long side | JPEG q82 | Viewer, phone size zip |
| original | as uploaded | as uploaded | Only if the organiser allows |

Grid images load in batches of 24 as they scroll into view, so one guest never has more than about 24 requests in flight. This matters because a quick tunnel answers `429` past 200 in flight requests in total.

## Zip downloads
- Stream the zip as it is built (ZIP_STORED, since JPEGs do not compress), no temp files.
- Default is phone size (web variant). Originals only when the organiser allows it. Reason: the laptop's upload speed is the bottleneck (doc 16).
- File names: `<event-title>-<n>.jpg`.

## Email as an optional extra
- Off by default. The organiser turns it on per event after setting SMTP in O9 (their own Gmail app password, or any SMTP).
- Guests choose to give an email on G4 or G8. Never required.
- Emails sent: one with the gallery link right away, then "new photos" at most once a day when new matches arrive, and one reminder 3 days before the gallery closes. Every email has a one click "stop emails" link.
- Respect a daily cap (default 400, setting) and queue the rest for the next day.

## Matching rules (unchanged unless stated)
- Selfie must have exactly one face, at least 120 px tall after resize, and pass a blur check (variance of Laplacian above a threshold measured in doc 16). **Changed**: the prototype took the largest face.
- New guest is matched against all indexed faces at once. New photos are matched against all guests as they are indexed.
- A guest only ever sees photos they matched, uploaded, or (shared album mode) approved guest photos.

## Acceptance
- From tapping "Use this photo" to seeing the first photos: under 5 s at p95 on a phone over 4G through the tunnel, for an event with 3,000 indexed photos **[target, check in doc 16]**.
- A photo added on the laptop appears in a matching guest's open gallery within 60 s at p95 when the queue is under 100 photos.
- Closing the browser, restarting the laptop (new tunnel URL), and scanning the QR again opens the same gallery on the same phone.
- The relay never receives a guest token (check its request logs in a test).

## On the edge (added 24 Dec 2026; design in docs/20-edge.md)
With `SNAP_GUEST_PATH=edge` the same pages are served as static files from Cloudflare (they
do not run the Worker, so they open even when the API is over its daily limit). Differences:
- The selfie goes to the edge, which answers at once with the guest's link ("Got your
  selfie. Finding your photos now."). The laptop collects it, matches it, and sends the
  result and the photos back. Same `submission_id` sent twice = one job, one guest.
- If the edge is busy (429), the page keeps the selfie on the phone and sends it again by
  itself, saying so.
- The gallery checks for news every 15 s, growing to 60 s while nothing changes, and only
  while the page is visible. It shows the edge state: received, laptop offline, no match,
  no face, failed.
- "Download all" builds the zip on the phone (stored, not compressed, 50 photos per file);
  the free Worker has too little CPU to zip.
- Not on the edge yet: guest uploads, "Is this you?" candidates, email. They stay off.
- Old printed QRs (/e/<public_id>) and old links (#g=<token>) keep working: the laptop
  sends the SHA-256 of each existing token to the edge's directory.
