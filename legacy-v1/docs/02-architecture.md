# 2. Architecture

## MVP (what is built in this repo)
One Python service, easy to run on a laptop or one small server.

```
 Phone (guest)            Browser (photographer)
      |                          |
      v                          v
 +-------------------------------------------+
 |  FastAPI web app (Jinja pages)            |
 |  /e/<code>  guest form    /dashboard ...  |
 |  /g/<token> guest gallery                 |
 +-------------------------------------------+
      |               |                 |
      v               v                 v
  SQLite/Postgres   Photo files     Background worker thread
  (events, photos,  (original, web,  - detect + embed faces
   faces, guests,    thumb per photo) - match new photos to guests
   matches)                            - email new matches
                                       - purge expired events
                                            |
                                            v
                                     SMTP (SES, Resend, Brevo)
```

The worker uses the database as its queue: photos with status `pending` are picked up in order. A restart loses nothing.

## Production (target)
```
 CloudFront ──> Next.js (guest + dashboard)  ──> NestJS or FastAPI API ──> Postgres + pgvector (RDS)
                                                     |                         ^
 Photographer ── presigned upload ──> S3 (ap-south-1) ── S3 event ──> SQS ──> Face workers (ECS/Fargate, autoscale)
                                                                                |
                                                             SES email / WhatsApp Cloud API
```
- Uploads go straight from the browser to S3 with presigned URLs, so the API never handles big files.
- S3 upload events push jobs to SQS. Workers scale with queue length, to zero when idle.
- Face vectors live in Postgres with pgvector, filtered by event, so each search only scans one event.
- Guests see photos through CloudFront signed URLs that expire.

## Data model
| Table | Key fields | Notes |
|-------|-----------|-------|
| photographers | email, name, password_hash | scrypt hashes |
| events | owner_id, name, code, match_threshold, retention_days, guests_open | `code` is random and goes in the QR |
| photos | event_id, storage_key, status, face_count | three files per photo: original, web (2048px), thumb (480px) |
| faces | photo_id, event_id, embedding (128 floats), box | one row per face found |
| guests | event_id, email, embedding, token, consent_text_version, consented_at, verified_at | selfie image is never saved |
| matches | guest_id, photo_id, distance, notified, hidden | `hidden` = guest said "not me" |

Guest uploads add `source`, `uploader_guest_id`, `approved`, `phash`, `reported` to photos, three settings to events, and a reports table. Details in [Guest uploads](09-guest-uploads.md).

## Matching pipeline
1. **Photo upload**: fix rotation from EXIF, save three sizes, mark `pending`.
2. **Index**: resize to at most 2000px, detect faces (HOG, upsample 1), compute a 128 number vector per face.
3. **Match photo to guests**: for each guest of that event, smallest distance to any face in the photo. Below threshold means match.
4. **Guest selfie**: detect faces in memory, keep the largest one, store its vector, discard the image.
5. **Match guest to photos**: distance from the guest vector to every face in the event.
6. **Notify**: confirmation email lists what was found at signup. Later matches are batched into one email per guest per 10 minutes.

Threshold: dlib vectors of the same person are usually below 0.6. The default here is 0.55 (a bit strict, since a wrong photo is worse than a missed one). Each event can change it from 0.35 to 0.70.

Speed measured in this container: about 0.1 to 1 second per photo on one CPU core with dlib. 3,000 photos is roughly 25 minutes on one core, faster with more workers.

Search cost: brute force over one event is fine up to about 50,000 faces (a big wedding). pgvector with an HNSW index covers anything larger.

## Security
- Event codes and gallery tokens are random (64 and 192 bits). Nothing is guessable from IDs.
- Guest pages only serve photos that matched that guest.
- Photographer pages check ownership on every request.
- Rate limits on guest submissions (8 per hour per IP) and logins.
- Session cookie is HTTP only, SameSite Lax, Secure when served over HTTPS.
- Uploads are checked as real images and size capped (40 MB photo, 12 MB selfie).

**Known gaps in the MVP (fix before public launch)**
- No liveness check: someone could upload a photo of another guest and get their photos. Mitigations: liveness check, host approval mode, email verification already in place.
- No CSRF tokens (SameSite Lax covers most of it).
- Rate limit is in memory, so per process only. Use Redis or the API gateway in production.
- Local file storage. Move to S3 with encryption at rest.
- Gallery tokens do not expire on their own, only with the event.
