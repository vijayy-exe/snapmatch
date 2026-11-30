# 9. Guest uploads: guests share their own photos

Added 27 Nov 2026 at Vijay's request. Guests can upload photos from their own phones. Each photo is sorted by face and sent on to every signed up guest who appears in it, the same way photographer photos are.

## Why it helps
- Phones capture moments the photographer misses (candid shots, the getting ready room, the after party).
- More photos per guest means more reasons to open the gallery and come back.
- It also works for events with **no photographer at all** (birthdays, college fests, trips). That opens a consumer version of the product.

## Flow
1. Guest signs up as now (selfie + email) and opens their gallery link.
2. The gallery has an **"Add your photos"** button. Guest picks photos from their phone.
3. Photos are stored, location data is removed, faces are indexed.
4. Every signed up guest found in a photo gets it in their gallery, with the usual "new photos" email.
5. The uploader sees a **"My uploads"** tab with everything they shared and can delete any of it.
6. Guests who sign up later still get older guest photos (matching works both ways, as now).

**Who can upload**: only guests who have opened their gallery link (email confirmed). This keeps spam out and gives every upload a known owner. Uploading straight from the QR page without signing up is possible later, but harder to police.

## Event settings (photographer or host)
| Setting | Default | What it does |
|---------|---------|--------------|
| Guest uploads | On **[Assumption]** | Turn the feature on or off for the event |
| Approve before sharing | Off **[Assumption, open question]** | Guest photos wait in a queue until the photographer or host approves them |
| Shared album | Off | Every confirmed guest can see **all** guest photos, not only ones with their face. Good for small private events. |
| Limit per guest | 100 photos | Stops one person flooding the event |

## Rules
- **Only people in the photo get it.** A guest photo is never shown to the whole event unless the shared album setting is on.
- **Location and camera data removed** from guest photos (phones save GPS in EXIF, which can reveal home addresses).
- **Duplicates skipped**: when two guests upload the same photo (forwarded on WhatsApp), a perceptual hash catches it.
- **Labelled as "Shared by a guest"** in galleries. No uploader name unless the uploader opts in.
- **Photographer photos and guest photos stay separate** on the dashboard, so the photographer's work is never mixed up with phone shots. The photographer can hide or delete any guest photo and block an uploader.
- **Report button**: anyone who appears in a photo can report it. A reported photo is hidden for everyone until the host reviews it.
- Uploader confirms, by ticking a box, that they took the photos or may share them, and that they are fine with people in them receiving copies.

## Privacy (DPDP)
- A guest who uploads becomes a source of other people's personal data, the same as the photographer. The photos get the same retention and deletion rules as photographer photos.
- People who appear in guest photos but never signed up only have a face vector stored, which is never shown or used for anything except matching sign ups. All of it is deleted with the event.
- "Delete my data" now also asks: **delete the photos I uploaded too?** Default yes.
- Content moderation: in the pilot, rely on host approval and reports. Before launch, add automatic checks for nudity and violence (for example AWS Rekognition moderation labels, paid per image **[Verify price]**).

## Data model changes
| Table | New fields |
|-------|-----------|
| events | `guest_uploads` (bool), `guest_uploads_need_approval` (bool), `shared_album` (bool), `guest_upload_limit` (int) |
| photos | `source` (photographer or guest), `uploader_guest_id` (nullable), `approved` (bool), `phash` (for duplicates), `reported` (bool) |
| reports (new) | `photo_id`, `guest_id`, `reason`, `created_at` |

Matching only uses photos where `approved` is true and `reported` is false. No change to the face engine.

## Cost effect
**[Assumption]** 300 guests, 1 in 3 uploads, 20 phone photos each at 3 MB: 2,000 extra photos and 6 GB. That adds about $0.15 storage, about 15 CPU minutes, and more bandwidth as these photos are reshared. Roughly **+30 to 40%** on the per event cost in [Costs](05-costs.md), still well under ₹1,000 for a big wedding.

## Build plan
Fits into the MVP with about a day of work: upload form on the gallery page, EXIF strip, duplicate check, "My uploads" tab, report button, three event settings, approval queue on the dashboard. I will include it in the MVP once you say go.

## Questions for Vijay
1. Should guest photos need approval by default? Safer for weddings, but slower and more work for the host.
2. Should guests be able to upload from the QR page without a selfie (for people who only want to share, not receive)?
3. Do you want the "Shared album" mode, or only "people in the photo get it"?

## Implementation notes (built 30 Nov 2026) **[Assumption, revisit before the wedding]**
Built per the spec above, with these choices on the open questions — change the defaults
on the event's Settings card at any time, no code change needed:
- **Q1**: approval is **off** by default (`guest_uploads_need_approval=False`), matching
  "Guest uploads: On" being the main default; turn it on per event if you want to review
  first. An unapproved photo is excluded from matching until approved, then matched
  immediately on approval.
- **Q2**: not built — guests still need a selfie (the existing "verified" gate) before
  they can upload. Simpler to ship, and keeps every upload tied to a known signed-up
  guest, same as the "who can upload" rule above already asked for.
- **Q3**: both modes exist (`shared_album` toggle, off by default).
- **Report** hides a photo for **everyone immediately**, including the uploader's own
  access to it (not just a flag awaiting review) — simplest rule to reason about for a
  small event; the photographer's dashboard can "unhide" it after checking.
- **Content moderation** (nudity/violence) from the Privacy section was **not** built —
  stayed zero-cost; relies entirely on host approval and reports for the pilot, as the
  doc already allowed.
- **Duplicate detection** threshold is dHash, hamming distance <= 6, per BUILD_PLAN task 6.
