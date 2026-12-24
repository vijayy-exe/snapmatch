# 20. The always-on edge (design, 24 Dec 2026)

Replaces the tunnel as the way guests reach SnapMatch. Setting: `SNAP_GUEST_PATH=edge`
(default `tunnel`, which keeps the current relay + quick tunnel as the backup path).

```
phone ──https──> edge (Cloudflare Worker + one Durable Object per event + private R2)
                   ^
laptop ──https (outbound only, 443)──┘   signed with the laptop's own Ed25519 key
```

## What it promises (use these words, never "always works")
- The page opens whenever the guest has internet and Cloudflare is up.
- Photos already matched keep opening until the event expires, laptop on or off.
- New matches need the laptop awake and online. Until then the selfie waits safely.

## Pieces
| Piece | Where | Notes |
|---|---|---|
| Guest pages | static assets (`relay/edge-site/`, built by `scripts/build_edge_site.py` from the same Jinja templates and JS) | Free and unlimited, never run the Worker. `/e/<id>` is the SPA fallback page. |
| API `/api/*`, images `/i/*` | Worker `relay/src/edge/` | `run_worker_first = ["/api/*", "/i/*"]` |
| Event state | Durable Object `EventDO`, SQLite, one per event (name = public id) | event info, guests (token hashes only), jobs, matches, photos, laptop state, nonces |
| Old guest links | Durable Object `Directory` (one) | token hash -> event, only for links made before the edge |
| Files | R2 (`PHOTOS`), private | `sel/<event>/<job>/<n>` selfie frames (deleted when the job is done, lifecycle 1 day); `p/<event>/<photo>/<thumb|web>` matched photos |

## Jobs (cannot be lost or doubled)
- The phone makes `submission_id` (128 random bits) once per selfie and sends it on every retry.
- The DO writes the frames to R2, then the job row; only then does it answer `received`.
  The same `submission_id` returns the same job and the same guest token.
- Guest token = `e1.<public_id>.<HMAC(EDGE_SECRET, public_id:submission_id)>`, so a retry gets
  the same token while the edge stores only its SHA-256.
- States: received -> leased -> matched | no_match | no_face | failed | expired. A lease lasts
  60 s and is renewed while working; an expired lease goes back to the queue; after 5 tries
  the job is `failed` and shown to the organiser.
- Laptop: the result, the guest and an outbox row are saved in one SQLite transaction, then
  sent. Sending again is harmless (results are keyed by job id, match lists are replaced whole).
  A job leased again after its result was lost reuses the guest it already made.

## Laptop link
- One install key (Ed25519), private key in `run/edge-install.json` (0600; Keychain in Stage 6).
- Every request signs `method, path, timestamp, nonce, sha256(body)`. The DO checks the
  signature against the event holder's public key, a 5-minute clock window and a used-nonce
  table. No Cloudflare token or shared secret is in the app.
- Claim: the first laptop to claim an event holds it, with a per-event owner code kept in the
  local database (and so in every backup). A second laptop is refused with `held`; it takes
  over only with `takeover: true` plus the owner code.
- Thin path: HTTPS polling (`/next` every 5 s while idle, at once while busy). Then a
  hibernating WebSocket, with polling as the fallback. Offline after 45 s of silence.
- Runs as a thread in the app process (CLAUDE.md rule 6: only the main process writes SQLite).

## Photos
Only photos matched to at least one guest, once each, thumbnail then 1600 px. Uploads resume
after a restart (`edge_uploads` table). Images are served by the Worker from R2 through signed
URLs good for 6 hours; the gallery refreshes them on error. Removing a photo, guest or event
on the laptop removes it from the edge too, with retries.

## Costs (free plan; measure in Stage 5)
Static pages cost nothing. Each selfie: 1 Worker + 1 DO request; each feed poll: 1 + 1; each
image: 1 Worker request, no DO. Gallery polls 15 s growing to 60 s, only while visible. The
laptop polls every 5 s (17,280 requests/day) until the WebSocket replaces it.

## Privacy changes (approved by Vijay in the prompt)
Matched thumbnails and 1600 px images sit in private R2 until the event expires. A selfie may
wait in private R2 until the laptop collects it: deleted when the job is confirmed, always
within 24 hours. On the laptop, frames stay in memory only. Tokens: fragment only, header to
the edge, hash stored. Logs: no tokens, selfies, vectors or emails. No admin route on the edge.
